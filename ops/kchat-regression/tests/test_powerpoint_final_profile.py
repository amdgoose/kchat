"""A repaired presentation must not expose its earlier broken version as final."""

import json, secrets, time, unittest
from unittest.mock import patch
import test_features
import app as a
import powerpoint_templates as templates


def deck(fid, name='comparison.pptx'):
    return {'id': fid, 'name': name, 'mime': templates.MIMES['pptx'], 'size': 100}


class PowerPointFinal(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def test_real_chat_returns_only_corrected_deck_and_hides_diagnostic_previews(self):
        sid = secrets.token_hex(16)
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'ppt-final-' + sid, 'QA', time.time()),
            )
        files = [
            deck('initial'),
            {'id': 'preview', 'name': 'slide-1.png', 'mime': 'image/png', 'size': 100},
            deck('corrected'),
        ]

        async def stream(*args, **kwargs):
            yield 'assistant.completed', {'content': 'La présentation corrigée est jointe.'}
            yield 'run.completed', {}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
            patch.object(a.account_tools, 'artifacts', return_value=files),
            patch.object(a.native_windows_chat, 'reconcile', return_value=None),
        ):
            response = self.c.post(
                '/api/sessions/' + sid + '/chat',
                json={'text': 'Fais un PowerPoint avec le template AMD1.'},
                headers=self.h,
            )
        self.assertEqual(response.status_code, 200, response.text)
        events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        complete = next(e for e in events if e['type'] == 'complete')
        self.assertEqual([f['id'] for f in complete['files']], ['corrected'])
        with a.db() as db:
            saved = json.loads(
                db.execute(
                    "SELECT files FROM messages WHERE session=? AND role='assistant' ORDER BY id DESC LIMIT 1", (sid,)
                ).fetchone()[0]
            )
        self.assertEqual([f['id'] for f in saved], ['corrected'])

    def test_explicit_versions_previews_and_distinct_decks_remain_available(self):
        preview = {'id': 'preview', 'name': 'slide-1.png', 'mime': 'image/png', 'size': 100}
        items = [deck('a'), preview, deck('b')]
        self.assertEqual(
            [f['id'] for f in templates.final_artifacts(items, 'Je veux les deux versions et les aperçus PNG.')],
            ['a', 'preview', 'b'],
        )
        self.assertEqual(
            [
                f['id']
                for f in templates.final_artifacts(
                    [deck('a', 'AMD.pptx'), deck('b', 'NVIDIA.pptx')], 'Crée deux présentations.'
                )
            ],
            ['a', 'b'],
        )

    def test_ordinary_images_are_not_discarded(self):
        image = {'id': 'photo', 'name': 'reference.png', 'mime': 'image/png', 'size': 100}
        self.assertEqual(templates.final_artifacts([image], 'Une image.'), [image])
        self.assertEqual(templates.final_artifacts([image, deck('a')], 'Fais un PowerPoint.'), [image, deck('a')])


if __name__ == '__main__':
    unittest.main()
