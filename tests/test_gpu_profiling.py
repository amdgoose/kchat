"""Authorization, opt-in, concurrency, ownership and measurement semantics."""

import contextlib, csv, hashlib, importlib.util, json, sys, tempfile, threading, time, types, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import gpu_profiling as g


class ProfilingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.a = types.SimpleNamespace(
            app=FastAPI(), COOKIE='auth', running={}, digest=lambda s: hashlib.sha256(s.encode()).hexdigest()
        )

        def user(r):
            who = r.cookies.get('auth')
            if not who:
                raise HTTPException(401)
            return {
                'id': who,
                'email': {
                    'a': 'arnaud.toure@amd.com',
                    'b': 'goose@free.fr',
                    'c': 'arnaud@toure.pro',
                    'x': 'outsider@example.invalid',
                }.get(who, 'outsider@example.invalid'),
            }

        self.a.user = user
        self.a.owned_session = lambda s, o: None
        with patch.object(g.Manager, '__init__', lambda obj, a: g.Manager.__original_init__(obj, a, self.root)):
            g.register(self.a)
        self.m = self.a.gpu_profiler
        g.atomic(self.root / 'ready.json', {'test': True})
        self.client = TestClient(self.a.app)
        self.client.cookies.set('auth', 'a')
        self.finish = threading.Event()

    def tearDown(self):
        self.finish.set()
        self.tmp.cleanup()

    def enable(self):
        return self.client.post('/api/profiling/enable', json={'enabled': True}).json()['lease']

    def pending_worker(self, j, event, lock):
        try:
            self.finish.wait(2)
        finally:
            lock.close()

    def test_no_anonymous_or_other_account_access(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get('/api/profiling/capabilities').status_code, 401)
        self.client.cookies.set('auth', 'x')
        self.assertEqual(self.client.get('/api/profiling/capabilities').json(), {'allowed': False})
        for method, path, payload in [
            ('post', '/enable', {'enabled': True}),
            ('get', '/jobs', None),
            ('get', '/jobs/' + 'f' * 32, None),
            ('get', '/jobs/' + 'f' * 32 + '/report', None),
            ('get', '/jobs/' + 'f' * 32 + '/download/raw', None),
            ('post', '/jobs', {'lease': 'x', 'mode': 'roofline'}),
            ('post', '/jobs/' + 'f' * 32 + '/cancel', {}),
            ('delete', '/jobs/' + 'f' * 32, None),
        ]:
            self.assertEqual(self.client.request(method, '/api/profiling' + path, json=payload).status_code, 403)

    def test_all_three_allowed_but_default_off(self):
        for user in 'abc':
            self.client.cookies.set('auth', user)
            cap = self.client.get('/api/profiling/capabilities').json()
            self.assertTrue(cap['allowed'])
            self.assertFalse(cap['enabled'])
            self.assertEqual(
                self.client.post('/api/profiling/jobs', json={'lease': 'no', 'mode': 'trace'}).status_code, 403
            )

    def test_disable_expire_and_login_scoping(self):
        lease = self.enable()
        self.client.post('/api/profiling/enable', json={'enabled': False})
        self.assertEqual(
            self.client.post('/api/profiling/jobs', json={'lease': lease, 'mode': 'trace'}).status_code, 403
        )
        lease = self.enable()
        key = self.a.digest('a')
        self.m.leases[key] = (lease, time.time() - 1)
        self.assertEqual(
            self.client.post('/api/profiling/jobs', json={'lease': lease, 'mode': 'trace'}).status_code, 403
        )
        lease = self.enable()
        self.client.cookies.set('auth', 'b')
        self.assertEqual(
            self.client.post('/api/profiling/jobs', json={'lease': lease, 'mode': 'trace'}).status_code, 403
        )

    def test_no_arbitrary_pid_commands_duration_and_single_capture(self):
        lease = self.enable()
        for extras in ({'pid': 1}, {'command': 'sh'}, {'seconds': 60}, {'mode': 'shell'}, {'seconds': -5}):
            self.assertEqual(
                self.client.post('/api/profiling/jobs', json={'lease': lease, 'mode': 'trace', **extras}).status_code,
                422,
            )
        with patch.object(g.Manager, 'worker', self.pending_worker):
            response = self.client.post('/api/profiling/jobs', json={'lease': lease, 'mode': 'trace', 'seconds': 3})
            self.assertEqual(response.status_code, 200)
            identity = response.json()['id']
            self.assertEqual(
                self.client.post('/api/profiling/jobs', json={'lease': lease, 'mode': 'trace'}).status_code, 403
            )
            new = self.enable()
            self.assertEqual(
                self.client.post(
                    '/api/profiling/jobs', json={'lease': new, 'mode': 'roofline', 'maintenance': True}
                ).status_code,
                409,
            )
            self.client.cookies.set('auth', 'b')
            for path in ('', '/report', '/download/raw'):
                self.assertEqual(self.client.get('/api/profiling/jobs/' + identity + path).status_code, 404)
            self.assertEqual(self.client.delete('/api/profiling/jobs/' + identity).status_code, 404)
        self.finish.set()
        time.sleep(0.02)

    def test_reject_path_traversal_and_active_delete(self):
        self.assertEqual(self.client.get('/api/profiling/jobs/..%2f..%2fetc').status_code, 404)
        p = self.root / 'jobs' / ('a' * 32)
        p.mkdir()
        g.atomic(p / 'job.json', {'id': 'a' * 32, 'owner': 'a', 'state': 'capturing', 'created': time.time()})
        self.assertEqual(self.client.delete('/api/profiling/jobs/' + 'a' * 32).status_code, 409)

    def test_interval_union_and_no_nan(self):
        self.assertEqual(g.intervals_union([(0, 20), (10, 30), (40, 50)]), 40)
        self.assertIsNone(g.number('nan'))
        self.assertIsNone(g.number('inf'))

    def test_physical_counter_formulas_and_missing_is_not_zero(self):
        raw = self.root / 'worker-1' / 'raw'
        raw.mkdir(parents=True)
        counters = {
            'SQ_INSTS_VALU_ADD_F32': 1,
            'SQ_INSTS_VALU_MUL_F32': 2,
            'SQ_INSTS_VALU_FMA_F32': 3,
            'SQ_INSTS_VALU_TRANS_F32': 4,
            'SQ_INSTS_VALU_MFMA_MOPS_F32': 5,
            'SQ_INSTS_VALU_MFMA_MOPS_F16': 6,
            'SQ_INSTS_VALU_MFMA_MOPS_BF16': 7,
            'TCC_EA_RDREQ_32B_sum': 3,
            'TCC_EA_RDREQ_sum': 8,
            'TCC_EA_WRREQ_64B_sum': 2,
            'TCC_EA_WRREQ_sum': 6,
        }
        headers = [
            'Process_Id',
            'Dispatch_Id',
            'Agent_Id',
            'Kernel_Name',
            'Counter_Name',
            'Counter_Value',
            'Start_Timestamp',
            'End_Timestamp',
        ]
        with (raw / 'a_counter_collection.csv').open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for k, v in counters.items():
                writer.writerow([1, 1, 'Agent 2', '<unsafe & kernel>', k, v, 100, 1100])
            writer.writerow([1, 2, 'Agent 2', 'missing', 'SQ_WAVES', 5, 200, 1200])
        report = g.analyze(self.root)
        self.assertEqual(report['incomplete_counter_dispatches'], 1)
        self.assertEqual(len(report['roofline']), 1)
        p = report['roofline'][0]
        self.assertEqual(p['covered_flops'], 64 * (1 + 2 + 6 + 4) + 512 * (5 + 6 + 7))
        self.assertEqual(p['bytes'], 3 * 32 + 5 * 64 + 2 * 64 + 4 * 32)
        self.assertIn('&lt;unsafe &amp; kernel&gt;', g.svg_roof(report))
        self.assertNotIn('<unsafe & kernel>', g.svg_roof(report))


if not hasattr(g.Manager, '__original_init__'):
    g.Manager.__original_init__ = g.Manager.__init__
if __name__ == '__main__':
    unittest.main()
