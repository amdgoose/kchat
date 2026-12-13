import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

temp = tempfile.TemporaryDirectory()
os.environ['KCHAT_DATA'] = temp.name
os.environ['KCHAT_REFERENCE_DB'] = str(Path(temp.name) / 'references.sqlite3')
os.environ['KCHAT_REFERENCE_DIR'] = str(Path(temp.name) / 'references')
os.environ['KCHAT_ORIGIN'] = 'https://testserver'
from fastapi.testclient import TestClient
import app as a
from public_text import PublicTextStream, public_final_text


class PublicStreamTests(unittest.TestCase):
    def test_reference_never_leaks_at_any_chunk_boundary(self):
        references = [
            'MEDIA: /home/arnaud/HERMES/generated-images/private.png',
            '![Image](/home/arnaud/HERMES/generated-images/private.png)',
            '`/srv/private/image.png`',
            'file:///tmp/private.png',
            'sandbox:/mnt/data/private.png',
            'MEDIA: data:image/png;base64,aGVsbG8=',
            'C:\\Users\\private\\image.png',
            '![Vidéo](kchat://attachment/private?mime=video/mp4)',
            'kchat://attachment/private?mime=image/png',
            '![Image](KCHAT://attachment/private?mime=image/png)',
        ]
        for ref in references:
            source = 'Voici ton image.\n' + ref + '\nBonne journée !'
            for split in range(len(source) + 1):
                stream = PublicTextStream()
                visible = stream.feed(source[:split]) + stream.feed(source[split:])
                self.assertNotIn('private', visible, (ref, split))
                self.assertNotIn('/home', visible, (ref, split))
                self.assertNotIn('MEDIA:', visible, (ref, split))
                self.assertNotIn('base64', visible, (ref, split))
                self.assertNotIn('kchat:', visible.lower(), (ref, split))
                self.assertIn('Voici ton image.', visible)
            stream = PublicTextStream()
            visible = ''.join(stream.feed(c) for c in source)
            self.assertNotIn('private', visible)

    def test_regular_text_still_streams(self):
        s = PublicTextStream()
        self.assertEqual(s.feed('Bonjour '), 'Bonjour ')
        self.assertEqual(s.feed('tout le '), 'tout le ')
        self.assertEqual(s.feed('monde !'), 'monde ')
        self.assertIn('https://example.com/home/page', s.feed('\nhttps://example.com/home/page\n'))

    def test_final_and_interrupted_text_hide_local_links(self):
        raw = 'Voilà !\n![Image](/home/arnaud/private image.png)\nMEDIA: file:///tmp/secret.png\nSuite.'
        self.assertEqual(public_final_text(raw), 'Voilà !\nSuite.')

    def test_final_text_hides_internal_media_links_and_preserves_caption(self):
        for mime in ('image/png', 'video/mp4', 'audio/ogg'):
            raw = (
                'Voici ton média :\n![Aperçu](kchat://attachment/' + 'f' * 48 + '?mime=' + mime + '))\nBonne journée !'
            )
            self.assertEqual(public_final_text(raw), 'Voici ton média :\nBonne journée !')


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(a.app, base_url='https://testserver')
        self.h = {'Origin': 'https://testserver', 'X-KChat-Request': '1'}
        self.email = 'test-' + a.secrets.token_hex(5) + '@example.com'
        self.password = 'correct horse battery staple!'
        self.tokens = []
        self.mail = patch.object(
            a, 'send_mail', side_effect=lambda address, token, kind='activate': self.tokens.append(token)
        )
        self.mail.start()

    def tearDown(self):
        self.mail.stop()

    def post(self, url, data):
        return self.c.post(url, json=data, headers=self.h)

    def register(self):
        return self.post(
            '/api/auth/register', {'first': 'Test', 'last': 'Person', 'email': self.email, 'password': self.password}
        )

    def activate(self):
        self.assertEqual(self.register().status_code, 200)
        self.assertEqual(self.post('/api/auth/activate', {'token': self.tokens[-1]}).status_code, 200)
        self.assertEqual(
            self.post('/api/auth/login', {'email': self.email, 'password': self.password}).status_code, 200
        )
        with a.db() as c:
            return c.execute('SELECT id FROM users WHERE email=?', (self.email,)).fetchone()[0]

    def test_activation_once_and_login(self):
        self.register()
        self.assertEqual(
            self.post('/api/auth/login', {'email': self.email, 'password': self.password}).status_code, 401
        )
        token = self.tokens[-1]
        self.assertEqual(self.post('/api/auth/activate', {'token': token}).status_code, 200)
        self.assertEqual(self.post('/api/auth/activate', {'token': token}).status_code, 400)
        r = self.post('/api/auth/login', {'email': self.email, 'password': self.password})
        self.assertEqual(r.status_code, 200)
        self.assertIn('HttpOnly', r.headers['set-cookie'])
        self.assertIn('Secure', r.headers['set-cookie'])

    def test_expired_activation(self):
        self.register()
        with a.db() as c:
            c.execute('UPDATE pending SET expires=? WHERE email=?', (time.time() - 1, self.email))
        self.assertEqual(self.post('/api/auth/activate', {'token': self.tokens[-1]}).status_code, 400)

    def test_ownership_files_sessions_and_no_model_override(self):
        uid = self.activate()
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('mine', uid, 'native1', 'Mine', time.time()),
            )
            c.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                ('other', 'other-' + self.email, 'Other', 'Person', '', 0, a.DUMMY, time.time()),
            )
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('theirs', 'other', 'native2', 'Secret', time.time()),
            )
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                ('private', 'other', 'secret.txt', 'text/plain', 2, time.time()),
            )
        self.assertEqual(self.c.get('/api/sessions/theirs').status_code, 404)
        self.assertEqual(self.c.get('/api/files/private').status_code, 404)
        self.assertEqual(self.post('/api/sessions/mine/chat', {'text': 'hello', 'model': 'evil'}).status_code, 422)
        self.assertEqual(len(self.c.get('/api/sessions').json()), 1)

    def test_csrf_and_unauthenticated(self):
        self.assertEqual(self.c.get('/api/sessions').status_code, 401)
        self.assertEqual(
            self.c.post('/api/auth/login', json={'email': self.email, 'password': self.password}).status_code, 403
        )

    def test_upload_and_download(self):
        self.activate()
        r = self.c.post('/api/files?name=note.txt', content=b'hello document', headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.c.get('/api/files/' + r.json()['id']).content, b'hello document')
        self.assertEqual(self.c.post('/api/files?name=bad.exe', content=b'x', headers=self.h).status_code, 422)
        self.assertEqual(
            self.c.post('/api/files?name=bad.png', content=b'not an image', headers=self.h).status_code, 422
        )

    def test_reset_revokes_sessions(self):
        self.activate()
        self.post('/api/auth/forgot', {'email': self.email})
        token = self.tokens[-1]
        self.assertEqual(
            self.post('/api/auth/reset', {'token': token, 'password': 'a new good password!'}).status_code, 200
        )
        self.assertEqual(self.c.get('/api/sessions').status_code, 401)
        self.assertEqual(
            self.post('/api/auth/reset', {'token': token, 'password': 'a new good password!'}).status_code, 400
        )

    def test_resend_invalidates_old_link(self):
        self.register()
        old = self.tokens[-1]
        self.post('/api/auth/resend', {'email': self.email})
        self.assertEqual(self.post('/api/auth/activate', {'token': old}).status_code, 400)
        self.assertEqual(self.post('/api/auth/activate', {'token': self.tokens[-1]}).status_code, 200)

    def test_chat_stream_hides_path_but_delivers_image(self):
        uid = self.activate()
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('image-stream', uid, 'native-image', 'Image', time.time()),
            )
        raw = 'Voici ton image.\nMEDIA: /home/arnaud/HERMES/generated-images/private.png\n'

        class Upstream:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def aiter_lines(self):
                for char in raw:
                    yield 'event: assistant.delta'
                    yield 'data: ' + a.json.dumps({'delta': char})
                yield 'event: assistant.completed'
                yield 'data: ' + a.json.dumps({'content': 'Voici ton image.\nMEDIA: data:image/png;base64,aGVsbG8='})
                yield 'event: run.completed'
                yield 'data: ' + a.json.dumps({'usage': {'total_tokens': 12}})

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            def stream(self, *args, **kwargs):
                return Upstream()

        with (
            patch.object(a.httpx, 'AsyncClient', Client),
            patch.object(a, 'headers', return_value={}),
            patch.object(a, 'model_config', return_value={'default': 'test', 'provider': 'test'}),
        ):
            response = self.post('/api/sessions/image-stream/chat', {'text': 'Une image, merci.'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('/home', response.text)
        self.assertNotIn('HERMES', response.text)
        self.assertNotIn('private.png', response.text)
        events = [a.json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        final = next(e for e in events if e['type'] == 'complete')
        self.assertEqual(final['text'], 'Voici ton image.')
        self.assertEqual(len(final['files']), 1)
        self.assertEqual(self.c.get('/api/files/' + final['files'][0]['id']).content, b'hello')

    def test_new_upload_replaces_old_image_before_edit_and_isolates_session(self):
        uid = self.activate()
        import image_references as refs

        old = a.DATA / 'old-test-image'
        old.write_bytes(b'previous cat')
        refs.remember_reference('native-edit', old)
        refs.remember_reference('another-conversation', old)
        fid = 'new-upload-reference'
        (a.DATA / 'files' / fid).write_bytes(b'new figurine with ball')
        with a.db() as c:
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, uid, 'figurine.jpg', 'image/jpeg', 22, time.time())
            )
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('edit-ref', uid, 'native-edit', 'Edit', time.time()),
            )

        def previous(native):
            with a.sqlite3.connect(refs.REFERENCE_DB) as c:
                path = c.execute('SELECT path FROM images WHERE session=?', (native,)).fetchone()[0]
            return Path(path).read_bytes()

        class Upstream:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def aiter_lines(self):
                yield 'event: assistant.completed'
                yield 'data: ' + a.json.dumps({'content': 'Image modifiée.\nMEDIA: data:image/png;base64,ZWRpdGVk'})
                yield 'event: run.completed'
                yield 'data: ' + a.json.dumps({'session_id': 'native-edit-compressed', 'usage': {}})

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            def stream(inner, *args, **kwargs):
                self.assertEqual(previous('native-edit'), b'new figurine with ball')
                self.assertIn('edit_previous=true', kwargs['json']['system_message'])
                return Upstream()

        from unittest.mock import AsyncMock

        attached = [{'id': fid, 'name': 'figurine.jpg', 'mime': 'image/jpeg', 'size': 22}]
        with (
            patch.object(a, 'input_content', new=AsyncMock(return_value=('Retire le ballon.', attached))),
            patch.object(a.httpx, 'AsyncClient', Client),
            patch.object(a, 'headers', return_value={}),
            patch.object(a, 'model_config', return_value={}),
        ):
            response = self.post('/api/sessions/edit-ref/chat', {'text': 'Retire le ballon.', 'files': [fid]})
        self.assertIn('"type": "complete"', response.text, response.text)
        self.assertEqual(previous('native-edit-compressed'), b'edited')
        self.assertEqual(previous('another-conversation'), b'previous cat')
        self.assertFalse(a.bind_image_reference('native-edit-compressed', uid, []))
        self.assertEqual(previous('native-edit-compressed'), b'edited')
        with self.assertRaises(a.HTTPException):
            a.bind_image_reference('foreign-session', 'not-the-owner', attached)


if __name__ == '__main__':
    unittest.main(verbosity=2)
