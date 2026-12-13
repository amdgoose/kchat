"""Queue, account isolation, fencing, archive proof and real Lua event tests.

No test here claims a real Rust compilation or a remote SSH connection.
Run: python -m unittest test_native_windows -v
Optional HTTP/Lua tests need fastapi/httpx and lupa respectively.
"""

import ast
import asyncio
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import logging
from pathlib import Path
import struct
import sqlite3
import sys
import tempfile
import types
import time
import unittest
from unittest.mock import patch
import zipfile

import native_windows as native
import native_windows_chat as chat
import native_delivery
from windows_worker import worker


def pe_fixture(gui=False):
    """Deliberately synthetic PE headers: validate the delivery gate, not execution."""
    value = bytearray(256)
    value[:2] = b'MZ'
    struct.pack_into('<I', value, 60, 128)
    value[128:132] = b'PE\0\0'
    struct.pack_into('<H', value, 132, 0x8664)
    struct.pack_into('<H', value, 220, 2 if gui else 3)
    return bytes(value)


def archive_fixture(job, bad_gui=False, alter_source=False):
    result = io.BytesIO()
    with zipfile.ZipFile(result, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in job['files'].items():
            archive.writestr(name, content + ('-- changed' if alter_source and name == 'kchat.lua' else ''))
        archive.writestr('wezterm.exe', pe_fixture())
        archive.writestr('wezterm-gui.exe', pe_fixture(gui=not bad_gui))
        archive.writestr('Start-KChat-SSH.vbs', 'fixture')
        archive.writestr('LICENSE-WezTerm.md', 'fixture')
        archive.writestr(
            'project.json',
            json.dumps(
                {'revision': job['revision'], 'upstream': native.UPSTREAM, 'source_sha256': job['source_sha256']}
            ),
        )
        archive.writestr('build-report.json', '{}')
    return result.getvalue()


def report_fixture(job):
    return {
        'upstream_commit': native.UPSTREAM['commit'],
        'revision': job['revision'],
        'source_sha256': job['source_sha256'],
        'native_pe_verified': True,
    }


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='kchat-native-')
        self.addCleanup(self.temp.cleanup)
        self.store = native.Store(self.temp.name)
        self.token = 'worker-secret-' + 'a' * 48
        self.store.provision('windows-a', ['alice'], self.token)
        self.worker = self.store.authenticate(self.token)

    def create(self, key='first'):
        return self.store.create('alice', 'conversation', 'Client SSH Windows + preuves REA', key)

    def claim(self):
        return self.store.claim(self.worker, {'platform': 'windows', 'profiles': [native.PROFILE]})

    def upload(self, job, data=None):
        data = data if data is not None else archive_fixture(job)
        self.store.upload(self.worker, job['id'], job['lease'], [data], hashlib.sha256(data).hexdigest())

    def expire(self, job):
        with self.store.db() as db:
            db.execute('UPDATE builds SET expires=0 WHERE id=?', (job['id'],))

    def test_restart_idempotency_and_private_requirements(self):
        first = self.create()
        restarted = native.Store(self.temp.name)
        second = restarted.create('alice', 'conversation', 'different retry', 'first')
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(second['request'], 'Client SSH Windows + preuves REA')
        self.assertEqual(len(restarted.list('alice')), 1)
        self.assertEqual(restarted.files('alice', first['id']), native.initial_files())

    def test_cross_account_read_write_cancel_download_and_worker_claim_denied(self):
        p = self.create()
        self.store.create('bob', 'other', 'private', 'b')
        for method, args in [
            (self.store.status, (p['id'],)),
            (self.store.files, (p['id'],)),
            (self.store.cancel, (p['id'],)),
            (self.store.build, (p['id'],)),
            (self.store.update, (p['id'], 1, {'sessions.json': '[]'})),
            (self.store.download, (p['id'], '0' * 32)),
        ]:
            with self.assertRaises(LookupError):
                method('bob', *args)
        job = self.claim()
        self.assertEqual(job['project'], p['id'])
        self.assertIsNone(self.claim())
        self.store.cancel('alice', p['id'])
        self.assertIsNone(self.claim())  # Bob's pending job cannot run on Alice's worker.

    def test_tokens_are_hashed_and_rotatable(self):
        with self.store.db() as db:
            stored = db.execute('SELECT token_hash FROM workers').fetchone()[0]
        self.assertNotEqual(stored, self.token)
        self.store.provision('windows-a', ['alice'], 'z' * 48)
        with self.assertRaises(PermissionError):
            self.store.authenticate(self.token)

    def test_atomic_claim_cannot_execute_a_job_twice(self):
        self.create()
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = list(pool.map(lambda _: self.claim(), range(4)))
        self.assertEqual(sum(job is not None for job in jobs), 1)

    def test_expired_lease_is_reissued_and_old_worker_result_is_fenced(self):
        self.create()
        first = self.claim()
        self.expire(first)
        second = self.claim()
        self.assertEqual(first['id'], second['id'])
        self.assertNotEqual(first['lease'], second['lease'])
        with self.assertRaises(PermissionError):
            self.store.heartbeat(self.worker, first['id'], first['lease'])
        with self.assertRaises(PermissionError):
            self.store.finish(self.worker, first['id'], first['lease'], False, {}, 'stale')
        self.store.heartbeat(self.worker, second['id'], second['lease'], 'Cargo', 'useful compiler error')
        self.assertEqual(self.store.status('alice', first['project'])['build']['diagnostic'], 'useful compiler error')

    def test_expiry_has_bounded_automatic_retries_then_explicit_resume(self):
        p = self.create()
        for _ in range(3):
            job = self.claim()
            self.assertIsNotNone(job)
            self.expire(job)
        self.assertIsNone(self.claim())
        self.assertEqual(self.store.status('alice', p['id'])['build']['state'], 'failed')
        self.store.build('alice', p['id'])
        self.assertEqual(self.claim()['revision'], 1)

    def test_cancel_during_upload_prevents_publication(self):
        p = self.create()
        job = self.claim()
        data = archive_fixture(job)

        def interrupted_stream():
            yield data[:100]
            self.store.cancel('alice', p['id'])
            yield data[100:]

        with self.assertRaises(PermissionError):
            self.store.upload(
                self.worker, job['id'], job['lease'], interrupted_stream(), hashlib.sha256(data).hexdigest()
            )
        self.assertFalse(self.store.artifact_path(job['id']).exists())

    def test_revisions_survive_failure_and_reject_stale_or_active_edits(self):
        p = self.create()
        with self.assertRaises(ValueError):
            self.store.update('alice', p['id'], 1, {'sessions.json': '[]'})
        job = self.claim()
        self.store.finish(self.worker, job['id'], job['lease'], False, {}, 'error E123')
        updated = self.store.update(
            'alice', p['id'], 1, {'sessions.json': '[{"name":"dev","host":"dev.example","port":2222}]'}
        )
        self.assertEqual(updated['revision'], 2)
        self.assertNotIn('Télécharger', chat.render(updated))
        with self.assertRaises(ValueError):
            self.store.update('alice', p['id'], 1, {'sessions.json': '[]'})
        self.store.build('alice', p['id'])
        retry = self.claim()
        self.assertEqual(retry['revision'], 2)
        self.assertIn('2222', retry['files']['sessions.json'])
        with self.store.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM revisions').fetchone()[0], 2)
            self.assertEqual(
                db.execute('SELECT diagnostic FROM builds WHERE id=?', (job['id'],)).fetchone()[0], 'error E123'
            )

    def test_no_password_or_command_in_sessions_and_no_path_injection(self):
        for payload in [
            '[{"name":"a","host":"example","password":"secret"}]',
            '[{"name":"a","host":"example & calc"}]',
            '[{"name":"a","host":"example","port":true}]',
            '[{"name":"a","host":"example","port":70000}]',
        ]:
            files = native.initial_files()
            files['sessions.json'] = payload
            with self.assertRaises(ValueError):
                native.validate_files(files)
        with self.assertRaises(ValueError):
            self.store.artifact_path('../outside')

    def test_zip_integrity_and_real_pe_gate_before_download(self):
        p = self.create()
        job = self.claim()
        with self.assertRaises(ValueError):
            self.store.finish(self.worker, job['id'], job['lease'], True, report_fixture(job))
        with self.assertRaises(ValueError):
            self.store.upload(self.worker, job['id'], job['lease'], [b'wrong'], '0' * 64)
        for data in (archive_fixture(job, bad_gui=True), archive_fixture(job, alter_source=True), b'not a zip'):
            self.upload(job, data)
            with self.assertRaises(ValueError):
                self.store.finish(self.worker, job['id'], job['lease'], True, report_fixture(job))
        self.upload(job)
        self.store.finish(self.worker, job['id'], job['lease'], True, report_fixture(job))
        self.assertTrue(self.store.download('alice', p['id'], job['id']).exists())
        self.assertIn('/download', chat.render(self.store.status('alice', p['id'])))

    def test_owner_quota_and_account_deletion(self):
        p = self.create()
        job = self.claim()
        with patch.object(native, 'OWNER_ARTIFACT_QUOTA', 10):
            with self.assertRaises(ValueError):
                self.upload(job)
        self.upload(job)
        self.store.delete_owner('alice')
        self.assertFalse(self.store.artifact_path(job['id']).exists())
        self.assertEqual(self.store.list('alice'), [])
        with self.assertRaises(PermissionError):
            self.store.heartbeat(self.worker, job['id'], job['lease'])

    def test_source_quota_preserves_existing_revision(self):
        p = self.create()
        self.store.cancel('alice', p['id'])
        with patch.object(native, 'OWNER_SOURCE_QUOTA', 10):
            with self.assertRaises(ValueError):
                self.store.update('alice', p['id'], 1, {'sessions.json': '[]'})
        self.assertEqual(self.store.status('alice', p['id'])['revision'], 1)


