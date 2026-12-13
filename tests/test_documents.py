"""Isolation, idempotency, failed review and actual PDF layout/content regressions."""

import asyncio
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

import pymupdf as fitz
import document_agent as agent
import document_renderer as renderer
import account_tools as account

SOURCE = '''## Comparatif de test
Texte intégral à conserver avec accents : économie, mémoire, références.

| Critère | AMD MI355X | NVIDIA B300 |
|---|---|---|
| Mémoire | 288 Go HBM3E | 288 Go annoncés ; capacité utilisable variable |
| Discussion longue | La ligne doit se replier automatiquement dans la cellule sans écraser sa voisine. | Une autre explication complète, sur plusieurs lignes, qui reste lisible. |

## Sources
[S1] Documentation de test https://example.invalid/specification-avec-un-nom-long
'''


def plan(blocks):
    return {
        'title': 'Rapport contrôlé',
        'subtitle': 'Comparaison complète',
        'orientation': 'portrait',
        'groups': [{'heading': '', 'block_ids': [block['id'] for block in blocks]}],
    }


class RendererTests(unittest.TestCase):
    def test_model_boundaries_cannot_omit_source_blocks(self):
        blocks = renderer.parse_source(SOURCE)
        layout = {
            'title': 'Rapport',
            'subtitle': '',
            'orientation': 'portrait',
            'section_starts': [{'heading': '', 'start_block': 'b0'}, {'heading': '', 'start_block': blocks[-1]['id']}],
        }
        complete = agent.complete_plan(layout, blocks)
        self.assertEqual(
            [key for group in complete['groups'] for key in group['block_ids']], [block['id'] for block in blocks]
        )
        layout['section_starts'][0]['start_block'] = 'b1'
        with self.assertRaises(ValueError):
            agent.complete_plan(layout, blocks)

    def test_full_content_wrap_and_no_overlap(self):
        blocks = renderer.parse_source(SOURCE)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = renderer.render_pdf(plan(blocks), blocks, Path(tmp) / 'ok.pdf')
            report = renderer.validate_pdf(pdf, blocks, Path(tmp) / 'preview')
            self.assertTrue(report['ok'], report)
            self.assertEqual(report['missing_source_words'], {})
            self.assertGreaterEqual(report['minimum_body_font_pt'], 8.8)
            self.assertEqual(len(report['previews']), report['pages'])

    def test_missing_or_duplicate_plan_blocks_rejected(self):
        blocks = renderer.parse_source(SOURCE)
        p = plan(blocks)
        p['groups'][0]['block_ids'].pop()
        with self.assertRaises(ValueError):
            renderer.validate_plan(p, blocks)
        p = plan(blocks)
        p['groups'][0]['block_ids'].append('b0')
        with self.assertRaises(ValueError):
            renderer.validate_plan(p, blocks)

    def test_raw_markup_and_malformed_table_rejected(self):
        for content in ('<font color="red">texte</font>', '| A | B |\n|---|---|\n| Only one |'):
            with self.assertRaises(ValueError):
                renderer.parse_source(content)

    def test_body_overlap_and_margin_damage_rejected(self):
        blocks = renderer.parse_source(SOURCE)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = renderer.render_pdf(plan(blocks), blocks, Path(tmp) / 'bad.pdf')
            modified = fitz.open(pdf)
            page = modified[0]
            page.insert_text((70, 700), 'TEXT OVERLAP', fontsize=12)
            page.insert_text((70, 700), 'TEXT OVERLAP', fontsize=12)
            page.insert_text((3, 600), 'OUTSIDE MARGIN', fontsize=12)
            modified.saveIncr()
            modified.close()
            report = renderer.validate_pdf(pdf, blocks, Path(tmp) / 'preview')
            self.assertFalse(report['ok'])
            self.assertTrue(any('marges' in issue for issue in report['issues']))
            self.assertTrue(any('superpos' in issue for issue in report['issues']), report)

    def test_deleted_page_is_missing_content(self):
        content = (
            SOURCE
            + '\n\n'
            + ''.join(f'## Section {n}\nPhrase distinctive numéro {n} avec code UNIQUECODE{n}.\n\n' for n in range(55))
        )
        blocks = renderer.parse_source(content)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = renderer.render_pdf(plan(blocks), blocks, Path(tmp) / 'all.pdf')
            original = fitz.open(pdf)
            self.assertGreater(len(original), 1)
            original.delete_page(-1)
            original.save(Path(tmp) / 'missing.pdf')
            original.close()
            report = renderer.validate_pdf(Path(tmp) / 'missing.pdf', blocks, Path(tmp) / 'preview')
            self.assertFalse(report['ok'])
            self.assertTrue(report['missing_source_words'])

    def test_code_identifiers_are_preserved(self):
        self.assertEqual(renderer.plain('**batch_size** et `max_tokens`'), 'batch_size et max_tokens')

    def test_long_source_url_is_complete_and_clickable(self):
        blocks = renderer.parse_source(
            SOURCE + '\n\n[S2] Référence https://example.invalid/' + ('path-with-' * 12) + 'default.aspx'
        )
        with tempfile.TemporaryDirectory() as tmp:
            pdf = renderer.render_pdf(plan(blocks), blocks, Path(tmp) / 'links.pdf')
            report = renderer.validate_pdf(pdf, blocks, Path(tmp) / 'preview')
            self.assertTrue(report['ok'], report)
            self.assertEqual(report['source_links'], 2)
            with fitz.open(pdf) as document:
                for page in document:
                    for link in page.get_links():
                        page.delete_link(link)
                document.save(Path(tmp) / 'missing-links.pdf')
            report = renderer.validate_pdf(Path(tmp) / 'missing-links.pdf', blocks, Path(tmp) / 'preview-2')
            self.assertFalse(report['ok'])
            self.assertTrue(report['missing_source_links'])


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        (self.data / 'files').mkdir()
        self.old_data = account.DATA
        account.DATA = self.data
        with account.db() as db:
            db.executescript(
                '''CREATE TABLE users(id TEXT PRIMARY KEY);CREATE TABLE sessions(id TEXT PRIMARY KEY,owner TEXT,native TEXT);CREATE TABLE messages(id INTEGER PRIMARY KEY,session TEXT,role TEXT,content TEXT,files TEXT,created REAL);CREATE TABLE files(id TEXT PRIMARY KEY,owner TEXT,name TEXT,mime TEXT,size INTEGER,created REAL);CREATE TABLE site_files(owner TEXT,path TEXT,size INTEGER);CREATE TABLE account_artifacts(id TEXT PRIMARY KEY,owner TEXT,session TEXT,created REAL);CREATE TABLE library(id TEXT PRIMARY KEY,owner TEXT,file TEXT);'''
            )
            db.execute("INSERT INTO users VALUES ('owner')")
            db.execute("INSERT INTO sessions VALUES ('session','owner','native')")
            db.execute("INSERT INTO messages VALUES (1,'session','user','Fais un PDF complet','[]',?)", (time.time(),))
        self.u = {'id': 'owner', 'session': 'session'}
        agent.init()
        self.identity = patch.object(account, 'identity', return_value=self.u)
        self.identity.start()
        import personal_tools

        self.active = patch.object(personal_tools, 'active', return_value=None)
        self.active.start()

    def tearDown(self):
        self.active.stop()
        self.identity.stop()
        account.DATA = self.old_data
        self.tmp.cleanup()

    async def fake_plan(self, blocks, title, feedback, job):
        return plan(blocks), {'model': 'qwen3.6-35b-a3b', 'tokens': {}}

    async def good_review(self, previews, job):
        return [{'page': i + 1, 'layout_ok': True, 'issues': []} for i in range(len(previews))]

    async def test_success_idempotency_and_exact_hash(self):
        args = {'content': SOURCE, 'title': 'Test complet', 'request_id': 'document-test-one'}
        with (
            patch.object(agent, 'qwen_plan', side_effect=self.fake_plan) as model,
            patch.object(agent, 'visual_review', side_effect=self.good_review),
        ):
            first = await agent.create(args, 'native')
            self.assertTrue(first['success'], first)
            second = await agent.create(args, 'native')
            self.assertEqual(first['attachment_id'], second['attachment_id'])
            self.assertEqual(model.call_count, 1)
        file = account.file_for(self.u, first['attachment_id'])
        self.assertEqual(hashlib.sha256(file['path'].read_bytes()).hexdigest(), first['validation']['sha256'])
        file['path'].write_bytes(file['path'].read_bytes() + b'CHANGED')
        with self.assertRaises(ValueError):
            await agent.create(args, 'native')

    async def test_visual_failure_never_exports_and_is_bounded(self):
        with (
            patch.object(agent, 'qwen_plan', side_effect=self.fake_plan) as model,
            patch.object(
                agent, 'visual_review', return_value=[{'page': 1, 'layout_ok': False, 'issues': ['chevauchement']}]
            ) as review,
        ):
            result = await agent.create({'content': SOURCE, 'request_id': 'document-failing'}, 'native')
            self.assertFalse(result['success'])
            self.assertEqual(model.call_count, 2)
            self.assertEqual(review.call_count, 2)
        with account.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM files').fetchone()[0], 0)

    async def test_followup_reuses_complete_validated_source(self):
        with (
            patch.object(agent, 'qwen_plan', side_effect=self.fake_plan),
            patch.object(agent, 'visual_review', side_effect=self.good_review),
        ):
            first = await agent.create({'content': SOURCE, 'request_id': 'document-source-first'}, 'native')
            self.assertTrue(first['success'])
            with account.db() as db:
                db.execute("INSERT INTO messages VALUES (2,'session','user','Réessaie le PDF','[]',?)", (time.time(),))
            self.assertEqual(agent.source_content({}, self.u), SOURCE.strip())
            second = await agent.create({'request_id': 'document-source-second'}, 'native')
            self.assertTrue(second['success'], second)
            self.assertEqual(first['validation']['source_sha256'], second['validation']['source_sha256'])

    async def test_cancelled_work_does_not_export(self):
        async def cancel(previews, job):
            with account.db() as db:
                db.execute("UPDATE document_jobs SET state='cancel_requested' WHERE id=?", (job['id'],))
            return await self.good_review(previews, job)

        with (
            patch.object(agent, 'qwen_plan', side_effect=self.fake_plan),
            patch.object(agent, 'visual_review', side_effect=cancel),
        ):
            result = await agent.create({'content': SOURCE, 'request_id': 'document-cancelled'}, 'native')
            self.assertFalse(result['success'])
            self.assertEqual(result['state'], 'cancelled')
        with account.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM files').fetchone()[0], 0)

    async def test_owner_model_and_outbound_fields_rejected(self):
        for field in ('owner', 'session', 'model', 'recipient', 'channel', 'code'):
            with self.assertRaises(ValueError):
                await agent.create({'content': SOURCE, 'request_id': 'forbidden-fields', field: 'other'}, 'native')

    async def test_source_file_is_owner_scoped(self):
        with account.db() as db:
            db.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                ('a' * 48, 'other', 'secret.pdf', 'application/pdf', 100, time.time()),
            )
        with self.assertRaises(ValueError):
            await agent.create({'source_file': 'a' * 48, 'request_id': 'document-private'}, 'native')

    async def test_followup_pdf_intent_does_not_cross_new_topic(self):
        with account.db() as db:
            db.execute(
                "INSERT INTO messages VALUES (2,'session','user','Réessaie, des textes se superposent','[]',?)",
                (time.time(),),
            )
        self.assertEqual(account.requested_attachment_mime(self.u), 'application/pdf')
        with account.db() as db:
            db.execute(
                "INSERT INTO messages VALUES (3,'session','user','Fais une photo de montagne','[]',?)", (time.time(),)
            )
            db.execute("INSERT INTO messages VALUES (4,'session','user','Réessaie','[]',?)", (time.time(),))
        self.assertIsNone(account.requested_attachment_mime(self.u))

    async def test_stale_document_cannot_be_delivered(self):
        with (
            patch.object(agent, 'qwen_plan', side_effect=self.fake_plan),
            patch.object(agent, 'visual_review', side_effect=self.good_review),
        ):
            result = await agent.create({'content': SOURCE, 'request_id': 'document-current'}, 'native')
        stale = 'b' * 48
        (self.data / 'files' / stale).write_bytes(b'%PDF-old')
        with account.db() as db:
            db.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (stale, 'owner', 'old.pdf', 'application/pdf', 8, time.time() - 100),
            )
        with self.assertRaises(ValueError):
            account.verified_document_for_delivery(self.u, account.file_for(self.u, stale), 'application/pdf')
        account.verified_document_for_delivery(
            self.u, account.file_for(self.u, result['attachment_id']), 'application/pdf'
        )


if __name__ == '__main__':
    unittest.main()
