import importlib.util
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_features
import app as a
import admin_accounts as admin
from fastapi import FastAPI
from fastapi.testclient import TestClient


class AdminTests(unittest.TestCase):
    def setUp(self):
        test_features.FeatureTests.setUp(self)
        self.email = self.owner + '@example.invalid'
        self.key = secrets.token_hex(32)
        (a.DATA / 'admin-bridge.key').write_text(self.key)
        self.admin = TestClient(a.app, base_url='https://testserver', client=('127.0.0.1', 1234))
        self.ah = {**self.h, 'X-KChat-Admin-Key': self.key}
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        for name, value in [('HOME', self.home / 'native')]:
            p = patch.object(a, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(a.account_tools, 'SITES', self.home / 'sites')
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(a.account_tools, 'MEDIA_ROOTS', [self.home / 'generated'])
        p.start()
        self.addCleanup(p.stop)

    def post(self, action, email=None):
        return self.admin.post(
            '/internal/kchat-admin/accounts/' + self.owner + '/' + action,
            headers=self.ah,
            json={'email': email or self.email},
        )

    def test_access_and_safe_listing(self):
        url = '/internal/kchat-admin/accounts'
        self.assertEqual(self.c.get(url).status_code, 403)
        self.assertEqual(self.admin.get(url).status_code, 403)
        self.assertEqual(self.c.get(url, headers=self.ah).status_code, 403)
        r = self.admin.get(url, headers=self.ah)
        self.assertEqual(r.status_code, 200, r.text)
        row = next(v for v in r.json()['accounts'] if v['id'] == self.owner)
        self.assertEqual(row['email'], self.email)
        self.assertNotIn('password', row)
        self.assertNotIn('token', row)
        self.assertEqual(self.post('delete', 'wrong@example.invalid').status_code, 422)

    def test_reset_email_expiry_one_use_and_session_revocation(self):
        with patch.object(a, 'deliver') as deliver:
            r = self.post('reset')
            self.assertEqual(r.status_code, 200, r.text)
            address, token, kind = deliver.call_args.args
            self.assertEqual((address, kind), (self.email, 'reset'))
        with a.db() as c:
            row = c.execute('SELECT * FROM resets WHERE owner=?', (self.owner,)).fetchone()
            self.assertLessEqual(row['expires'], time.time() + 600)
            self.assertEqual(row['token'], a.digest(token))
        payload = {'token': token, 'password': 'replacement-secure-password'}
        self.assertEqual(self.c.post('/api/auth/reset', json=payload, headers=self.h).status_code, 200)
        self.assertEqual(self.c.get('/api/me').status_code, 401)
        self.assertEqual(self.c.post('/api/auth/reset', json=payload, headers=self.h).status_code, 400)

    def test_reset_delivery_failure_removes_link(self):
        with patch.object(a, 'deliver', side_effect=OSError):
            self.assertEqual(self.post('reset').status_code, 503)
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT 1 FROM resets WHERE owner=?', (self.owner,)).fetchone())

    def test_pending_expired_registration_can_be_removed(self):
        email = 'pending-' + self.email
        with a.db() as c:
            c.execute(
                'INSERT INTO pending VALUES (?,?,?,?,?,?,?,?)',
                (email, 'Pending', 'Test', '', 0, 'unused', secrets.token_hex(20), time.time() - 30),
            )
        r = self.admin.get('/internal/kchat-admin/accounts', headers=self.ah)
        row = next(v for v in r.json()['accounts'] if v['email'] == email)
        self.assertEqual(row['status'], 'expired')
        r = self.admin.post(
            '/internal/kchat-admin/accounts/' + row['id'] + '/delete', headers=self.ah, json={'email': email}
        )
        self.assertEqual(r.status_code, 200, r.text)
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT 1 FROM pending WHERE email=?', (email,)).fetchone())

    def test_delete_busy_refuses_without_changes(self):
        a.running['qa-busy'] = {'owner': self.owner}
        try:
            self.assertEqual(self.post('delete').status_code, 409)
        finally:
            a.running.pop('qa-busy')
        self.assertEqual(self.c.get('/api/me').status_code, 200)

    def test_native_worker_artifacts_erase_exact_owned_keys(self):
        a.HOME.mkdir(parents=True)
        root = a.HOME / 'sessions'
        root.mkdir()
        for name in ('owned.json', 'owned.jsonl', 'request_dump_owned_1.json', 'other.json'):
            (root / name).write_text('private transcript')
        with sqlite3.connect(a.HOME / 'runs_idempotency.db') as c:
            c.execute('CREATE TABLE run_idempotency(run_id TEXT,status_json TEXT)')
            c.executemany('INSERT INTO run_idempotency VALUES (?,?)', [('owned-run', 'private'), ('other-run', 'keep')])
        admin.remove_native_artifacts(a, {'owned'}, ['owned-run'])
        self.assertEqual([p.name for p in root.iterdir()], ['other.json'])
        with sqlite3.connect(a.HOME / 'runs_idempotency.db') as c:
            self.assertEqual(c.execute('SELECT * FROM run_idempotency').fetchall(), [('other-run', 'keep')])

    def seed(self):
        sid = 'qa-' + secrets.token_hex(12)
        native = 'native-' + sid
        fid = secrets.token_hex(24)
        doc = secrets.token_hex(16)
        root = a.account_tools.SITES
        root.mkdir()
        (root / 'test_person').mkdir()
        (root / 'test_person/index.html').write_text('private site')
        (root / 'other_person').mkdir()
        (root / 'other_person/index.html').write_text('keep')
        (a.DATA / 'files' / fid).write_text('private')
        (a.DATA / 'files' / (fid + '.txt')).write_text('OCR')
        otherfile = a.DATA / 'files' / secrets.token_hex(24)
        otherfile.write_text('keep')
        original = self.home / 'generated/private.png'
        original.parent.mkdir()
        original.write_text('private')
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'Secret', time.time()),
            )
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, self.owner, 'secret.txt', 'text/plain', 7, time.time())
            )
            c.execute(
                'INSERT INTO library VALUES (?,?,?,?,?,?,?,?)',
                (doc, self.owner, None, 'file', 'secret', fid, 'ready', time.time()),
            )
            a.features.index_document(c, doc, 'private searchable content')
            c.execute('INSERT INTO library_extraction VALUES (?,?)', (doc, '{}'))
            msg = c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'private', '[]', time.time()),
            ).lastrowid
            c.execute('INSERT INTO message_sources VALUES (?,?)', (msg, '[]'))
            c.execute('INSERT INTO session_documents VALUES (?,?)', (sid, '[]'))
            c.execute('INSERT INTO account_sites VALUES (?,?)', (self.owner, 'test_person'))
            c.execute('INSERT INTO site_files VALUES (?,?,?)', (self.owner, 'index.html', 12))
            c.execute('INSERT INTO preferences VALUES (?,?)', (self.owner, '{}'))
            c.execute('INSERT INTO phone_bindings VALUES (?,?)', (self.phone, self.owner))
            c.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)', (fid, self.owner, sid, time.time()))
            c.execute('INSERT INTO account_artifact_origins VALUES (?,?,?)', (fid, self.owner, str(original)))
            c.execute(
                'INSERT INTO personal_notes VALUES (?,?,?,?)', (self.owner, 'private', 'private memory', time.time())
            )
            c.execute('INSERT INTO personal_browser VALUES (?,?)', (self.owner, '{"cookies":[]}'))
            c.execute('INSERT INTO personal_todos VALUES (?,?,?,?)', (self.owner, 'private', 'private task', 'pending'))
            c.execute(
                'INSERT INTO personal_reminders(id,owner,text,state) VALUES (?,?,?,?)',
                ('reminder-' + self.owner, self.owner, 'private reminder', 'paused'),
            )
            c.execute(
                'INSERT INTO agent_jobs(id,owner,prompt,state) VALUES (?,?,?,?)',
                ('job-' + self.owner, self.owner, 'private task', 'paused'),
            )
            c.execute(
                'INSERT INTO agent_runs(id,owner,kind,parent_session,job,native,state,result,request_body) VALUES (?,?,?,?,?,?,?,?,?)',
                (
                    'run-' + self.owner,
                    self.owner,
                    'delegate',
                    sid,
                    'job-' + self.owner,
                    'worker-' + native,
                    'completed',
                    'private result',
                    'private instructions',
                ),
            )
        a.remember_reference(native, a.DATA / 'files' / fid)
        return sid, native, fid, doc, otherfile

    def client(self, status=200):
        self.deleted = []
        parent = self

        class Client:
            def __init__(self, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def delete(self, url, **kw):
                parent.deleted.append(url)
                return SimpleNamespace(status_code=status)

        return Client

    def test_delete_cleans_owned_data_preserves_others(self):
        sid, native, fid, doc, other = self.seed()
        with patch.object(admin.httpx, 'AsyncClient', self.client()), patch.object(a, 'headers', return_value={}):
            r = self.post('delete')
            self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(any(native in url for url in self.deleted))
        self.assertTrue(any('worker-' + native in url for url in self.deleted))
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT 1 FROM users WHERE id=?', (self.owner,)).fetchone())
            for table in (
                'agent_runs',
                'agent_jobs',
                'personal_notes',
                'personal_browser',
                'personal_todos',
                'personal_reminders',
                'sessions',
                'files',
                'preferences',
                'phone_bindings',
                'account_sites',
                'site_files',
                'account_artifacts',
                'library',
                'logins',
                'admin_deletions',
            ):
                self.assertEqual(
                    c.execute('SELECT count(*) FROM ' + table + ' WHERE owner=?', (self.owner,)).fetchone()[0], 0, table
                )
            self.assertEqual(c.execute('SELECT count(*) FROM chunks WHERE document=?', (doc,)).fetchone()[0], 0)
        self.assertFalse((a.DATA / 'files' / fid).exists())
        self.assertFalse((a.DATA / 'files' / (fid + '.txt')).exists())
        self.assertFalse((a.account_tools.SITES / 'test_person').exists())
        self.assertFalse((self.home / 'generated/private.png').exists())
        self.assertTrue((a.account_tools.SITES / 'other_person/index.html').exists())
        self.assertTrue(other.exists())
        self.assertEqual(self.c.get('/api/me').status_code, 401)

    def test_failed_delete_can_resume_and_blocks_login(self):
        self.seed()
        with patch.object(admin.httpx, 'AsyncClient', self.client(503)), patch.object(a, 'headers', return_value={}):
            self.assertEqual(self.post('delete').status_code, 503)
        self.assertEqual(
            self.c.post(
                '/api/auth/login', headers=self.h, json={'email': self.email, 'password': self.password}
            ).status_code,
            403,
        )
        self.assertEqual(self.post('reset').status_code, 409)
        with patch.object(admin.httpx, 'AsyncClient', self.client(404)), patch.object(a, 'headers', return_value={}):
            r = self.post('delete')
            self.assertEqual(r.status_code, 200, r.text)


class DashboardAuthTests(unittest.TestCase):
    def test_only_interactive_arnaud_and_same_origin_can_mutate(self):
        path = Path(__file__).resolve().parent.parent / 'hermes_admin/dashboard/plugin_api.py'
        spec = importlib.util.spec_from_file_location('qa_admin_plugin', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        app = FastAPI()
        current = {'session': None}

        @app.middleware('http')
        async def identity(request, call_next):
            request.state.session = current['session']
            return await call_next(request)

        app.include_router(mod.router)
        client = TestClient(app)
        with patch.object(mod, 'forward', return_value={'accounts': []}) as forward:
            for provider, user in [('basic', 'other'), ('nous', 'arnaud')]:
                current['session'] = SimpleNamespace(provider=provider, user_id=user, expires_at=time.time() + 3600)
                self.assertEqual(client.get('/accounts').status_code, 403)
            current['session'] = None
            self.assertEqual(client.get('/accounts').status_code, 403)
            forward.assert_not_called()
            current['session'] = SimpleNamespace(provider='basic', user_id='arnaud', expires_at=time.time() + 3600)
            self.assertEqual(client.get('/accounts').status_code, 200)
            payload = {'email': 'test@example.invalid'}
            self.assertEqual(client.post('/accounts/user/delete', json=payload).status_code, 403)
            self.assertEqual(
                client.post(
                    '/accounts/user/delete',
                    json=payload,
                    headers={'Origin': 'https://evil.invalid', 'X-KChat-Admin-Request': '1'},
                ).status_code,
                403,
            )
            self.assertEqual(
                client.post(
                    '/accounts/user/delete', json=payload, headers={'Origin': mod.ORIGIN, 'X-KChat-Admin-Request': '1'}
                ).status_code,
                200,
            )


if __name__ == '__main__':
    unittest.main()
