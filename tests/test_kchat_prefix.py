"""The live clock updates each turn without changing the reusable account prefix."""

import secrets
import time
import unittest
from unittest.mock import patch
import test_features
import app as a


class PrefixTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def test_current_clock_changes_only_current_message(self):
        sid = secrets.token_hex(16)
        native = 'native-' + sid
        bodies = []
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'QA', time.time()),
            )

        async def stream(client, upstream, native_id, headers, body):
            bodies.append(body)
            yield 'assistant.completed', {'content': 'OK'}
            yield 'run.completed', {}

        clocks = [
            '\nHORLOGE FIABLE POUR CE TOUR : 2026-10-14 09:00:00',
            '\nHORLOGE FIABLE POUR CE TOUR : 2026-10-14 09:01:00',
        ]
        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
            patch.object(a.current_time, 'context', side_effect=clocks),
        ):
            for text in ('Bonjour', 'Quelle heure est-il ?'):
                response = self.c.post(
                    '/api/sessions/' + sid + '/chat', json={'text': text, 'files': [], 'documents': []}, headers=self.h
                )
                self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(bodies[0]['system_message'], bodies[1]['system_message'])
        for index in range(2):
            self.assertIn(clocks[index], bodies[index]['message'])
            self.assertNotIn(clocks[index], bodies[index]['system_message'])
            self.assertIn('CURRENT AUTHENTICATED PROFILE', bodies[index]['system_message'])
        messages = self.c.get('/api/sessions/' + sid).json()['messages']
        self.assertEqual([m['content'] for m in messages if m['role'] == 'user'], ['Bonjour', 'Quelle heure est-il ?'])


if __name__ == '__main__':
    unittest.main()
