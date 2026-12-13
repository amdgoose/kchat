"""Account and RAG regressions, using the isolated database created by test_app."""

import io
import json
import secrets
import time
import unittest
from unittest.mock import patch
import test_app
import app as a
import features as f
from fastapi.testclient import TestClient


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.owner = secrets.token_hex(16)
        self.password = 'test-password-long-enough'
        self.token = secrets.token_hex(32)
        self.phone = '+336' + str(secrets.randbelow(100_000_000)).zfill(8)
        self.c = TestClient(a.app, base_url='https://testserver')
        self.h = {'Origin': 'https://testserver', 'X-KChat-Request': '1'}
        with a.db() as c:
            c.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (
                    self.owner,
                    self.owner + '@example.invalid',
                    'Test',
                    'Person',
                    self.phone,
                    False,
                    a.password_hash(self.password),
                    time.time(),
                ),
            )
            c.execute('INSERT INTO logins VALUES (?,?,?)', (a.digest(self.token), self.owner, time.time() + 3600))
        self.c.cookies.set(a.COOKIE, self.token)

    def post(self, url, data):
        return self.c.post(url, json=data, headers=self.h)

    def upload(self, name, text, parent=None):
        r = self.c.post(
            '/api/library/upload',
            params={'name': name, **({'parent': parent} if parent else {})},
            content=text.encode(),
            headers=self.h,
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()['id']

    def test_profile_preferences_and_email_immutable(self):
        p = {'first': 'Nouveau', 'last': 'Nom', 'phone': self.phone, 'whatsapp': True}
        self.assertEqual(self.post('/api/profile', p).status_code, 200)
        self.assertEqual(self.post('/api/profile', {**p, 'email': 'stolen@example.com'}).status_code, 422)
        r = self.post('/api/profile/preferences', {'language': 'de', 'theme': 'minitel', 'color': 'orange'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.get('/api/profile').json()['preferences']['language'], 'de')
        self.assertEqual(
            self.post('/api/profile/preferences', {'language': 'xx', 'theme': 'x', 'color': 'x'}).status_code, 422
        )

    def test_password_requires_current_and_revokes_other_devices(self):
        extra = secrets.token_hex(32)
        with a.db() as c:
            c.execute('INSERT INTO logins VALUES (?,?,?)', (a.digest(extra), self.owner, time.time() + 3600))
        self.assertEqual(
            self.post(
                '/api/profile/password', {'current_password': 'wrong', 'password': 'new-password-long'}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                '/api/profile/password', {'current_password': self.password, 'password': 'new-password-long'}
            ).status_code,
            200,
        )
        self.assertEqual(self.c.get('/api/profile').status_code, 200)
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT 1 FROM logins WHERE token=?', (a.digest(extra),)).fetchone())

    def test_verified_phone_recovery_one_use(self):
        sent = []
        with patch.object(f, 'send_code', side_effect=lambda phone, code, language: sent.append(code)):
            r = self.post('/api/profile/phone/request', {'current_password': self.password})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(
                self.post(
                    '/api/profile/phone/confirm', {'challenge': r.json()['challenge'], 'code': sent[-1]}
                ).status_code,
                200,
            )
            self.assertTrue(self.c.get('/api/profile').json()['phone_verified'])
            r = self.post('/api/auth/phone/request', {'phone': self.phone})
            self.assertEqual(r.status_code, 200)
            payload = {'challenge': r.json()['challenge'], 'code': sent[-1], 'password': 'replacement-password'}
            self.assertEqual(self.post('/api/auth/phone/reset', payload).status_code, 200)
            self.assertEqual(self.c.get('/api/profile').status_code, 401)
            self.assertEqual(self.post('/api/auth/phone/reset', payload).status_code, 400)

    def test_unverified_phone_cannot_recover_and_attempt_limit(self):
        with patch.object(f, 'send_code') as send:
            r = self.post('/api/auth/phone/request', {'phone': self.phone})
            self.assertEqual(r.status_code, 200)
            send.assert_not_called()
            self.assertEqual(
                self.post(
                    '/api/auth/phone/reset',
                    {'challenge': r.json()['challenge'], 'code': '000000', 'password': 'replacement-password'},
                ).status_code,
                400,
            )
        sent = []
        with patch.object(f, 'send_code', side_effect=lambda phone, code, language: sent.append(code)):
            r = self.post('/api/profile/phone/request', {'current_password': self.password})
            token = r.json()['challenge']
            wrong = '000000' if sent[-1] != '000000' else '111111'
            for _ in range(5):
                self.assertEqual(
                    self.post('/api/profile/phone/confirm', {'challenge': token, 'code': wrong}).status_code, 400
                )
            self.assertEqual(
                self.post('/api/profile/phone/confirm', {'challenge': token, 'code': sent[-1]}).status_code, 400
            )

    def test_phone_change_revokes_recovery_binding(self):
        with a.db() as c:
            c.execute('INSERT INTO phone_bindings VALUES (?,?)', (self.phone, self.owner))
        self.post('/api/profile', {'first': 'Test', 'last': 'Person', 'phone': '', 'whatsapp': False})
        self.assertFalse(self.c.get('/api/profile').json()['phone_verified'])
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT * FROM phone_bindings WHERE owner=?', (self.owner,)).fetchone())

    def test_folder_retrieval_is_scoped_and_deletion_reclaims_space(self):
        folder = self.post('/api/library/folders', {'name': 'Atlas'}).json()['id']
        first = self.upload('budget.txt', 'Le budget du projet Atlas est de 125 euros.', folder)
        self.upload('private.txt', 'Le budget caché est de 999 euros.')
        context, sources = f.retrieve(self.owner, [folder], 'Quel est le budget Atlas ?')
        self.assertIn('125 euros', context)
        self.assertNotIn('999 euros', context)
        self.assertEqual(sources[0]['id'], first)
        with self.assertRaises(a.HTTPException):
            f.retrieve('someone-else', [folder], 'budget')
        self.assertEqual(self.post('/api/library/' + folder + '/move', {'parent': folder}).status_code, 422)
        before = self.c.get('/api/library').json()['used']
        self.assertEqual(self.post('/api/library/' + folder + '/delete', {}).status_code, 200)
        after = self.c.get('/api/library').json()['used']
        self.assertLess(after, before)
        with a.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM chunks WHERE document=?', (first,)).fetchone()[0], 0)

    def test_quota_enforced_atomically_and_empty_scan_not_retrievable(self):
        with patch.object(f, 'STORAGE_LIMIT', 15):
            self.upload('one.txt', '1234567890')
            r = self.c.post('/api/library/upload?name=two.txt', content=b'1234567890', headers=self.h)
            self.assertEqual(r.status_code, 413, r.text)
        self.assertEqual(len(self.c.get('/api/library').json()['nodes']), 1)

    def test_source_preview_returns_requested_excerpt(self):
        doc = self.upload('long.txt', 'a' * 1900 + 'SECOND PASSAGE' + 'b' * 2400)
        response = self.c.get('/api/library/' + doc + '/text?excerpt=2')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['text'].startswith('SECOND PASSAGE'))

    def test_session_selection_and_source_citations_persist(self):
        doc = self.upload('manual.txt', 'Atlas uses the codeword sunflower. The budget is 125 euros.')
        sid = 'rag-' + self.owner
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'native-' + sid, 'RAG', time.time()),
            )
        self.assertEqual(self.post('/api/sessions/' + sid + '/documents', {'ids': [doc]}).status_code, 200)
        self.assertEqual(self.c.get('/api/sessions/' + sid).json()['documents'], [doc])
        outer = self

        class Upstream:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def aiter_lines(self):
                yield 'event: assistant.completed'
                yield 'data: ' + json.dumps({'content': '125 euros [Source 1].'})
                yield 'event: run.completed'
                yield 'data: ' + json.dumps({'usage': {'total_tokens': 12}})

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            def stream(self, *args, **kwargs):
                outer.assertIn('sunflower', kwargs['json']['message'])
                outer.assertIn('Source 1', kwargs['json']['message'])
                return Upstream()

        with (
            patch.object(a.httpx, 'AsyncClient', Client),
            patch.object(a, 'headers', return_value={}),
            patch.object(a, 'model_config', return_value={}),
        ):
            r = self.post(
                '/api/sessions/' + sid + '/chat', {'text': 'What is the budget of Atlas?', 'documents': [doc]}
            )
        self.assertIn('"type": "complete"', r.text, r.text)
        last = self.c.get('/api/sessions/' + sid).json()['messages'][-1]
        self.assertEqual(last['sources'][0]['name'], 'manual.txt')


if __name__ == '__main__':
    unittest.main(verbosity=2)
