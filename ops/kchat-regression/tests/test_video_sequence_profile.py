"""Real chat handoff: one queued job, no fabricated finished file or model loop."""

import json, secrets, time, unittest
from unittest.mock import patch
import test_features
import app as a
import video_sequences as v


class VideoSequenceProfile(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def session(self):
        sid = secrets.token_hex(16)
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'video-' + sid, 'QA', time.time()),
            )
        return sid

    def test_queued_job_finishes_foreground_without_claiming_ready(self):
        sid = self.session()
        continued = []
        admitted = []

        async def stream(client, upstream, native, headers, body):
            result = v.start(
                {
                    'prompt': 'A quiet lake, continuing water sounds',
                    'duration_seconds': 14,
                    'use_previous_image': False,
                },
                native,
            )
            admitted.append(result)
            yield 'tool.completed', {'tool_name': 'kchat_video_sequence', 'result': result}
            continued.append(True)
            yield 'run.failed', {'error': 'A model should not poll or regenerate a queued video'}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            response = self.c.post(
                '/api/sessions/' + sid + '/chat',
                json={
                    'text': 'Create a 21-second video of a calm lake without an image. Keep the water sounds continuous.'
                },
                headers=self.h,
            )
        self.assertEqual(response.status_code, 200, response.text)
        events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        result = next(e for e in events if e['type'] == 'complete')
        self.assertEqual(admitted[0]['duration'], 21)
        self.assertFalse(continued)
        self.assertEqual(result['files'], [])
        self.assertEqual(result['stats']['reply_language'], 'anglais')
        self.assertIn('21', result['text'])
        self.assertNotIn('ready', result['text'].lower())

    def test_progress_and_cancel_are_conversation_scoped(self):
        sid = self.session()
        with a.db() as db:
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Fais une vidéo de 14 secondes.', '[]', time.time()),
            )
        result = v.start(
            {'prompt': 'A calm lake with soft water', 'duration_seconds': 14, 'use_previous_image': False},
            'video-' + sid,
        )
        progress = self.c.get('/api/sessions/' + sid + '/video-progress')
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.json()['video']['id'], result['id'])
        other = self.session()
        response = self.c.post('/api/sessions/' + other + '/video/' + result['id'] + '/cancel', json={}, headers=self.h)
        self.assertNotEqual(response.status_code, 200)
        self.assertFalse((v.folder(result['id']) / 'cancel').exists())
        response = self.c.post('/api/sessions/' + sid + '/video/' + result['id'] + '/cancel', json={}, headers=self.h)
        self.assertEqual(response.status_code, 200)
        self.assertTrue((v.folder(result['id']) / 'cancel').exists())
        self.assertEqual(response.json()['state'], 'cancelled')
        response = self.c.post('/api/sessions/' + sid + '/video/' + result['id'] + '/resume', json={}, headers=self.h)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['state'], 'queued')
        self.assertFalse((v.folder(result['id']) / 'cancel').exists())

    def test_short_video_request_does_not_enable_long_job_handoff(self):
        sid = self.session()
        continued = []

        async def stream(client, upstream, native, headers, body):
            yield 'tool.completed', {'tool_name': 'kchat_generate_video', 'result': {'success': True}}
            continued.append(True)
            yield 'assistant.completed', {'content': 'The short video is ready.'}
            yield 'run.completed', {}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            r = self.c.post(
                '/api/sessions/' + sid + '/chat', json={'text': 'Make a short video of a lake.'}, headers=self.h
            )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(continued)
        self.assertIsNone(v.latest(self.owner, sid))

    def test_background_delivery_during_another_reply_is_not_attached_twice(self):
        sid = self.session()
        v.init()
        with a.db() as db:
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Fais une vidéo de 14 secondes.', '[]', time.time()),
            )
        result = v.start(
            {'prompt': 'A quiet lake with water sounds', 'duration_seconds': 14, 'use_previous_image': False},
            'video-' + sid,
        )
        path = v.folder(result['id']) / 'final.mp4'
        path.write_bytes(b'validated isolated fixture')

        async def stream(client, upstream, native, headers, body):
            v.publish(v.get(result['id']), path, {'ok': True})
            yield 'assistant.completed', {'content': 'Paris est la capitale de la France.'}
            yield 'run.completed', {}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            response = self.c.post(
                '/api/sessions/' + sid + '/chat', json={'text': 'Quelle est la capitale de la France ?'}, headers=self.h
            )
        events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        final = next(e for e in events if e['type'] == 'complete')
        self.assertEqual(final['files'], [])
        with a.db() as db:
            messages = db.execute('SELECT files FROM messages WHERE session=?', (sid,)).fetchall()
        self.assertEqual(sum(bool(json.loads(m['files'])) for m in messages), 1)
