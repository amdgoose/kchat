from datetime import datetime, timedelta, timezone
import json
import socket
import time
import unittest
from unittest.mock import patch
import test_account_tools
import account_tools as account
import personal_tools as p
import public_proxy
import app as a


class PersonalTests(unittest.TestCase):
    setUp = test_account_tools.AccountToolTests.setUp
    session = test_account_tools.AccountToolTests.session

    def test_memory_isolated_and_persistent_between_conversations(self):
        _, native = self.session()
        p.memory({'action': 'save', 'name': 'sport', 'text': 'Je pratique le kayak.'}, native)
        _, second = self.session()
        self.assertIn('kayak', json.dumps(p.memory({'action': 'recall'}, second)))
        self.assertNotIn('kayak', p.context(self.other_account()))
        p.memory({'action': 'forget', 'name': 'sport'}, second)
        self.assertNotIn('kayak', p.context(self.owner))

    def other_account(self):
        owner = a.secrets.token_hex(16)
        with a.db() as c:
            c.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (owner, owner + '@example.invalid', 'Other', 'Person', '', False, 'unused', time.time()),
            )
        return owner

    def test_history_owner_filter(self):
        sid, native = self.session()
        other = self.other_account()
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                ('other-' + sid, other, 'other-native-' + sid, 'private', time.time()),
            )
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                ('other-' + sid, 'user', 'secret-marker', '[]', time.time()),
            )
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'own-marker', '[]', time.time()),
            )
        self.assertNotIn('secret-marker', json.dumps(p.history({}, native)))
        self.assertIn('own-marker', json.dumps(p.history({}, native)))
        with self.assertRaises(ValueError):
            p.history({'conversation': 'other-' + sid}, native)

    def reminder(self, native, **kw):
        args = {
            'action': 'create',
            'text': 'QA only',
            'when': (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
            'request_id': 'test-' + a.secrets.token_hex(8),
            'channel': 'email',
            **kw,
        }
        return p.reminders(args, native), args

    def test_reminder_owner_idempotence_and_missing_phone(self):
        _, native = self.session()
        r, args = self.reminder(native)
        self.assertEqual(p.reminders(args, native)['id'], r['id'])
        with self.assertRaises(ValueError):
            p.reminders({**args, 'text': 'changed'}, native)
        other = self.other_account()
        with patch.object(account, 'identity', return_value={'id': other}):
            self.assertEqual(p.reminders({'action': 'list'}, native)['reminders'], [])
            with self.assertRaises(ValueError):
                p.reminders({'action': 'cancel', 'id': r['id']}, native)
        with a.db() as c:
            c.execute("UPDATE users SET phone='' WHERE id=?", (self.owner,))
        self.assertTrue(self.reminder(native, channel='whatsapp')[0]['needs_profile'])

    def test_reminder_delivery_once_and_ambiguous_no_retry(self):
        _, native = self.session()
        r, _ = self.reminder(native)
        with a.db() as c:
            c.execute('UPDATE personal_reminders SET due=? WHERE id=?', (time.time() - 1, r['id']))
        with patch.object(account, 'send_email', side_effect=TimeoutError) as send:
            p.dispatch_once()
            p.dispatch_once()
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0]['id'], self.owner)
        self.assertEqual(p.reminders({'action': 'list'}, native)['reminders'][0]['state'], 'uncertain')

    def test_blocked_account_cannot_access_memory_or_send_reminders(self):
        _, native = self.session()
        r, _ = self.reminder(native)
        with a.db() as c:
            c.execute('UPDATE personal_reminders SET due=? WHERE id=?', (time.time() - 1, r['id']))
            c.execute('INSERT INTO admin_deletions VALUES (?,?)', (self.owner, '[]'))
        with self.assertRaises(ValueError):
            p.memory({'action': 'save', 'name': 'x', 'text': 'x'}, native)
        with patch.object(account, 'send_email') as send:
            p.dispatch_once()
            send.assert_not_called()

    def test_proxy_blocks_private_and_mixed_dns_and_ports(self):
        for ip in ('127.0.0.1', '10.0.0.1', '192.168.1.2', '169.254.169.254', '::1', '::ffff:127.0.0.1'):
            with patch.object(
                socket, 'getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, '', (ip, 443))]
            ):
                with self.assertRaises(ValueError):
                    public_proxy.public_addresses('example.test', 443)
        with patch.object(
            socket,
            'getaddrinfo',
            return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('1.1.1.1', 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('127.0.0.1', 443)),
            ],
        ):
            with self.assertRaises(ValueError):
                public_proxy.public_addresses('mixed.test', 443)
        with self.assertRaises(ValueError):
            public_proxy.public_addresses('example.test', 3000)

    def test_library_search_and_read_reject_other_account(self):
        _, native = self.session()
        other = self.other_account()
        doc = a.secrets.token_hex(16)
        with a.db() as c:
            c.execute(
                'INSERT INTO library VALUES (?,?,?,?,?,?,?,?)',
                (doc, other, None, 'file', 'private.txt', None, 'ready', time.time()),
            )
            a.features.index_document(c, doc, 'HiddenCanary project secret')
        self.assertNotIn('HiddenCanary', json.dumps(p.library({'action': 'search', 'query': 'HiddenCanary'}, native)))
        self.assertNotIn(doc, json.dumps(p.library({'action': 'list'}, native)))
        with self.assertRaises(ValueError):
            p.library({'action': 'read', 'id': doc}, native)

    def test_nonexistent_local_time_and_repeat(self):
        _, native = self.session()
        with self.assertRaises(ValueError):
            self.reminder(native, when='2027-03-28T02:30:00')
        r, _ = self.reminder(native, repeat='daily')
        with a.db() as c:
            c.execute('UPDATE personal_reminders SET due=? WHERE id=?', (time.time() - 10, r['id']))
        with patch.object(account, 'send_email') as send:
            p.dispatch_once()
            send.assert_called_once()
        result = p.reminders({'action': 'list'}, native)['reminders'][0]
        self.assertEqual(result['state'], 'pending')
        self.assertGreater(datetime.fromisoformat(result['when']).timestamp(), time.time())
