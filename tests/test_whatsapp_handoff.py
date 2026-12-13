import asyncio
import importlib.util
import json
from pathlib import Path
import secrets
import sys
import time
import types
import unittest
from unittest.mock import patch, AsyncMock
import test_account_tools
import app as a
import account_tools as account
import whatsapp_handoff as h


class HandoffTests(unittest.TestCase):
    setUp = test_account_tools.AccountToolTests.setUp
    session = test_account_tools.AccountToolTests.session

    def tearDown(self):
        with account.db() as c:
            c.execute('DELETE FROM whatsapp_handoffs WHERE owner=?', (self.owner,))

    def delivery(self, message='out-1', text='Voici le document demandé.', file=True):
        sid, native = self.session()
        u = account.identity(native)
        f = None
        if file:
            fid = secrets.token_hex(24)
            path = account.DATA / 'files' / fid
            path.write_bytes(b'EXACT_KCHAT_DOCUMENT')
            with account.db() as c:
                c.execute(
                    'INSERT INTO files VALUES (?,?,?,?,?,?)',
                    (fid, self.owner, 'report.txt', 'text/plain', 20, time.time()),
                )
            f = account.file_for(u, fid)
        h.record(u, text, f, {'success': True, 'messageId': message})
        return u, f

    def event(self, quote=None, body='Merci, envoie le moi sur mon email', id='in-1'):
        return {
            'senderId': self.phone[1:] + '@s.whatsapp.net',
            'chatId': self.phone[1:] + '@s.whatsapp.net',
            'messageId': id,
            'body': body,
            'hasQuotedMessage': bool(quote),
            'quotedMessageId': quote,
            'isGroup': False,
        }

    def test_exact_attachment_not_legacy_history_and_idempotence(self):
        u, f = self.delivery()
        with account.db() as c:
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (u['session'], 'assistant', 'FAKE_OLD_LOGIN_PASSWORD', json.dumps([]), time.time()),
            )
        with patch.object(account, 'send_email') as send:
            self.assertIn('transmis', h.route(self.event()))
            self.assertIn('transmis', h.route(self.event()))
            send.assert_called_once()
            target, subject, text, attachment = send.call_args.args
            self.assertEqual(target['email'], self.owner + '@example.invalid')
            self.assertEqual(attachment['id'], f['id'])
            self.assertEqual(attachment['path'].read_bytes(), b'EXACT_KCHAT_DOCUMENT')
            self.assertNotIn('FAKE_OLD', text)

    def test_multiple_files_require_quote(self):
        _, first = self.delivery('out-1')
        self.delivery('out-2')
        with patch.object(account, 'send_email') as send:
            self.assertEqual(h.route(self.event()), h.CLARIFY)
            send.assert_not_called()
            self.assertIn('transmis', h.route(self.event('out-1')))
            self.assertEqual(send.call_args.args[-1]['id'], first['id'])

    def test_subject_change_and_expiry_require_identification(self):
        self.delivery()
        self.assertIsNone(h.route(self.event(body='Quel est le programme TV ?', id='topic')))
        with patch.object(account, 'send_email') as send:
            self.assertEqual(h.route(self.event()), h.CLARIFY)
            send.assert_not_called()
            self.assertIn('transmis', h.route(self.event('out-1')))
        with account.db() as c:
            c.execute('UPDATE whatsapp_handoffs SET created=? WHERE owner=?', (time.time() - h.TTL - 1, self.owner))
        with patch.object(account, 'send_email') as send:
            self.assertEqual(h.route(self.event('out-1', id='expired')), h.CLARIFY)
            send.assert_not_called()

    def test_unknown_quote_missing_manifest_or_modified_file_never_falls_back(self):
        with patch.object(account, 'send_email') as send:
            self.assertEqual(h.route(self.event()), h.CLARIFY)
            _, f = self.delivery()
            self.assertEqual(h.route(self.event('some-old-whatsapp-message')), h.CLARIFY)
            f['path'].write_bytes(b'CHANGED_CONTENT')
            self.assertEqual(h.route(self.event('out-1')), h.CLARIFY)
            send.assert_not_called()

    def test_other_users_groups_unresolved_ids_and_owner_messages(self):
        self.delivery()
        with patch.object(account, 'send_email') as send:
            for extra in [{'senderId': '12025550142@s.whatsapp.net'}, {'isGroup': True}, {'fromOwner': True}]:
                self.assertIsNone(h.route({**self.event('out-1'), **extra}))
            self.assertEqual(h.route({**self.event('out-1'), 'senderId': '123456789@lid'}), h.CLARIFY)
            send.assert_not_called()

    def test_external_or_shared_phone_does_not_create_handoff(self):
        u, f = self.delivery()
        with account.db() as c:
            c.execute('DELETE FROM whatsapp_handoffs WHERE owner=?', (self.owner,))
        h.record({**u, 'phone': '+12025550142'}, 'external', f, {'messageId': 'external'})
        with account.db() as c:
            self.assertEqual(
                c.execute('SELECT count(*) FROM whatsapp_handoffs WHERE owner=?', (self.owner,)).fetchone()[0], 0
            )
            other = secrets.token_hex(16)
            c.execute(
                'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                (other, other + '@example.invalid', self.owner),
            )
        h.record(u, 'shared', f, {'messageId': 'shared'})
        with patch.object(account, 'send_email') as send:
            self.assertEqual(h.route(self.event('shared')), h.CLARIFY)
            send.assert_not_called()

    def test_text_forward_and_current_email(self):
        self.delivery(text='EXACT_KCHAT_TEXT', file=False)
        with account.db() as c:
            c.execute('UPDATE users SET email=? WHERE id=?', ('updated@example.invalid', self.owner))
        with patch.object(account, 'send_email') as send:
            self.assertIn('transmis', h.route(self.event(body='Thanks, send it to my email.')))
            self.assertEqual(send.call_args.args[0]['email'], 'updated@example.invalid')
            self.assertEqual(send.call_args.args[2], 'EXACT_KCHAT_TEXT')
            self.assertIsNone(send.call_args.args[3])

    def test_negative_or_external_destination_and_uncertain_delivery(self):
        self.delivery()
        with patch.object(account, 'send_email') as send:
            for msg in [
                "Ne l'envoie jamais sur mon email",
                'Send it to someone@example.com by email',
                'As-tu envoyé le document sur mon email ?',
                'Did you send it to my email?',
            ]:
                self.assertNotIn('transmis', h.route(self.event(body=msg)))
            send.assert_not_called()
        with patch.object(account, 'send_email', side_effect=TimeoutError) as send:
            self.assertNotIn('transmis', h.route(self.event()))
            self.assertNotIn('transmis', h.route(self.event()))
            send.assert_called_once()

    def test_polite_french_request_can_use_infinitive(self):
        self.delivery()
        with patch.object(account, 'send_email') as send:
            self.assertIn('transmis', h.route(self.event(body="Merci, peux-tu me l'envoyer sur mon email ?")))
            send.assert_called_once()

    def test_delivery_receipt_is_captured_from_actual_bridge_response(self):
        u, f = self.delivery()
        with patch.object(account.httpx, 'post') as post:
            post.return_value.json.return_value = {'success': True, 'messageId': 'bridge-receipt'}
            account.send_whatsapp(u, 'caption', f)
        with account.db() as c:
            row = c.execute(
                'SELECT owner,file FROM whatsapp_handoffs WHERE message_id=?', ('bridge-receipt',)
            ).fetchone()
            self.assertEqual(row['owner'], self.owner)
            self.assertEqual(row['file'], f['id'])

    def test_adapter_intercepts_before_legacy_handler_and_unloads_cleanly(self):
        self.delivery()

        class Base:
            handle_message = AsyncMock()

        old = Base.handle_message
        cleanups = []
        spec = importlib.util.spec_from_file_location(
            'handoff_plugin_test', Path(__file__).resolve().parent.parent / 'plugins/kchat_whatsapp_handoff/__init__.py'
        )
        plugin = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'gateway.platforms.base': types.SimpleNamespace(BasePlatformAdapter=Base)}):
            spec.loader.exec_module(plugin)
            plugin.register(types.SimpleNamespace(on_unload=cleanups.append))
        adapter = Base()
        adapter._bridge_port = 3000
        adapter.send = AsyncMock()
        e = types.SimpleNamespace(
            source=types.SimpleNamespace(platform=types.SimpleNamespace(value='whatsapp'), chat_id=self.phone),
            raw_message=self.event(),
            text=self.event()['body'],
            message_id='in-1',
        )
        with patch.object(account, 'send_email') as send:
            asyncio.run(adapter.handle_message(e))
            send.assert_called_once()
        old.assert_not_called()
        adapter.send.assert_awaited_once()
        cleanups[0]()
        self.assertIs(Base.handle_message, old)


if __name__ == '__main__':
    unittest.main()
