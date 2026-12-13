"""Product regressions against isolated accounts and the real HTTP routes."""

import asyncio
import json
import logging
import secrets
import time
import unittest
from unittest.mock import patch

import test_features as fixtures
import app as a
import library_search
import product_suite
import turn_queue


class ProductTests(unittest.TestCase):
    setUp = fixtures.FeatureTests.setUp
    post = fixtures.FeatureTests.post
    upload = fixtures.FeatureTests.upload

    def session(self, owner=None):
        sid = secrets.token_hex(16)
        with a.db() as connection:
            connection.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, owner or self.owner, 'native-' + sid, 'Project test', time.time()),
            )
        return sid

    def answer(self, text='A public result', files=None):
        sid = self.session()
        return a.save_message(sid, 'assistant', text, files or [])

    def other(self):
        owner = secrets.token_hex(16)
        with a.db() as connection:
            connection.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (owner, owner + '@example.invalid', 'Other', 'Person', '', 0, a.DUMMY, time.time()),
            )
        return owner

    def test_projects_preserve_existing_conversations_and_apply_context(self):
        doc = self.upload('project.txt', 'A project document')
        project = self.post('/api/projects', {'name': 'Atlas', 'instructions': 'Use euros', 'documents': [doc]}).json()[
            'id'
        ]
        sid = self.session()
        self.assertEqual(self.post('/api/sessions/' + sid + '/project', {'project': project}).status_code, 200)
        text, selected = product_suite.project_context(a, sid, self.owner, [])
        self.assertIn('Use euros', text)
        self.assertEqual(selected, [doc])
        self.assertEqual(self.c.get('/api/projects/' + project).json()['sessions'][0]['id'], sid)
        self.assertEqual(self.post('/api/projects/' + project + '/delete', {}).status_code, 200)
        self.assertEqual(self.c.get('/api/sessions/' + sid).status_code, 200)
        self.assertIsNone(self.c.get('/api/sessions/' + sid + '/project').json()['project'])
        self.assertEqual(self.c.get('/api/library/' + doc + '/text').status_code, 200)

    def test_project_rejects_foreign_conversations_and_documents(self):
        other = self.other()
        sid = self.session(other)
        project = self.post('/api/projects', {'name': 'Mine'}).json()['id']
        self.assertEqual(self.post('/api/sessions/' + sid + '/project', {'project': project}).status_code, 404)
        with a.db() as connection:
            connection.execute(
                'INSERT INTO projects VALUES (?,?,?,?,?,?)',
                ('foreign-' + project, other, 'Secret', '', '[]', time.time()),
            )
        self.assertEqual(self.c.get('/api/projects/foreign-' + project).status_code, 404)
        self.assertEqual(self.post('/api/projects/foreign-' + project, {'name': 'Stolen'}).status_code, 404)
        self.assertEqual(self.post('/api/projects/foreign-' + project + '/delete', {}).status_code, 404)
        self.assertEqual(
            self.post('/api/sessions/' + self.session() + '/project', {'project': 'foreign-' + project}).status_code,
            404,
        )
        doc = self.upload('private.txt', 'Secret')
        with a.db() as connection:
            connection.execute('UPDATE library SET owner=? WHERE id=?', (other, doc))
        self.assertEqual(self.post('/api/projects', {'name': 'Rejected', 'documents': [doc]}).status_code, 404)

    def test_project_blank_name_and_unknown_properties(self):
        self.assertEqual(self.post('/api/projects', {'name': '  '}).status_code, 422)
        self.assertEqual(self.post('/api/projects', {'name': 'X', 'owner': self.other()}).status_code, 422)

    def test_feedback_is_persistent_updateable_and_owned(self):
        mid = self.answer()
        self.assertEqual(
            self.post(
                f'/api/messages/{mid}/feedback', {'vote': -1, 'reason': 'slow', 'comment': 'Waited too long'}
            ).status_code,
            200,
        )
        self.assertEqual(self.post(f'/api/messages/{mid}/feedback', {'vote': 1}).status_code, 200)
        with a.db() as connection:
            sid = connection.execute('SELECT session FROM messages WHERE id=?', (mid,)).fetchone()[0]
        self.assertEqual(self.c.get('/api/sessions/' + sid).json()['messages'][0]['feedback']['vote'], 1)
        self.assertEqual(self.post(f'/api/messages/{mid}/feedback', {'vote': 3}).status_code, 422)
        self.assertEqual(self.post(f'/api/messages/{mid}/feedback', {'vote': -1, 'reason': 'unknown'}).status_code, 422)
        foreign = a.save_message(self.session(self.other()), 'assistant', 'Secret', [])
        self.assertEqual(self.post(f'/api/messages/{foreign}/feedback', {'vote': 1}).status_code, 404)
        self.assertEqual(self.post(f'/api/messages/{mid}/feedback', {'vote': 0}).status_code, 200)

    def test_memory_dashboard_uses_existing_store_and_validators(self):
        data = {'name': 'Tone', 'text': 'Brief answers', 'action': 'save'}
        self.assertEqual(self.post('/api/personal/memory', data).status_code, 200)
        self.assertEqual(self.c.get('/api/personal').json()['notes'], [{'name': 'Tone', 'text': 'Brief answers'}])
        self.assertEqual(self.post('/api/personal/memory', {**data, 'text': ''}).status_code, 422)
        self.assertEqual(self.post('/api/personal/memory', {**data, 'action': 'forget'}).status_code, 200)
        self.assertEqual(self.c.get('/api/personal').json()['notes'], [])

    def test_task_dashboard_respects_owner_and_existing_state_machine(self):
        sid = self.session()
        with a.db() as connection:
            native = connection.execute('SELECT native FROM sessions WHERE id=?', (sid,)).fetchone()[0]
        rid = secrets.token_hex(16)
        with a.db() as connection:
            connection.execute(
                'INSERT INTO personal_reminders(id,owner,request_key,text,due,timezone,repeat,channel,state,created) VALUES (?,?,?,?,?,?,?,?,?,?)',
                (
                    rid,
                    self.owner,
                    rid,
                    'Test reminder',
                    time.time() + 3600,
                    'Europe/Paris',
                    'none',
                    'email',
                    'pending',
                    time.time(),
                ),
            )
        self.assertEqual(self.post('/api/personal/reminders/' + rid, {'action': 'pause'}).json()['state'], 'paused')
        self.assertEqual(self.post('/api/personal/reminders/' + rid, {'action': 'resume'}).json()['state'], 'pending')
        self.assertEqual(self.post('/api/personal/reminders/' + rid, {'action': 'cancel'}).json()['state'], 'cancelled')
        self.assertEqual(self.post('/api/personal/reminders/' + rid, {'action': 'run_now'}).status_code, 422)
        with a.db() as connection:
            connection.execute('UPDATE personal_reminders SET owner=? WHERE id=?', (self.other(), rid))
        self.assertEqual(self.post('/api/personal/reminders/' + rid, {'action': 'pause'}).status_code, 422)

    def test_share_snapshot_escapes_html_and_omits_unselected_files(self):
        fid = secrets.token_hex(24)
        with a.db() as connection:
            connection.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, self.owner, 'private.txt', 'text/plain', 6, time.time())
            )
        (a.DATA / 'files' / fid).write_text('secret')
        mid = self.answer('<script>alert(1)</script>', [{'id': fid, 'name': 'private.txt', 'mime': 'text/plain'}])
        result = self.post(f'/api/messages/{mid}/share', {'days': 1}).json()
        path = result['url'].replace(a.ORIGIN, '')
        public = fixtures.TestClient(a.app, base_url='https://testserver')
        response = public.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertIn('&lt;script&gt;', response.text)
        self.assertNotIn('<script>alert', response.text)
        self.assertIn('noindex', response.headers['x-robots-tag'])
        self.assertNotIn('private.txt', response.text)
        self.assertEqual(public.get(path + '/files/' + fid).status_code, 404)
        selected = self.post(f'/api/messages/{mid}/share', {'files': [fid]}).json()
        download = public.get(selected['url'].replace(a.ORIGIN, '') + '/files/' + fid)
        self.assertEqual(download.content, b'secret')
        self.assertIn('attachment', download.headers['content-disposition'])
        self.assertEqual(self.post('/api/shares/' + selected['id'] + '/revoke', {}).status_code, 200)
        self.assertEqual(public.get(selected['url'].replace(a.ORIGIN, '')).status_code, 404)
        self.assertEqual(public.get(selected['url'].replace(a.ORIGIN, '') + '/files/' + fid).status_code, 404)

    def test_share_rejects_foreign_content_expires_and_cascades_on_delete(self):
        mid = self.answer()
        self.assertEqual(self.post(f'/api/messages/{mid}/share', {'files': ['not-attached']}).status_code, 422)
        foreign = a.save_message(self.session(self.other()), 'assistant', 'Secret', [])
        self.assertEqual(self.post(f'/api/messages/{foreign}/share', {}).status_code, 404)
        result = self.post(f'/api/messages/{mid}/share', {}).json()
        token = result['url'].rsplit('/', 1)[-1]
        with a.db() as connection:
            stored = connection.execute('SELECT token_hash FROM result_shares WHERE id=?', (result['id'],)).fetchone()[
                0
            ]
            self.assertNotEqual(token, stored)
            connection.execute('UPDATE result_shares SET expires=? WHERE id=?', (time.time() - 1, result['id']))
        self.assertEqual(self.c.get('/s/' + token).status_code, 404)
        with a.db() as connection:
            connection.execute('DELETE FROM messages WHERE id=?', (mid,))
            self.assertIsNone(connection.execute('SELECT 1 FROM result_shares WHERE id=?', (result['id'],)).fetchone())

    def test_hybrid_retrieves_synonym_without_foreign_document(self):
        mine = self.upload('fleet.txt', 'Le véhicule est une automobile bleue.')
        secret = self.upload('foreign.txt', 'A private secret automobile')
        with a.db() as connection:
            connection.execute('UPDATE library SET owner=? WHERE id=?', (self.other(), secret))
        with (
            patch.object(library_search, 'provider', return_value={'model': 'unit-embedding'}),
            patch.object(library_search, 'embed', side_effect=lambda texts, config: [[1, 0] for text in texts]),
        ):
            context, citations = a.features.retrieve(self.owner, [mine], 'Quelle voiture est bleue ?')
        self.assertIn('automobile bleue', context)
        self.assertNotIn('private secret', context)
        self.assertEqual(citations[0]['id'], mine)

    def test_semantic_failure_falls_back_to_lexical(self):
        doc = self.upload('budget.txt', 'Le budget Atlas est de 125 euros.')
        with (
            patch.object(library_search, 'provider', return_value={'model': 'broken'}),
            patch.object(library_search, 'embed', side_effect=ValueError('Unavailable')),
        ):
            context, citations = a.features.retrieve(self.owner, [doc], 'budget Atlas')
        self.assertIn('125 euros', context)
        self.assertEqual(citations[0]['id'], doc)

    def test_complete_read_includes_the_last_passage(self):
        doc = self.upload('full.txt', 'A' * 20000 + '\nThe final fact is SUNFLOWER.')

        async def progress(event):
            pass

        context, citations = asyncio.run(
            library_search.prepare(a.features, self.owner, [doc], 'Résumé', 'complete', progress)
        )
        self.assertIn('SUNFLOWER', context)
        self.assertIn('Lecture complète', context)
        self.assertTrue(citations[0]['complete'])
        self.assertGreater(citations[0]['covered_excerpts'], 1)
        response = self.c.get('/api/library/' + doc + '/reading?offset=10')
        self.assertEqual(response.status_code, 200)
        self.assertIn('SUNFLOWER', str(response.json()))
        with a.db() as connection:
            connection.execute('UPDATE library SET owner=? WHERE id=?', (self.other(), doc))
        self.assertEqual(self.c.get('/api/library/' + doc + '/reading').status_code, 404)

    def test_complete_read_maps_all_long_document_sections(self):
        doc = self.upload('long.txt', 'A' * 70000 + ' LAST_FACT_742')
        calls = []

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return {'choices': [{'message': {'content': 'Part summary'}}]}

        class Client:
            def __init__(self, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def post(self, url, **kwargs):
                calls.append(kwargs['json']['messages'][-1]['content'])
                return Response()

        async def progress(event):
            pass

        with (
            patch.object(library_search.httpx, 'AsyncClient', Client),
            patch.object(
                library_search,
                'summary_provider',
                return_value={'base_url': 'http://local/v1', 'api_key': 'test', 'default': 'unit'},
            ),
        ):
            context, citations = asyncio.run(
                library_search.prepare(a.features, self.owner, [doc], 'Résumé', 'complete', progress)
            )
        self.assertTrue(''.join(calls).endswith('LAST_FACT_742'))
        self.assertIn('Tout le texte extrait', context)
        self.assertGreaterEqual(len(calls), 3)


class QueueTests(unittest.IsolatedAsyncioTestCase):
    def test_share_capabilities_are_removed_from_backend_access_logs(self):
        filter = product_suite.ShareAccessFilter()
        share = logging.LogRecord(
            'uvicorn.access',
            20,
            '',
            0,
            '%s %s %s %s %s',
            ('client', 'GET', '/s/private-token/files/file', '1.1', 200),
            None,
        )
        health = logging.LogRecord(
            'uvicorn.access', 20, '', 0, '%s %s %s %s %s', ('client', 'GET', '/health', '1.1', 200), None
        )
        self.assertFalse(filter.filter(share))
        self.assertTrue(filter.filter(health))

    async def test_fifo_capacity_and_cancelled_waiter(self):
        running = {}
        events = {}
        for index in range(5):
            sid = str(index)
            turn_queue.reserve(running, sid, sid)
            events[sid] = asyncio.Queue()
            events[sid].admitted = None
        for sid in ['0', '1', '2']:
            await turn_queue.admit(running, sid, events[sid])
        task3 = asyncio.create_task(turn_queue.admit(running, '3', events['3']))
        task4 = asyncio.create_task(turn_queue.admit(running, '4', events['4']))
        await asyncio.sleep(0.02)
        self.assertEqual((await events['3'].get())['position'], 1)
        self.assertEqual((await events['4'].get())['position'], 2)
        self.assertFalse(task3.done())
        task3.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task3
        running.pop('3')
        running.pop('0')
        await asyncio.wait_for(task4, 1)
        self.assertEqual(running['4']['phase'], 'active')
        self.assertEqual(sum(item['phase'] == 'active' for item in running.values()), 3)

    async def test_queue_limit_rejects_without_reserving(self):
        from fastapi import HTTPException

        running = {}
        for index in range(turn_queue.WAITING_LIMIT):
            turn_queue.reserve(running, str(index), str(index))
        with self.assertRaises(HTTPException):
            turn_queue.reserve(running, 'extra', 'extra')
        self.assertNotIn('extra', running)
