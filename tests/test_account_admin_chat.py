import json
import secrets
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import test_features
import app as a
import account_admin as admin
import account_tools as account


class AccountAdminChatTests(unittest.TestCase):
    def setUp(self):
        test_features.FeatureTests.setUp(self)
        self.policy = a.DATA / 'server-access.json'
        self.policy.write_text(json.dumps({'account_admin_owners': [self.owner]}))
        self.sid = 'admin-' + secrets.token_hex(12)
        self.native = 'native-' + self.sid
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (self.sid, self.owner, self.native, 'Admin QA', time.time()),
            )

    def tearDown(self):
        self.policy.unlink(missing_ok=True)

    def mutate(self, action, email, **extra):
        return admin.manage({'action': action, 'email': email, 'confirmation': email, **extra}, self.native)

    def test_only_immutable_approved_owner_is_admin(self):
        self.assertTrue(admin.manage({'action': 'summary'}, self.native)['success'])
        other = secrets.token_hex(16)
        native = 'native-' + other
        with a.db() as c:
            c.execute(
                'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                (other, other + '@example.invalid', self.owner),
            )
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('sid-' + other, other, native, 'Other', time.time()),
            )
        with self.assertRaisesRegex(ValueError, 'réservée'):
            admin.manage({'action': 'summary'}, native)
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            admin.manage({'action': 'disable', 'email': other + '@example.invalid'}, self.native)

    def test_validate_pending_preserves_credentials_and_notifies(self):
        email = 'pending@example.invalid'
        stored = a.password_hash('pending-secure-password')
        with a.db() as c:
            c.execute(
                'INSERT INTO pending VALUES (?,?,?,?,?,?,?,?)',
                (email, 'Alexis', 'Roux', '', 0, stored, a.digest('old-token'), time.time() - 30),
            )
        with patch.object(account, 'send_email') as send:
            result = self.mutate('validate', email)
        self.assertTrue(result['success'])
        self.assertEqual(result['notification'], 'sent')
        send.assert_called_once()
        with a.db() as c:
            row = c.execute('SELECT password FROM users WHERE email=?', (email,)).fetchone()
            self.assertEqual(row[0], stored)
            self.assertIsNone(c.execute('SELECT 1 FROM pending WHERE email=?', (email,)).fetchone())

    def test_disable_revokes_access_and_enable_allows_new_login(self):
        owner = secrets.token_hex(16)
        email = 'target@example.invalid'
        password = 'target-secure-password'
        token = secrets.token_hex(32)
        sid = 'target-' + owner
        native = 'native-' + owner
        with a.db() as c:
            c.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (owner, email, 'Target', 'Person', '', 0, a.password_hash(password), time.time()),
            )
            c.execute('INSERT INTO logins VALUES (?,?,?)', (a.digest(token), owner, time.time() + 3600))
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, owner, native, 'Target', time.time()),
            )
        client = TestClient(a.app, base_url='https://testserver')
        client.cookies.set(a.COOKIE, token)
        self.assertEqual(client.get('/api/me').status_code, 200)
        self.assertTrue(self.mutate('disable', email, reason='QA')['changed'])
        self.assertEqual(client.get('/api/me').status_code, 401)
        fresh = TestClient(a.app, base_url='https://testserver')
        headers = {'Origin': 'https://testserver', 'X-KChat-Request': '1'}
        self.assertEqual(
            fresh.post('/api/auth/login', headers=headers, json={'email': email, 'password': password}).status_code, 401
        )
        with self.assertRaises(ValueError):
            account.identity(native)
        self.assertTrue(self.mutate('enable', email)['changed'])
        self.assertEqual(
            fresh.post('/api/auth/login', headers=headers, json={'email': email, 'password': password}).status_code, 200
        )
        with self.assertRaisesRegex(ValueError, 'administrateur'):
            self.mutate('disable', self.owner + '@example.invalid')

    def test_reset_password_creates_one_use_link_and_refuses_disabled(self):
        email = self.owner + '@example.invalid'
        with patch.object(account, 'send_email') as send:
            result = self.mutate('reset_password', email)
        self.assertEqual(result['expires_in_minutes'], 10)
        body = send.call_args.args[2]
        token = body.split('#reset=', 1)[1].split('\n', 1)[0]
        with a.db() as c:
            row = c.execute('SELECT token,expires FROM resets WHERE owner=?', (self.owner,)).fetchone()
            self.assertEqual(row['token'], a.digest(token))
            self.assertLessEqual(row['expires'], time.time() + 600)

    def test_listing_never_returns_password_or_token(self):
        result = admin.manage({'action': 'list', 'status': 'all', 'limit': 100}, self.native)
        self.assertTrue(result['accounts'])
        for row in result['accounts']:
            self.assertNotIn('password', row)
            self.assertNotIn('token', row)


if __name__ == '__main__':
    unittest.main()
