import hashlib, secrets, time, unittest, json
from pathlib import Path
import httpx
from unittest.mock import patch
import test_features as fixtures
import app, account_tools as account
from common import atomic
import cleanup as cleanup_module


class AccountGuardTests(unittest.TestCase):
    def setUp(self):
        fixtures.FeatureTests.setUp(self)
        account.init()
        self.sid = secrets.token_hex(16)
        self.native = 'guard-' + self.sid
        self.fid = secrets.token_hex(24)
        with account.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (self.sid, self.owner, self.native, 'QA', time.time()),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (self.sid, 'user', 'Send this PDF to my WhatsApp.', '[]', time.time()),
            )
            db.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (self.fid, self.owner, 'test.pdf', 'application/pdf', 8, time.time()),
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS regression_delivery_guards(owner TEXT PRIMARY KEY,state TEXT,phone TEXT,file TEXT,caption TEXT)"
            )
            db.execute(
                'INSERT INTO regression_delivery_guards VALUES (?,?,?,?,?)',
                (self.owner, 'disabled', self.phone, self.fid, 'Expected caption'),
            )
        (account.DATA / 'files' / self.fid).write_bytes(b'%PDF-QA')
        self.args = {
            'channel': 'whatsapp',
            'file': self.fid,
            'file_type': 'pdf',
            'text': 'Expected caption',
            'request_id': 'guard-request-1',
        }

    def test_disabled_guard_blocks_before_any_real_transport(self):
        with patch.object(account, 'send_whatsapp') as send:
            with self.assertRaises(ValueError):
                account.send_to_me(self.args, self.native)
            send.assert_not_called()

    def test_one_armed_send_is_idempotent_but_a_different_key_is_blocked(self):
        with account.db() as db:
            db.execute("UPDATE regression_delivery_guards SET state='armed' WHERE owner=?", (self.owner,))
        with patch.object(account, 'send_whatsapp') as send:
            self.assertTrue(account.send_to_me(self.args, self.native)['success'])
            self.assertTrue(account.send_to_me(self.args, self.native)['success'])
            with self.assertRaises(ValueError):
                account.send_to_me({**self.args, 'request_id': 'guard-request-2'}, self.native)
            send.assert_called_once()

    def test_different_file_or_recipient_cannot_escape_the_test_scope(self):
        with account.db() as db:
            db.execute("UPDATE regression_delivery_guards SET state='armed' WHERE owner=?", (self.owner,))
        with patch.object(account, 'send_whatsapp') as send:
            with self.assertRaises(ValueError):
                account.send({**self.args, 'recipient': '+12025550143'}, self.native)
            with self.assertRaises(ValueError):
                account.send_to_me({**self.args, 'text': 'Unexpected caption'}, self.native)
            send.assert_not_called()

    def test_cleanup_uses_an_internal_request_without_the_qa_login_cookie(self):
        email = 'kchat-regression-' + self.owner + '@example.invalid'
        with account.db() as db:
            db.execute('UPDATE users SET email=? WHERE id=?', (email, self.owner))
        state = Path(app.DATA) / 'regression'
        root = state / 'runs/qa'
        root.mkdir(parents=True)
        atomic(
            root / 'report.json',
            {'qa_owner': self.owner, 'session': self.sid, 'version': 'test', 'run_id': 'qa', 'status': 'FAIL'},
        )
        (Path(app.DATA) / 'admin-bridge.key').write_text('fake-test-key')
        cfg = {
            'operator_owner': 'operator',
            'state': state,
            'data': Path(app.DATA),
            'origin': 'https://testserver',
            'base_url': 'https://testserver',
        }
        response = httpx.Response(200, request=httpx.Request('POST', 'https://testserver/internal/test'), json={})
        with (
            patch('runner.runtime', return_value=(app, None)),
            patch.object(httpx.Client, 'post', return_value=response),
            patch.object(httpx, 'post', return_value=response) as administrative,
        ):
            result = cleanup_module.cleanup(cfg, root)
        self.assertTrue(result['cleanup_complete'])
        administrative.assert_called_once()
        self.assertNotIn('Cookie', administrative.call_args.kwargs['headers'])
        self.assertNotIn('cookies', administrative.call_args.kwargs)


if __name__ == '__main__':
    unittest.main()
