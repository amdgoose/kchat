import tempfile, types, time, unittest, hashlib, zipfile
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
import gpu_profiling as gpu


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)
        self.root = self.cache / 'jobs'
        self.root.mkdir()
        self.a = types.SimpleNamespace(
            user=lambda r: {'id': 'owner', 'email': 'arnaud.toure@amd.com'},
            running={},
            digest=lambda s: hashlib.sha256(s.encode()).hexdigest(),
            owned_session=lambda s, o: None,
        )
        self.request = types.SimpleNamespace(cookies={'auth': 'test'})
        self.a.COOKIE = 'auth'
        gpu.atomic(self.cache / 'ready.json', {})

    def tearDown(self):
        self.tmp.cleanup()

    def capture(self, index, state='complete', owner='owner'):
        identity = f'{index:032x}'
        p = self.root / identity
        p.mkdir()
        gpu.atomic(
            p / 'job.json',
            {
                'id': identity,
                'owner': owner,
                'state': state,
                'created': time.time() - 400 * 86400 - index,
                'mode': 'trace',
            },
        )
        gpu.atomic(p / 'report.json', {'original': identity})
        with zipfile.ZipFile(p / 'raw.zip', 'w') as archive:
            archive.writestr('kernel_trace.csv', 'original raw counter and trace data')
        return identity

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def assert_preserved(self, snapshot):
        for p, original in snapshot.items():
            self.assertEqual(p.read_bytes(), original)

    def test_restart_and_time_do_not_delete_any_old_terminal_capture(self):
        for i, state in enumerate(sorted(gpu.TERMINAL), 1):
            self.capture(i, state)
        before = self.snapshot()
        gpu.Manager(self.a, self.cache)
        with patch.object(gpu.time, 'time', return_value=time.time() + 20 * 365 * 86400):
            gpu.Manager(self.a, self.cache)
        self.assert_preserved(before)

    def test_old_captures_remain_listed_downloadable_and_owned(self):
        for i in range(1, 32):
            self.capture(i)
        foreign = self.capture(50, owner='other')
        m = gpu.Manager(self.a, self.cache)
        self.assertEqual(len(m.list(self.request)['jobs']), 31)
        self.assertEqual(m.result(self.request, f'{31:032x}'), {'original': f'{31:032x}'})
        self.assertTrue(Path(m.download(self.request, f'{31:032x}', 'raw').path).exists())
        with self.assertRaises(HTTPException) as e:
            m.delete(self.request, foreign)
        self.assertEqual(e.exception.status_code, 404)

    def test_new_capture_keeps_every_old_report(self):
        self.capture(1)
        before = self.snapshot()
        m = gpu.Manager(self.a, self.cache)
        lease = m.enable(self.request, gpu.Enable(enabled=True))['lease']

        class IdleThread:
            def __init__(self, target, args, **kwargs):
                self.lock = args[-1]

            def start(self):
                self.lock.close()

        with patch.object(gpu.threading, 'Thread', IdleThread):
            j = m.start(self.request, gpu.Start(lease=lease, mode='trace'))
        self.assertEqual(j['state'], 'armed')
        self.assert_preserved(before)

    def test_storage_limit_refuses_new_capture_without_evicting_old_files(self):
        self.capture(1)
        before = self.snapshot()
        m = gpu.Manager(self.a, self.cache)
        lease = m.enable(self.request, gpu.Enable(enabled=True))['lease']
        with patch.object(gpu, 'MAX_BYTES', 1):
            with self.assertRaises(HTTPException) as e:
                m.start(self.request, gpu.Start(lease=lease, mode='trace'))
        self.assertEqual(e.exception.status_code, 507)
        self.assert_preserved(before)

    def test_explicit_delete_only_removes_selected_capture(self):
        selected = self.capture(1)
        other = self.capture(2)
        m = gpu.Manager(self.a, self.cache)
        before = {p: p.read_bytes() for p in (self.root / other).iterdir()}
        self.assertEqual(m.delete(self.request, selected), {'ok': True})
        self.assertFalse((self.root / selected).exists())
        self.assert_preserved(before)

    def test_capabilities_advertise_no_expiration_and_stay_off(self):
        cap = gpu.Manager(self.a, self.cache).capabilities(self.request)
        self.assertIsNone(cap['retention_days'])
        self.assertEqual(cap['retention_policy'], 'until_user_deletion')
        self.assertFalse(cap['enabled'])


if __name__ == '__main__':
    unittest.main()
