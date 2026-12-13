import json
import base64
import io
import zipfile
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import test_features
import app as a
import account_tools as t


class AccountToolTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def session(self):
        sid = a.secrets.token_hex(16)
        native = 'native-' + sid
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'QA', time.time()),
            )
        # Positive transport tests start with a real user request, not tool-only authority.
        with a.db() as c:
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Envoie-moi le fichier par email et WhatsApp.', '[]', time.time()),
            )
        return sid, native

    def test_identity_and_missing_phone(self):
        sid, native = self.session()
        self.assertEqual(t.identity(native)['id'], self.owner)
        with self.assertRaises(ValueError):
            t.identity('arbitrary-session')
        with a.db() as c:
            c.execute('UPDATE users SET phone=? WHERE id=?', ('', self.owner))
        with patch.object(t, 'send_whatsapp') as send:
            result = t.send({'channel': 'whatsapp', 'text': 'Hello', 'request_id': 'missing-phone'}, native)
            self.assertTrue(result['needs_profile'])
            send.assert_not_called()

    def test_profile_distinguishes_kchat_from_personal_site(self):
        sid, native = self.session()
        with a.db() as c:
            c.execute('INSERT INTO account_sites(owner,slug) VALUES (?,?)', (self.owner, 'arnaud_toure'))
        profile = t.profile({}, native)
        self.assertEqual(profile['kchat_url'], 'https://kchat.toure.pro/')
        self.assertEqual(profile['personal_site_url'], 'https://khassoum.toure.pro/sites/arnaud_toure/')
        self.assertNotIn('site_url', profile)
        self.assertIn('pas du destinataire', profile['instruction'])

    def test_profile_contacts_and_fresh_context_are_account_scoped(self):
        sid, native = self.session()
        other = a.secrets.token_hex(16)
        with a.db() as c:
            c.execute(
                'INSERT INTO users SELECT ?,?,first,last,?,whatsapp,password,created FROM users WHERE id=?',
                (other, 'other@example.invalid', '+12025550143', self.owner),
            )
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('other-contact-' + other, other, 'native-' + other, 'QA', time.time()),
            )
        p = t.profile({}, native)
        self.assertEqual(p['email'], self.owner + '@example.invalid')
        self.assertEqual(p['phone'], self.phone)
        self.assertFalse(p['send_to_self']['recipient_required'])
        self.assertEqual(t.profile({}, 'native-' + other)['phone'], '+12025550143')
        self.assertIn('"whatsapp_available": true', t.contact_context(native))
        with a.db() as c:
            c.execute('UPDATE users SET phone=? WHERE id=?', ('', self.owner))
        self.assertIsNone(t.profile({}, native)['phone'])
        self.assertIn('"whatsapp_available": false', t.contact_context(native))
        self.assertIn('"whatsapp_available": true', t.contact_context('native-' + other))

    def test_send_to_me_uses_current_profile_and_cannot_override_recipient(self):
        sid, native = self.session()
        with a.db() as c:
            c.execute('UPDATE users SET phone=? WHERE id=?', ('+12025550142', self.owner))
        for channel, transport, field, expected in [
            ('email', 'send_email', 'email', self.owner + '@example.invalid'),
            ('whatsapp', 'send_whatsapp', 'phone', '+12025550142'),
        ]:
            with patch.object(t, transport) as send:
                args = {'channel': channel, 'text': 'Requested text', 'request_id': 'self-' + channel}
                self.assertTrue(t.send_to_me(args, native)['success'])
                self.assertEqual(send.call_args.args[0][field], expected)
                self.assertTrue(t.send_to_me(args, native)['success'])
                send.assert_called_once()
                with self.assertRaises(ValueError):
                    t.send_to_me({**args, 'recipient': 'someone@example.invalid'}, native)
                with self.assertRaises(ValueError):
                    t.send_to_me(args, 'unrelated-session')
                send.assert_called_once()

    def test_send_to_me_attachment_is_owned_and_missing_phone_is_reported(self):
        sid, native = self.session()
        fid = a.secrets.token_hex(24)
        (a.DATA / 'files' / fid).write_text('Requested document')
        with a.db() as c:
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (fid, self.owner, 'document.txt', 'text/plain', 18, time.time()),
            )
        with patch.object(t, 'send_email') as send:
            self.assertTrue(
                t.send_to_me({'channel': 'email', 'file': fid, 'request_id': 'self-document'}, native)['success']
            )
            self.assertEqual(send.call_args.args[-1]['id'], fid)
            other = a.secrets.token_hex(16)
            with a.db() as c:
                c.execute(
                    'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                    (other, other + '@example.invalid', self.owner),
                )
                c.execute('UPDATE files SET owner=? WHERE id=?', (other, fid))
            with self.assertRaises(ValueError):
                t.send_to_me({'channel': 'email', 'file': fid, 'request_id': 'other-document'}, native)
            send.assert_called_once()
        with a.db() as c:
            c.execute('UPDATE users SET phone=? WHERE id=?', ('', self.owner))
        with patch.object(t, 'send_whatsapp') as send:
            r = t.send_to_me({'channel': 'whatsapp', 'text': 'Hello', 'request_id': 'self-missing'}, native)
            self.assertFalse(r['success'])
            self.assertTrue(r['needs_profile'])
            send.assert_not_called()

    def test_chat_injects_current_account_availability_each_turn(self):
        sid, native = self.session()
        bodies = []

        async def stream(client, upstream, native_id, headers, body):
            bodies.append(body)
            yield 'assistant.completed', {'content': 'OK'}
            yield 'run.completed', {}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            r = self.c.post(
                '/api/sessions/' + sid + '/chat',
                json={'text': 'Envoie-moi ce texte par email', 'files': [], 'documents': []},
                headers=self.h,
            )
            self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(bodies), 1)
        self.assertIn('CURRENT AUTHENTICATED PROFILE', bodies[0]['system_message'])
        self.assertIn('"whatsapp_available": true', bodies[0]['system_message'])
        with a.db() as c:
            c.execute('UPDATE users SET phone=? WHERE id=?', ('', self.owner))
        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            self.c.post(
                '/api/sessions/' + sid + '/chat',
                json={'text': 'Mon WhatsApp', 'files': [], 'documents': []},
                headers=self.h,
            )
        self.assertIn('"whatsapp_available": false', bodies[1]['system_message'])

    def test_owned_media_send_and_deduplication(self):
        sid, native = self.session()
        with tempfile.TemporaryDirectory() as d, patch.object(t, 'MEDIA_ROOTS', [Path(d)]):
            path = Path(d) / 'sample.png'
            path.write_bytes(b'fake image for mocked transport')
            image = t.generated(native, path)
        self.assertEqual(t.artifacts(sid, 0)[0]['id'], image['id'])
        for channel, transport in [('whatsapp', 'send_whatsapp'), ('email', 'send_email')]:
            with patch.object(t, transport) as send:
                args = {'channel': channel, 'text': 'Voici', 'file': 'latest_image', 'request_id': 'qa-send-' + channel}
                self.assertTrue(t.send(args, native)['success'])
                self.assertTrue(t.send(args, native)['success'])
                send.assert_called_once()
                self.assertEqual(send.call_args.args[0]['id'], self.owner)
                self.assertEqual(send.call_args.args[-1]['id'], image['id'])
        other = {**t.identity(native), 'id': 'another-account'}
        with self.assertRaises(ValueError):
            t.file_for(other, image['id'])
        with self.assertRaises(ValueError):
            t.generated(native, Path('/etc/passwd'))

    def test_uncertain_send_does_not_retry(self):
        sid, native = self.session()
        with patch.object(t, 'send_whatsapp', side_effect=TimeoutError) as send:
            args = {'channel': 'whatsapp', 'text': 'hello', 'request_id': 'uncertain-send'}
            self.assertEqual(t.send(args, native)['state'], 'uncertain')
            self.assertFalse(t.send(args, native)['success'])
            send.assert_called_once()

    def test_pdf_request_cannot_send_an_old_image(self):
        sid, native = self.session()
        with tempfile.TemporaryDirectory() as folder, patch.object(t, 'MEDIA_ROOTS', [Path(folder)]):
            image = Path(folder) / 'chat.png'
            image.write_bytes(b'old image')
            t.generated(native, image)
        with a.db() as c:
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Tu m’as envoyé le fichier PDF par email ?', '[]', time.time()),
            )
        with patch.object(t, 'send_email') as send:
            with self.assertRaises(ValueError):
                t.send_to_me({'channel': 'email', 'file': 'latest_file', 'request_id': 'wrong-pdf-send'}, native)
            send.assert_not_called()
        with a.db() as c:
            self.assertIsNone(
                c.execute(
                    'SELECT 1 FROM account_deliveries WHERE owner=? AND key=?', (self.owner, 'wrong-pdf-send')
                ).fetchone()
            )

    def test_latest_pdf_and_declared_type_select_and_validate_actual_pdf(self):
        sid, native = self.session()
        import sandbox_service

        exported = sandbox_service.export(
            t.identity(native), {'name': 'comparison.pdf', 'data': base64.b64encode(b'%PDF-1.7\nQA\n%%EOF').decode()}
        )
        attachment = t.file_for(t.identity(native), exported['attachment_id'])
        with tempfile.TemporaryDirectory() as folder, patch.object(t, 'MEDIA_ROOTS', [Path(folder)]):
            image = Path(folder) / 'chat.png'
            image.write_bytes(b'later image')
            t.generated(native, image)
        self.assertEqual(t.file_for(t.identity(native), 'latest_pdf')['id'], attachment['id'])
        with patch.object(t, 'send_email') as send:
            self.assertTrue(
                t.send_to_me(
                    {'channel': 'email', 'file': 'latest_pdf', 'file_type': 'pdf', 'request_id': 'correct-pdf-send'},
                    native,
                )['success']
            )
            self.assertEqual(send.call_args.args[-1]['id'], attachment['id'])
            with self.assertRaises(ValueError):
                t.send_to_me(
                    {'channel': 'email', 'file': 'latest_file', 'file_type': 'pdf', 'request_id': 'declared-pdf-send'},
                    native,
                )
            send.assert_called_once()

    def test_invalid_pdf_header_never_reaches_transport(self):
        sid, native = self.session()
        import sandbox_service

        sandbox_service.export(
            t.identity(native), {'name': 'invalid.pdf', 'data': base64.b64encode(b'not a PDF').decode()}
        )
        with patch.object(t, 'send_email') as send:
            with self.assertRaises(ValueError):
                t.send_to_me(
                    {'channel': 'email', 'file': 'latest_pdf', 'file_type': 'pdf', 'request_id': 'invalid-pdf-send'},
                    native,
                )
            send.assert_not_called()

    def test_external_destinations_and_recipient_deduplication(self):
        sid, native = self.session()
        with a.db() as c:
            c.execute('UPDATE users SET phone=? WHERE id=?', ('', self.owner))
        for channel, recipient, expected, transport, field in [
            ('email', 'invite@example.invalid', 'invite@example.invalid', 'send_email', 'email'),
            ('whatsapp', '00 1 (202) 555-0142', '+12025550142', 'send_whatsapp', 'phone'),
        ]:
            with patch.object(t, transport) as send:
                args = {
                    'channel': channel,
                    'recipient': recipient,
                    'text': 'Hello',
                    'request_id': 'external-' + channel,
                }
                self.assertTrue(t.send(args, native)['success'])
                self.assertEqual(send.call_args.args[0][field], expected)
                self.assertEqual(send.call_args.args[0]['id'], self.owner)
                self.assertTrue(t.send(args, native)['success'])
                send.assert_called_once()
                with self.assertRaises(ValueError):
                    t.send(
                        {**args, 'recipient': 'other@example.invalid' if channel == 'email' else '+12025550143'}, native
                    )
        with a.db() as c:
            self.assertEqual(c.execute('SELECT phone FROM users WHERE id=?', (self.owner,)).fetchone()[0], '')

    def test_invalid_destinations_are_not_sent(self):
        sid, native = self.session()
        for channel, recipient in [
            ('email', 'a@example.com\r\nBcc: b@example.com'),
            ('email', 'a@example.com,b@example.com'),
            ('email', 'Name <a@example.com>'),
            ('whatsapp', '0612345678'),
            ('whatsapp', '123@g.us'),
            ('email', ''),
        ]:
            with patch.object(t, 'send_email') as email, patch.object(t, 'send_whatsapp') as wa:
                with self.assertRaises(ValueError):
                    t.send(
                        {
                            'channel': channel,
                            'recipient': recipient,
                            'text': 'Hello',
                            'request_id': 'invalid-destination',
                        },
                        native,
                    )
                email.assert_not_called()
                wa.assert_not_called()

    def test_new_upload_beats_previous_generated_file(self):
        sid, native = self.session()
        with tempfile.TemporaryDirectory() as d, patch.object(t, 'MEDIA_ROOTS', [Path(d)]):
            path = Path(d) / 'sample.png'
            path.write_bytes(b'image')
            image = t.generated(native, path)
        fid = a.secrets.token_hex(24)
        (a.DATA / 'files' / fid).write_text('new document')
        with a.db() as c:
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, self.owner, 'recent.txt', 'text/plain', 12, time.time())
            )
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Send this', json.dumps([{'id': fid}]), time.time() + 1),
            )
        self.assertEqual(t.file_for(t.identity(native), 'latest_file')['id'], fid)
        self.assertEqual(t.file_for(t.identity(native), 'latest_image')['id'], image['id'])
        self.assertEqual(t.files({'query': 'recent'}, native)['files'][0]['id'], fid)

    def test_sites_isolated_path_validation_and_quota(self):
        sid, native = self.session()
        with tempfile.TemporaryDirectory() as d, patch.object(t, 'SITES', Path(d)):
            result = t.site(
                {
                    'action': 'publish',
                    'files': [
                        {'path': 'index.html', 'content': '<h1>Bonjour</h1>'},
                        {'path': 'assets/main.css', 'content': 'body{color:green}'},
                    ],
                },
                native,
            )
            self.assertTrue(result['success'])
            self.assertIn('/sites/person_test', result['url'])
            self.assertEqual(t.site({'action': 'read', 'path': 'index.html'}, native)['content'], '<h1>Bonjour</h1>')
            self.assertEqual(len(t.site({'action': 'list'}, native)['files']), 2)
            for path in ['../index.html', '/index.html', 'a/../../index.html', '.secret.txt', 'a\\b.html', 'x.php']:
                with self.assertRaises(ValueError):
                    t.site({'action': 'publish', 'files': [{'path': path, 'content': 'bad'}]}, native)
            with a.db() as c:
                owner2 = a.secrets.token_hex(16)
                c.execute(
                    'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                    (owner2, owner2 + '@example.invalid', self.owner),
                )
                c.execute(
                    'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                    ('other-site', owner2, 'other-native', 'QA', time.time()),
                )
            other = t.site({'action': 'publish', 'files': [{'path': 'index.html', 'content': 'Other'}]}, 'other-native')
            self.assertNotEqual(result['url'], other['url'])
            self.assertEqual(t.site({'action': 'read', 'path': 'index.html'}, native)['content'], '<h1>Bonjour</h1>')
            with patch.object(t, 'LIMIT', 1):
                with self.assertRaises(ValueError):
                    t.site({'action': 'publish', 'files': [{'path': 'index.html', 'content': 'Over quota'}]}, native)

    def test_site_zip_download_is_real_and_owned(self):
        sid, native = self.session()
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as z:
            z.writestr('calc', b'ELF test fixture')
        raw = stream.getvalue()
        fid = a.secrets.token_hex(24)
        (a.DATA / 'files' / fid).write_bytes(raw)
        with a.db() as c:
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (fid, self.owner, 'calc.zip', 'application/zip', len(raw), time.time()),
            )
        with tempfile.TemporaryDirectory() as d, patch.object(t, 'SITES', Path(d)):
            result = t.site({'action': 'publish', 'files': [{'path': 'calc/calc.zip', 'file_id': fid}]}, native)
            self.assertEqual(result['files'][0]['url'], result['url'] + 'calc/calc.zip')
            self.assertEqual((Path(d) / 'person_test/calc/calc.zip').read_bytes(), raw)
            with self.assertRaises(ValueError):
                t.site({'action': 'publish', 'files': [{'path': 'fake.zip', 'content': '{b64}'}]}, native)
            (a.DATA / 'files' / fid).write_bytes(b'not a ZIP')
            with self.assertRaises(ValueError):
                t.site({'action': 'publish', 'files': [{'path': 'bad.zip', 'file_id': fid}]}, native)
            (a.DATA / 'files' / fid).write_bytes(raw)
            with a.db() as c:
                c.execute(
                    'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                    ('another-account', 'another@example.invalid', self.owner),
                )
                c.execute('UPDATE files SET owner=? WHERE id=?', ('another-account', fid))
            with self.assertRaises(ValueError):
                t.site({'action': 'publish', 'files': [{'path': 'foreign.zip', 'file_id': fid}]}, native)

    def test_workspace_export_returns_direct_private_link(self):
        import sandbox_tools as sandbox

        with (
            patch.object(sandbox, 'call', return_value={'attachment_id': 'abc', 'name': 'calc.zip'}),
            patch.dict(sandbox.os.environ, {'KCHAT_ORIGIN': 'https://kchat.toure.pro'}),
        ):
            result = sandbox.workspace({'action': 'export', 'path': 'calc.zip'}, 'native')
        self.assertEqual(result['download_url'], 'https://kchat.toure.pro/api/files/abc')
        self.assertIn('file_id', result['instruction'])

    def test_compressed_session_keeps_identity(self):
        sid, native = self.session()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'state.db'
            with sqlite3.connect(path) as c:
                c.execute('CREATE TABLE sessions(id TEXT,parent_session_id TEXT)')
                c.execute('INSERT INTO sessions VALUES (?,?)', ('compressed', native))
            with patch.object(t, 'NATIVE_DB', path):
                self.assertEqual(t.identity('compressed')['id'], self.owner)


if __name__ == '__main__':
    unittest.main()