class WorkerTests(unittest.TestCase):
    def test_worker_package_preserves_revision_bytes_on_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            files = native.initial_files()
            job = {
                'id': 'a' * 32,
                'project': 'b' * 32,
                'profile': native.PROFILE,
                'files': files,
                'source_sha256': native.fingerprint(files),
                'upstream': native.UPSTREAM,
                'budget_seconds': 5400,
                'revision': 1,
            }
            builder = worker.Builder(directory, job, None)
            builder.source.mkdir()
            (builder.source / 'LICENSE.md').write_text('Synthetic test license')
            overlay = builder.run_dir / 'profile'
            worker.write_profile(overlay, files)
            release = builder.source / 'target' / 'release'
            release.mkdir(parents=True)
            for name in ('wezterm.exe', 'wezterm-gui.exe', 'wezterm-mux-server.exe'):
                (release / name).write_bytes(pe_fixture(gui=name == 'wezterm-gui.exe'))
            archive = builder.package(release, overlay, report_fixture(job))
            native.Store.verify_archive(archive, job, job['source_sha256'])
            with zipfile.ZipFile(archive) as zipped:
                self.assertEqual(zipped.read('kchat.lua'), files['kchat.lua'].encode('utf-8'))

    def test_command_timeout_kills_process_and_keeps_compiler_output(self):
        with tempfile.TemporaryDirectory() as directory:
            files = native.initial_files()
            job = {
                'id': 'a' * 32,
                'project': 'b' * 32,
                'profile': native.PROFILE,
                'files': files,
                'source_sha256': native.fingerprint(files),
                'upstream': native.UPSTREAM,
                'budget_seconds': 5400,
            }
            builder = worker.Builder(directory, job, None)
            with self.assertRaises(TimeoutError):
                builder.run(
                    [sys.executable, '-c', 'import time; print("diagnostic", flush=True); time.sleep(10)'], timeout=0.6
                )
            self.assertIn('diagnostic', builder.tail())
            self.assertEqual(builder.run([sys.executable, '-c', 'print("healthy")'], capture=True), 'healthy')
            builder.lost.set()
            with self.assertRaises(worker.LeaseLost):
                builder.run([sys.executable, '-c', 'print("must not run")'])

    def test_worker_refuses_recipe_substitution_and_forged_source(self):
        files = native.initial_files()
        job = {
            'id': 'a' * 32,
            'project': 'b' * 32,
            'profile': native.PROFILE,
            'files': files,
            'source_sha256': native.fingerprint(files),
            'upstream': dict(native.UPSTREAM),
            'budget_seconds': 5400,
        }
        job['upstream']['repository'] = 'https://untrusted.invalid/repo'
        with self.assertRaises(ValueError):
            worker.Builder('.', job, None)
        job['upstream'] = native.UPSTREAM
        job['source_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            worker.Builder('.', job, None)

    def test_worker_requires_https_and_does_not_read_token_for_insecure_url(self):
        with self.assertRaises(ValueError):
            worker.Client({'server': 'http://example.com', 'token_file': 'does-not-exist'})
        with self.assertRaises(ValueError):
            worker.Client({'server': 'https://user:secret@example.com', 'token_file': 'does-not-exist'})

    def test_outbox_retries_delivery_without_rebuilding_and_preserves_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            pending = Path(directory) / 'pending.json'
            pending.write_text(
                json.dumps(
                    {
                        'job': {'id': 'a' * 32, 'lease': 'lease'},
                        'success': False,
                        'report': {},
                        'diagnostic': 'E compiler',
                    }
                )
            )
            client = types.SimpleNamespace(post=lambda *args: (_ for _ in ()).throw(OSError('offline')))
            with self.assertRaises(OSError):
                worker.deliver(client, pending)
            self.assertTrue(pending.exists())
            calls = []
            client.post = lambda *args: calls.append(args)
            worker.deliver(client, pending)
            self.assertFalse(pending.exists())
            self.assertEqual(calls[-1][0], 'finish')
            self.assertEqual(calls[-1][1]['diagnostic'], 'E compiler')

    def test_slash_commands_and_creation_intent(self):
        self.assertEqual(chat.parse('/native status ' + 'a' * 32)['action'], 'status')
        self.assertIsNone(chat.parse('explique /native ssh'))
        self.assertTrue(chat.ssh_intent('Crée une application Windows cliente SSH multi-onglets'))
        self.assertTrue(chat.ssh_intent('Crée un client SSH Windows sans web'))
        self.assertFalse(chat.ssh_intent('Pourquoi le client SSH Windows échoue ?'))


try:
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    import native_windows_api
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, 'Installer fastapi et httpx pour les tests HTTP.')
class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        host = types.SimpleNamespace(app=FastAPI(), DATA=Path(self.temp.name))

        def user(request):
            owner = request.headers.get('x-test-owner')
            if not owner:
                raise HTTPException(401)
            return {'id': owner}

        host.user = user
        host.owned_session = lambda sid, owner: {'id': sid, 'owner': owner}
        native_windows_api.register(host)
        # Execute the actual existing middleware in isolation: the staging copy
        # lacks unrelated Hermes modules needed to import all of app.py.
        tree = ast.parse((Path(__file__).resolve().parent.parent / 'app.py').read_text(encoding='utf-8'))
        security = next(
            node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'security'
        )
        scope = {
            'app': host.app,
            'ORIGIN': 'https://testserver',
            'MAX_FILE': 20 * 1024 * 1024,
            'features': types.SimpleNamespace(LIBRARY_FILE_LIMIT=30 * 1024 * 1024),
            'JSONResponse': JSONResponse,
        }
        exec(compile(ast.Module(body=[security], type_ignores=[]), 'app.py', 'exec'), scope)
        self.client = TestClient(host.app)
        self.store = native.Store(self.temp.name)
        self.token = 't' * 48
        self.store.provision('windows', ['alice'], self.token)
        self.worker_headers = {'Authorization': 'Bearer ' + self.token}
        self.headers = {'x-test-owner': 'alice', 'Origin': 'https://testserver', 'X-KChat-Request': '1'}

    def create(self):
        response = self.client.post(
            '/api/sessions/s/native-projects', headers=self.headers, json={'request_id': 'one', 'request': 'SSH'}
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_csrf_stays_required_for_browser_mutations_worker_uses_bearer(self):
        self.assertEqual(self.client.post('/api/sessions/s/native-projects', json={}).status_code, 403)
        self.assertEqual(self.client.post('/api/native-worker/claim', json={}).status_code, 401)
        self.create()
        response = self.client.post(
            '/api/native-worker/claim',
            headers=self.worker_headers,
            json={'platform': 'windows', 'profiles': [native.PROFILE]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNotNone(response.json()['job'])

    def test_foreign_account_and_bad_token_cannot_read_project(self):
        p = self.create()
        self.assertEqual(
            self.client.get('/api/native-projects/' + p['id'], headers={'x-test-owner': 'bob'}).status_code, 404
        )
        self.assertEqual(
            self.client.post(
                '/api/native-worker/claim', headers={'Authorization': 'Bearer ' + 'x' * 48}, json={}
            ).status_code,
            403,
        )

    def test_complete_worker_protocol_download_and_stale_completion(self):
        p = self.create()
        job = self.client.post(
            '/api/native-worker/claim',
            headers=self.worker_headers,
            json={'platform': 'windows', 'profiles': [native.PROFILE]},
        ).json()['job']
        data = archive_fixture(job)
        headers = dict(
            self.worker_headers, **{'X-KChat-Lease': job['lease'], 'X-Content-SHA256': hashlib.sha256(data).hexdigest()}
        )
        upload = self.client.put('/api/native-worker/artifacts/' + job['id'], headers=headers, content=data)
        self.assertEqual(upload.status_code, 200, upload.text)
        with patch.object(native_delivery, 'finished') as deliver:
            result = self.client.post(
                '/api/native-worker/finish',
                headers=self.worker_headers,
                json={'build': job['id'], 'lease': job['lease'], 'success': True, 'report': report_fixture(job)},
            )
        deliver.assert_called_once_with(self.store.root.parent, job['id'])
        self.assertEqual(result.status_code, 200, result.text)
        url = '/api/native-projects/' + p['id'] + '/builds/' + job['id'] + '/download'
        self.assertEqual(self.client.get(url, headers=self.headers).content, data)
        self.assertEqual(self.client.get(url, headers={'x-test-owner': 'bob'}).status_code, 404)
        self.assertEqual(
            self.client.post(
                '/api/native-worker/heartbeat',
                headers=self.worker_headers,
                json={'build': job['id'], 'lease': job['lease']},
            ).status_code,
            409,
        )

    def test_actual_chat_command_queues_without_llm_and_persists_messages(self):
        from fastapi import Request
        from fastapi.responses import StreamingResponse
        from pydantic import BaseModel, Field

        account_db = Path(self.temp.name) / 'chat-fixture.sqlite3'

        @contextmanager
        def db():
            connection = sqlite3.connect(account_db)
            try:
                yield connection
                connection.commit()
            finally:
                connection.close()

        with db() as connection:
            connection.executescript(
                "CREATE TABLE sessions(id TEXT,title TEXT,updated REAL,stats TEXT);"
                "INSERT INTO sessions VALUES ('s','Nouvelle conversation',0,'{}');"
                'CREATE TABLE messages(id INTEGER PRIMARY KEY,session TEXT,role TEXT,content TEXT,files TEXT,created REAL);'
            )

        async def input_content(payload, user):
            return payload.text, []

        app = self.client.app
        scope = {
            'app': app,
            'Request': Request,
            'StreamingResponse': StreamingResponse,
            'Strict': BaseModel,
            'Field': Field,
            'HTTPException': HTTPException,
            'db': db,
            'DATA': Path(self.temp.name),
            'json': json,
            'time': time,
            'asyncio': asyncio,
            'running': {},
            'deleting': set(),
            'user': lambda request: {'id': 'alice'},
            'owned_session': lambda *args: {'native': 'fixture-native'},
            'rea_update_client': types.SimpleNamespace(parse=lambda text: None),
            'native_windows_chat': chat,
            'rea_mode': types.SimpleNamespace(enabled=lambda text: False),
            'native_delivery': native_delivery,
            'features': types.SimpleNamespace(retrieve=lambda *args: ('', [])),
            'current_time': types.SimpleNamespace(context=lambda: ''),
            'background_busy': lambda sid: False,
            'rate': lambda *args: None,
            'PublicTextStream': object,
            'input_content': input_content,
            'bind_image_reference': lambda *args: False,
            'cancel_children': lambda sid: self.fail('Persistent work must not be cancelled at end of chat'),
            'model_config': lambda: self.fail('Native slash commands must bypass the LLM'),
            'log': logging.getLogger('native-tests'),
        }
        tree = ast.parse((Path(__file__).resolve().parent.parent / 'app.py').read_text(encoding='utf-8'))
        selected = [
            node
            for node in tree.body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in ('Chat', 'save_message', 'chat')
        ]
        exec(compile(ast.Module(body=selected, type_ignores=[]), 'app.py', 'exec'), scope)
        response = self.client.post('/api/sessions/s/chat', headers=self.headers, json={'text': '/native ssh'})
        self.assertEqual(response.status_code, 200, response.text)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        final = next(event for event in events if event['type'] == 'complete')
        self.assertEqual(final['stats']['workflow'], 'persistent_native_windows')
        self.assertEqual(final['stats']['total_tokens'], 0)
        self.assertIn('/native status', final['text'])
        self.assertEqual(self.store.list('alice')[0]['build']['state'], 'queued')
        with db() as connection:
            self.assertEqual(
                connection.execute('SELECT role FROM messages ORDER BY id').fetchall(), [('user',), ('assistant',)]
            )


try:
    from lupa import LuaRuntime
except ImportError:
    LuaRuntime = None


@unittest.skipIf(LuaRuntime is None, 'Installer lupa pour exécuter les scénarios Lua.')
class LuaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        Path(self.temp.name, 'sessions.json').write_text('[]')
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.globals().profile_dir = Path(self.temp.name).as_posix()
        self.lua.execute('''
          callbacks = {}; actions = {}; reloads = 0
          local action = setmetatable({}, {__index=function(_, key)
            return function(value) return {op=key, value=value} end
          end})
          package.preload.wezterm = function() return {
            config_dir=profile_dir, action=action,
            config_builder=function() return {} end,
            default_ssh_domains=function() return {
              {name='SSH:imported',multiplexing='None'}, {name='SSHMUX:imported',multiplexing='WezTerm'}
            } end,
            on=function(name, callback) callbacks[name]=callback end,
            action_callback=function(callback) return callback end,
            add_to_config_reload_watch_list=function() end,
            reload_configuration=function() reloads=reloads+1 end,
          } end
          win={perform_action=function(_, action, _) table.insert(actions, action) end,
               toast_notification=function() end}
        ''')
        module = self.lua.eval("require 'wezterm'")[0]

        def to_lua(value):
            if isinstance(value, dict):
                return self.lua.table_from({k: to_lua(v) for k, v in value.items()})
            if isinstance(value, list):
                return self.lua.table_from([to_lua(v) for v in value])
            return value

        module['json_parse'] = lambda value: to_lua(json.loads(value))

        def encode(value):
            entries = []
            for i in range(1, len(value) + 1):
                entries.append(dict(value[i].items()))
            return json.dumps(entries)

        module['json_encode'] = encode
        self.config = self.lua.execute(native.initial_files()['kchat.lua'])

    def test_session_selector_opens_an_actual_named_ssh_tab(self):
        self.assertEqual(len(self.config['ssh_domains']), 1)
        self.lua.execute("callbacks['kchat-select-ssh'](win, {})")
        selector = self.lua.globals().actions[1]
        self.assertEqual(selector['op'], 'InputSelector')
        selector['value']['action'](self.lua.globals().win, self.lua.table(), 'SSH:imported')
        action = self.lua.globals().actions[2]
        self.assertEqual(action['op'], 'SpawnTab')
        self.assertEqual(action['value']['DomainName'], 'SSH:imported')

    def test_add_session_persists_fields_and_survives_reload(self):
        self.lua.execute("callbacks['kchat-add-ssh'](win, {})")
        for index, value in enumerate(('Dev', 'dev.example.com', 'arnaud', '2222'), 1):
            prompt = self.lua.globals().actions[index]
            self.assertEqual(prompt['op'], 'PromptInputLine')
            prompt['value']['action'](self.lua.globals().win, self.lua.table(), value)
        saved = json.loads(Path(self.temp.name, 'sessions.json').read_text())
        self.assertEqual(saved, [{'name': 'Dev', 'host': 'dev.example.com', 'username': 'arnaud', 'port': 2222}])
        self.assertEqual(self.lua.globals().reloads, 1)
        config = self.lua.execute(native.initial_files()['kchat.lua'])
        self.assertEqual(config['ssh_domains'][2]['remote_address'], 'dev.example.com:2222')
        self.assertEqual(config['ssh_domains'][2]['multiplexing'], 'None')


if __name__ == '__main__':
    unittest.main()
