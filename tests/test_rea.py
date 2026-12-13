import asyncio
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import rea_mode


class ModeTests(unittest.TestCase):
    def test_explicit_keyword_boundaries(self):
        for text in ('REA analyse ce fichier', '/rea comprends la fonction', 'Utilise Rea pour ce programme'):
            self.assertTrue(rea_mode.enabled(text))
        for text in ('crée une application', 'réalise un jeu', 'readme', 'AndreA', 'Je crée du Rust'):
            self.assertFalse(rea_mode.enabled(text))


class AccountTests(unittest.TestCase):
    def setUp(self):
        import test_app

        self.fixture = test_app.SecurityTests('test_activation_once_and_login')
        self.fixture.setUp()
        self.owner = self.fixture.activate()
        self.a = test_app.a
        with self.a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('rea-' + self.owner, self.owner, 'native-' + self.owner, 'REA', 0),
            )
        self.native = 'native-' + self.owner

    def tearDown(self):
        self.fixture.tearDown()

    def upload(self, name, data):
        return self.fixture.c.post('/api/files', params={'name': name}, content=data, headers=self.fixture.h)

    def test_binary_upload_and_prompt_do_not_decode_or_execute(self):
        data = b'\x7fELF' + b'\x00\xff' * 100
        response = self.upload('sample.elf', data)
        self.assertEqual(response.status_code, 200, response.text)
        f = response.json()
        self.assertEqual(f['mime'], rea_mode.BINARY_MIME)
        self.assertFalse((self.a.DATA / 'files' / (f['id'] + '.txt')).exists())
        text, files = asyncio.run(
            self.a.input_content(self.a.Chat(text='REA analyse', files=[f['id']]), {'id': self.owner})
        )
        self.assertIn(f['id'], text)
        self.assertIn('pas été exécuté', text)
        self.assertEqual(len(files), 1)

    def test_extensionless_binary_and_text_regression(self):
        self.assertEqual(self.upload('program', b'\x7fELF' + b'\x00' * 20).status_code, 200)
        self.assertEqual(self.upload('unknown', b'not a binary').status_code, 415)
        r = self.upload('source.rs', b'fn main(){}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.a.DATA / 'files' / (r.json()['id'] + '.txt')).read_text(), 'fn main(){}')

    def test_foreign_target_is_rejected_before_import(self):
        import sandbox_service as service
        from fastapi.testclient import TestClient

        own = self.upload('sample.elf', b'\x7fELF' + b'\x00' * 20).json()['id']
        with self.a.db() as db:
            other = 'other-' + self.owner
            db.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (other, other + '@example.invalid', 'Other', 'Account', '', 0, self.a.DUMMY, 0),
            )
            db.execute('UPDATE files SET owner=? WHERE id=?', (other, own))
        client = TestClient(service.app)
        with (
            patch.object(service, 'authorize'),
            patch.object(service, 'run_command') as imported,
            patch.object(service, 'run_native') as native,
        ):
            result = client.post(
                '/rea/call',
                json={'native': self.native, 'args': {'action': 'call', 'file': own, 'tool': 'binary_overview'}},
            ).json()
            self.assertFalse(result['success'])
            imported.assert_not_called()
            native.assert_not_called()

    def test_owned_target_imports_into_private_workspace(self):
        import sandbox_service as service
        from fastapi.testclient import TestClient

        own = self.upload('sample.elf', b'\x7fELF' + b'\x00' * 20).json()['id']
        client = TestClient(service.app)
        with (
            patch.object(service, 'authorize'),
            patch.object(service, 'run_command', return_value={'saved': 'ok'}) as imported,
            patch.object(service, 'run_native', return_value={'success': True}) as native,
        ):
            result = client.post(
                '/rea/call',
                json={
                    'native': self.native,
                    'args': {'action': 'call', 'file': own, 'tool': 'binary_overview', 'owner': 'other'},
                },
            ).json()
            self.assertTrue(result['success'])
            self.assertEqual(imported.call_args.args[0]['id'], self.owner)
            self.assertEqual(native.call_args.args[-1]['target'], '/workspace/rea-inputs/' + own + '/sample.elf')
            self.assertNotIn('owner', native.call_args.args[-1])

    def test_rea_turn_reaches_agent_before_windows_builder(self):
        a = self.a

        async def stream(client, upstream, native, headers, body):
            self.assertIn('MODE REA DEMANDÉ', body['system_message'])
            self.assertIn('kchat_rea', body['system_message'])
            yield 'assistant.completed', {'content': 'REA prêt.'}
            yield 'run.completed', {'usage': {}}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'headers', return_value={}),
            patch.object(a, 'model_config', return_value={}),
            patch.object(a.application_agent, 'windows_intent', return_value=True) as windows,
        ):
            response = self.fixture.post(
                '/api/sessions/rea-' + self.owner + '/chat',
                {'text': 'REA crée une application Windows Rust similaire.'},
            )
            self.assertIn('"type": "complete"', response.text, response.text)
            windows.assert_not_called()

    def test_existing_hermes_bridge_calls_rea(self):
        import sandbox_service as service
        from fastapi.testclient import TestClient

        with (
            patch.object(service, 'authorize'),
            patch.object(service, 'run_rea', return_value={'success': True}) as run,
        ):
            response = TestClient(service.app).post(
                '/hermes/call',
                json={'native': self.native, 'action': 'call', 'name': 'kchat_rea', 'args': {'action': 'catalog'}},
            )
            self.assertTrue(response.json()['success'])
            self.assertEqual(run.call_args.args[0]['id'], self.owner)
            self.assertEqual(run.call_args.args[2], {'action': 'catalog'})

    def test_implicit_target_is_only_latest_owned_binary(self):
        import sandbox_service as service

        own = self.upload('sample.elf', b'\x7fELF' + b'\x00' * 20).json()
        self.a.save_message('rea-' + self.owner, 'user', 'REA analyse', [own])
        u = {'id': self.owner, 'session': 'rea-' + self.owner}
        with (
            patch.object(service, 'run_command', return_value={'saved': 'ok'}) as imported,
            patch.object(service, 'run_native', return_value={'success': True}) as native,
        ):
            result = service.run_rea(u, self.native, {'action': 'call', 'name': 'binary_overview'})
            self.assertTrue(result['success'])
            self.assertEqual(imported.call_args.args[1]['file'], own['id'])
            self.assertEqual(native.call_args.args[-1]['tool'], 'binary_overview')

    def test_flat_static_fields_are_normalized_without_identity_fields(self):
        import sandbox_service as service

        u = {'id': self.owner, 'session': 'rea-' + self.owner}
        with patch.object(service, 'run_native', return_value={'success': True}) as native:
            service.run_rea(
                u,
                self.native,
                {
                    'action': 'call',
                    'tool': 'find_xrefs_to_name',
                    'name': 'score',
                    'target': '/workspace/test.elf',
                    'owner': 'foreign',
                    'parameters': {},
                },
            )
            self.assertEqual(native.call_args.args[-1]['parameters'], {'name': 'score'})
            self.assertNotIn('owner', native.call_args.args[-1])


if __name__ == '__main__':
    unittest.main()
