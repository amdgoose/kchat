"""Exercise real chat routing and verified-document handoff, without model I/O."""

import hashlib, json, secrets, time, unittest
from unittest.mock import patch
import test_features
import app as a
import document_agent
from gateway.platforms.api_server_model_options import request_tool_choice_overrides

FAILED_PROMPT = 'Create a concise one-page PDF in English titled "KChat Regression 20261120-211010-08a2025e1b". Include the portrait used for the video, a brief description of the fictional six-year-old character, and the exact spoken line: "I love AMD! It\'s better than Nvidia!". State that this portrait was used as the reference for a short speaking video. Do not invent names or contact details. Keep the photo at a reasonable size. Attach the PDF here.'


class PdfRoutingTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def session(self):
        sid = secrets.token_hex(16)
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'pdf-' + sid, 'QA', time.time()),
            )
        return sid

    def chat(self, sid, text, stream):
        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            response = self.c.post('/api/sessions/' + sid + '/chat', json={'text': text}, headers=self.h)
        self.assertEqual(response.status_code, 200, response.text)
        return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]

    def test_pdf_referencing_portrait_and_video_does_not_enable_thinking(self):
        prompts = [
            FAILED_PROMPT,
            'Fais un PDF avec le portrait de la fille de six ans et les paroles de sa vidéo.',
            'Create a Word document with the portrait of a six-year-old girl.',
            'Create an XLSX spreadsheet listing video clips of the fictional girl.',
        ]
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                bodies = []

                async def stream(client, upstream, native, headers, body):
                    bodies.append(body)
                    yield 'assistant.completed', {'content': 'The document is ready.'}
                    yield 'run.completed', {}

                self.chat(self.session(), prompt, stream)
                options = bodies[0]['model_options']
                actual = request_tool_choice_overrides(options, {})
                self.assertFalse(actual['extra_body']['chat_template_kwargs']['enable_thinking'])
                self.assertNotEqual(options.get('tool_choice'), 'none', 'The document tool must remain available')

    def test_actual_media_generation_keeps_its_existing_profile(self):
        for prompt in [
            'Create a protrait of a fictional girl, 6 years old, in an ordinary blue sweater.',
            'Make a video of the girl from this portrait saying "Hello".',
        ]:
            with self.subTest(prompt=prompt):
                bodies = []

                async def stream(client, upstream, native, headers, body):
                    bodies.append(body)
                    yield 'assistant.completed', {'content': 'Here is the result.'}
                    yield 'run.completed', {}

                self.chat(self.session(), prompt, stream)
                actual = request_tool_choice_overrides(bodies[0]['model_options'], {})
                self.assertTrue(actual['extra_body']['chat_template_kwargs']['enable_thinking'])

    def verified_job(self, sid, turn, file_id, *, corrupt=False):
        document_agent.init()
        data = b'%PDF-current-test'
        (a.DATA / 'files' / file_id).write_bytes(data)
        report = {'ok': True, 'sha256': hashlib.sha256(b'wrong' if corrupt else data).hexdigest(), 'pages': 1}
        with a.db() as db:
            db.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (file_id, self.owner, 'current.pdf', 'application/pdf', len(data), time.time()),
            )
            db.execute(
                "INSERT INTO document_jobs(id,owner,session,turn_id,request_key,fingerprint,state,created,updated,file_id,report) VALUES (?,?,?,?,?,?,'completed',?,?,?,?)",
                (
                    secrets.token_hex(16),
                    self.owner,
                    sid,
                    turn,
                    secrets.token_hex(8),
                    'test',
                    time.time(),
                    time.time(),
                    file_id,
                    json.dumps(report),
                ),
            )

    def test_verified_pdf_finishes_before_a_subsequent_model_loop(self):
        sid = self.session()
        fid = secrets.token_hex(24)
        after_tool = []

        async def stream(client, upstream, native, headers, body):
            with a.db() as db:
                turn = db.execute("SELECT max(id) FROM messages WHERE session=? AND role='user'", (sid,)).fetchone()[0]
            self.verified_job(sid, turn, fid)
            yield 'tool.completed', {'tool_name': 'kchat_document', 'result': {'success': True, 'attachment_id': fid}}
            after_tool.append(True)
            yield 'run.failed', {'error': 'Model output entered a repetition loop'}

        events = self.chat(sid, FAILED_PROMPT, stream)
        complete = [e for e in events if e['type'] == 'complete']
        self.assertEqual(len(complete), 1, events)
        self.assertEqual([f['id'] for f in complete[0]['files']], [fid])
        self.assertFalse(after_tool, 'Do not ask the model to regenerate or narrate a validated PDF')
        self.assertFalse(any(e['type'] == 'error' for e in events))

    def test_corrupt_pdf_is_not_reported_as_a_success_to_hide_a_loop(self):
        sid = self.session()
        fid = secrets.token_hex(24)

        async def stream(client, upstream, native, headers, body):
            with a.db() as db:
                turn = db.execute("SELECT max(id) FROM messages WHERE session=? AND role='user'", (sid,)).fetchone()[0]
            self.verified_job(sid, turn, fid, corrupt=True)
            yield 'tool.completed', {'tool_name': 'kchat_document', 'result': {'success': True, 'attachment_id': fid}}
            yield 'run.failed', {'error': 'Model output entered a repetition loop'}

        events = self.chat(sid, FAILED_PROMPT, stream)
        self.assertFalse(any(e['type'] == 'complete' for e in events))
        self.assertTrue(any(e['type'] == 'error' for e in events))


if __name__ == '__main__':
    unittest.main()
