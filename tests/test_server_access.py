import json
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_account_tools
import account_tools as account
import app as a
import server_access
import sandbox_tools
import sandbox_service as service


class ServerAccessTests(unittest.TestCase):
    setUp = test_account_tools.AccountToolTests.setUp
    session = test_account_tools.AccountToolTests.session

    def permit(self):
        (account.DATA / 'server-access.json').write_text(json.dumps({'diagnostic_owners': [self.owner]}))

    def tearDown(self):
        (account.DATA / 'server-access.json').unlink(missing_ok=True)

    def test_policy_is_default_deny_and_bound_to_id_not_email_or_name(self):
        _, native = self.session()
        with self.assertRaises(ValueError):
            server_access.authorize(native)
        self.permit()
        self.assertEqual(server_access.authorize(native)['id'], self.owner)
        other = a.secrets.token_hex(16)
        with account.db() as c:
            c.execute(
                'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                (other, other + '@example.invalid', self.owner),
            )
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('other-' + other, other, 'other-native-' + other, 'QA', time.time()),
            )
        with self.assertRaises(ValueError):
            server_access.authorize('other-native-' + other)
        self.assertIn('diagnostics autorisés', server_access.context(native))
        self.assertIn('non autorisé', server_access.context('other-native-' + other))
        self.assertFalse(server_access.allowed({'id': self.owner, '_agent_run': {'kind': 'delegate'}}))

    def test_broker_requires_session_even_with_bridge_key(self):
        _, native = self.session()
        self.permit()
        key = account.DATA / 'host-test.key'
        key.write_text('test-key')
        client = TestClient(service.app, client=('127.0.0.1', 1234))
        with (
            patch.object(service, 'KEY', key),
            patch.object(service, '_run_host_command', return_value={'ok': True, 'output': 'GPU'}) as run,
        ):
            for body in [{'command': 'rocm-smi'}, {'native': 'foreign', 'owner': self.owner, 'command': 'rocm-smi'}]:
                self.assertEqual(
                    client.post('/host', headers={'X-KChat-Tools': 'test-key'}, json=body).status_code, 403
                )
            run.assert_not_called()
            r = client.post(
                '/host', headers={'X-KChat-Tools': 'test-key'}, json={'native': native, 'command': 'rocm-smi'}
            )
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()['success'])
            run.assert_called_once()

    def test_adapter_preserves_native_identity_and_denies_before_network(self):
        _, native = self.session()
        with patch.object(sandbox_tools.httpx, 'post') as post:
            with self.assertRaises(ValueError):
                sandbox_tools.host({'command': 'rocm-smi'}, native)
            post.assert_not_called()
        self.permit()
        (account.DATA / 'tools-bridge.key').write_text('key')
        with patch.object(sandbox_tools.httpx, 'post') as post:
            post.return_value.json.return_value = {'success': True}
            sandbox_tools.host({'command': 'rocm-smi'}, native)
            self.assertEqual(post.call_args.kwargs['json']['native'], native)

    def test_gpu_flags_and_shell_injection_never_execute(self):
        with patch.object(service.subprocess, 'run') as run:
            for command, args in [
                ('rocm-smi', '--gpureset'),
                ('rocm-smi', '; touch /tmp/bad'),
                ('rocm-smi-detail', '--setperflevel high'),
                ('disk-info', '/etc'),
                ('pip-show', 'x;id'),
                ('pip-show', ''),
                ('shell', 'id'),
            ]:
                self.assertFalse(service._run_host_command(command, args)['ok'])
            run.assert_not_called()

    def test_gpu_uses_real_binary_and_disk_rows_parse(self):
        with patch.object(service.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'GPU', '')) as run:
            self.assertTrue(service._run_host_command('rocm-smi', '')['ok'])
            self.assertEqual(run.call_args.args[0], ['/opt/rocm/bin/rocm-smi'])
            self.assertFalse(run.call_args.kwargs.get('shell', False))
        disk = 'Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 100G 40G 60G 40% /home\n'
        with patch.object(service.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, disk, '')):
            self.assertEqual(service._run_host_command('disk-info', '')['disks'][0]['mount'], '/home')


if __name__ == '__main__':
    unittest.main()
