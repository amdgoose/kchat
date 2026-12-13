import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch, AsyncMock
import test_account_tools
import app as a
import account_tools as account
import agent_jobs as jobs


class AgentTests(unittest.TestCase):
    setUp = test_account_tools.AccountToolTests.setUp
    session = test_account_tools.AccountToolTests.session

    def task(self, native, **kw):
        args = {
            'action': 'create',
            'name': 'QA scheduled work',
            'prompt': 'Compute 17 * 19 with a tool.',
            'when': (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
            'request_id': 'qa-' + a.secrets.token_hex(8),
            **kw,
        }
        return jobs.schedule(args, native), args

    def tearDown(self):
        # Tests share an isolated database; leave no active records for another case.
        with a.db() as c:
            c.execute('DELETE FROM agent_runs WHERE owner=?', (self.owner,))
            c.execute('DELETE FROM agent_jobs WHERE owner=?', (self.owner,))

    def test_schedule_ownership_dedup_and_control(self):
        _, native = self.session()
        job, args = self.task(native)
        self.assertEqual(job['id'], jobs.schedule(args, native)['id'])
        with self.assertRaises(ValueError):
            jobs.schedule({**args, 'prompt': 'different'}, native)
        with patch.object(account, 'identity', return_value={'id': 'foreign-account'}):
            with self.assertRaises(ValueError):
                jobs.schedule({'action': 'cancel', 'id': job['id']}, native)
        self.assertEqual(jobs.schedule({'action': 'pause', 'id': job['id']}, native)['state'], 'paused')
        self.assertEqual(jobs.schedule({'action': 'resume', 'id': job['id']}, native)['state'], 'active')
        self.assertEqual(jobs.schedule({'action': 'cancel', 'id': job['id']}, native)['state'], 'cancelled')
        self.assertTrue(jobs.schedule({'action': 'delete', 'id': job['id']}, native)['deleted'])

    def test_cron_timezone_frequency_and_invalid_dst(self):
        now = datetime(2026, 9, 27, 12, tzinfo=timezone.utc).timestamp()
        due, expression, zone = jobs.due_at({'cron': '0 8 * * 1', 'timezone': 'Europe/Paris'}, now)
        self.assertEqual(datetime.fromtimestamp(due, timezone.utc).isoformat(), '2026-09-28T06:00:00+00:00')
        for args in (
            {'cron': '* * * * *'},
            {'cron': '*/10 * * * *'},
            {'cron': '0 8 * * *', 'when': '2026-09-28T08:00:00'},
            {'when': '2027-03-28T02:30:00'},
            {'cron': '0 0 0 * * *'},
        ):
            with self.assertRaises(ValueError):
                jobs.due_at(args, now)

    def test_documents_and_destinations_validated(self):
        _, native = self.session()
        with self.assertRaises(ValueError):
            self.task(native, documents=['foreign-document'])
        for channel, recipient in [
            ('email', 'a@example.invalid,b@example.invalid'),
            ('email', 'a@example.invalid\nBcc: x@example.invalid'),
            ('whatsapp', '0612345678'),
            ('chat', 'x@example.invalid'),
        ]:
            with self.assertRaises(ValueError):
                self.task(native, channel=channel, recipient=recipient)
        job, _ = self.task(native, channel='email', recipient='chosen@example.invalid')
        self.assertEqual(job['recipient'], 'chosen@example.invalid')
        with a.db() as c:
            c.execute("UPDATE users SET phone='' WHERE id=?", (self.owner,))
        with self.assertRaises(ValueError):
            self.task(native, channel='whatsapp')

    def test_child_identity_compression_and_guard(self):
        sid, native = self.session()
        with a.db() as c:
            rid, child = jobs.record(c, self.owner, 'delegate', sid, 'test', 'child-test')
        u = account.identity(child)
        self.assertEqual((u['id'], u['session']), (self.owner, sid))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'state.db'
            with sqlite3.connect(path) as c:
                c.execute('CREATE TABLE sessions(id TEXT,parent_session_id TEXT)')
                c.execute('INSERT INTO sessions VALUES (?,?)', ('compressed-child', child))
            with patch.object(account, 'NATIVE_DB', path):
                self.assertEqual(account.identity('compressed-child')['id'], self.owner)
        for tool, args in [
            ('kchat_send_message', {}),
            ('kchat_send_to_me', {}),
            ('khassoum_send', {}),
            ('kchat_schedule', {}),
            ('kchat_delegate', {}),
            ('kchat_reminder', {}),
            ('khassoum_site', {'action': 'publish'}),
        ]:
            with self.assertRaises(ValueError):
                jobs.guard(u, tool, args)
        jobs.guard(u, 'kchat_browser', {})
        jobs.mark(rid, 'cancel_requested')
        with self.assertRaises(ValueError):
            account.identity(child)
        with self.assertRaises(ValueError):
            jobs.guard(u, 'kchat_browser', {})

    def test_claim_once_results_history_and_cancel_children(self):
        _, native = self.session()
        job, _ = self.task(native)
        with a.db() as c:
            c.execute('UPDATE agent_jobs SET due=? WHERE id=?', (time.time() - 1, job['id']))
        rid = jobs.claim_job()
        self.assertIsNotNone(rid)
        self.assertIsNone(jobs.claim_job())
        run = jobs.get_run(rid)
        self.assertEqual(account.identity(run['native'])['id'], self.owner)
        with a.db() as c:
            child, _ = jobs.record(c, self.owner, 'delegate', run['parent_session'], 'child', 'nested-test')
        self.assertTrue(a.background_busy(run['parent_session']))
        jobs.schedule({'action': 'cancel', 'id': job['id']}, native)
        self.assertEqual(jobs.get_run(rid)['state'], 'cancel_requested')
        self.assertEqual(jobs.get_run(child)['state'], 'cancel_requested')
        self.assertEqual(
            jobs.schedule({'action': 'runs', 'id': job['id']}, native)['runs'][0]['conversation'], run['parent_session']
        )

    def test_blocked_account_cannot_admit_or_claim(self):
        _, native = self.session()
        job, _ = self.task(native)
        with a.db() as c:
            c.execute('UPDATE agent_jobs SET due=? WHERE id=?', (time.time() - 1, job['id']))
            c.execute('INSERT INTO admin_deletions VALUES (?,?)', (self.owner, '[]'))
        self.assertIsNone(jobs.claim_job())
        with self.assertRaises(ValueError):
            jobs.schedule({'action': 'list'}, native)

    def test_delivery_once_to_approved_destination_and_uncertainty_pauses(self):
        for failure in (False, True):
            _, native = self.session()
            job, _ = self.task(native, channel='email', recipient='chosen@example.invalid')
            with a.db() as c:
                c.execute('UPDATE agent_jobs SET due=? WHERE id=?', (time.time() - 1, job['id']))
            rid = jobs.claim_job()
            jobs.mark(rid, 'completed', result='real result')
            with a.db() as c:
                stored = dict(c.execute('SELECT * FROM agent_jobs WHERE id=?', (job['id'],)).fetchone())
                u = dict(c.execute('SELECT * FROM users WHERE id=?', (self.owner,)).fetchone())
            with patch.object(account, 'send_email', side_effect=TimeoutError if failure else None) as send:
                asyncio.run(jobs.deliver_and_reschedule(rid, stored, u, 'real result', []))
                asyncio.run(jobs.deliver_and_reschedule(rid, stored, u, 'real result', []))
                send.assert_called_once()
                self.assertEqual(send.call_args.args[0]['email'], 'chosen@example.invalid')
            with a.db() as c:
                state = c.execute('SELECT state FROM agent_jobs WHERE id=?', (job['id'],)).fetchone()[0]
            self.assertEqual(state, 'paused' if failure else 'completed')
            self.assertEqual(jobs.get_run(rid)['delivery'], 'uncertain' if failure else 'sent')

    def test_admission_reuses_exact_saved_payload_and_key(self):
        sid, native = self.session()
        with a.db() as c:
            rid, child = jobs.record(c, self.owner, 'delegate', sid, 'test', 'admission-test')
        body = {'session_id': child, 'input': 'test', 'instructions': 'private context'}
        jobs.mark(rid, 'running', request_body=json.dumps(body))
        import httpx

        client = AsyncMock()
        client.post.return_value = httpx.Response(
            202, json={'run_id': 'one-run'}, request=httpx.Request('POST', 'http://localhost')
        )
        with patch.object(a, 'headers', return_value={}):
            for _ in range(2):
                self.assertEqual(asyncio.run(jobs.admitted(client, jobs.get_run(rid), a)), 'one-run')
        self.assertEqual(client.post.call_args_list[0], client.post.call_args_list[1])
        self.assertEqual(client.post.call_args.kwargs['json'], body)

    def test_delegation_replay_does_not_run_work_twice(self):
        sid, native = self.session()

        async def execute(rid):
            jobs.mark(rid, 'completed', result='done')
            return {'success': True, 'result': 'done'}

        args = {'tasks': ['first', 'second'], 'request_id': 'replay-delegation'}
        with patch.object(jobs, 'execute', side_effect=execute) as run:
            result = asyncio.run(jobs.delegate(args, native))
            replay = asyncio.run(jobs.delegate(args, native))
            self.assertEqual(run.call_count, 2)
            self.assertTrue(all(r['success'] for r in result['results'] + replay['results']))
        with a.db() as c:
            ids = [r[0] for r in c.execute('SELECT id FROM agent_runs WHERE owner=?', (self.owner,))]
        for rid in ids:
            jobs.live.pop(rid, None)

    def test_terminal_gateway_interruption_is_settled(self):
        import httpx

        client = AsyncMock()
        client.get.return_value = httpx.Response(
            200, json={'status': 'interrupted'}, request=httpx.Request('GET', 'http://localhost')
        )
        with patch.object(a, 'headers', return_value={}):
            self.assertTrue(
                asyncio.run(jobs.stop_upstream(client, {'upstream_run': 'run-qa', 'parent_session': 'session-qa'}, a))
            )
        client.post.assert_not_awaited()

    def test_recovery_stops_without_replay_or_delivery(self):
        _, native = self.session()
        job, _ = self.task(native)
        with a.db() as c:
            c.execute('UPDATE agent_jobs SET due=? WHERE id=?', (time.time() - 1, job['id']))
        rid = jobs.claim_job()
        jobs.mark(rid, 'completed', delivery='delivering')
        with (
            patch.object(jobs, 'stop_upstream', new_callable=AsyncMock, return_value=True) as stop,
            patch.object(account, 'send_email') as send,
        ):
            asyncio.run(jobs.recover())
            send.assert_not_called()
            stop.assert_awaited_once()
        self.assertEqual(jobs.get_run(rid)['state'], 'interrupted')
        self.assertEqual(jobs.get_run(rid)['delivery'], 'uncertain')
        with a.db() as c:
            self.assertEqual(c.execute('SELECT state FROM agent_jobs WHERE id=?', (job['id'],)).fetchone()[0], 'paused')


if __name__ == '__main__':
    unittest.main()
