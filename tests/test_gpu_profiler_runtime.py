import json, tempfile, time, types, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import gpu_profiling as gpu
import gpu_profiler_maintenance as maintenance
from gpu_profiler_charts import roofline_svg


class ProfilingReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.identity = 'f' * 32
        self.directory = self.root / 'jobs' / self.identity
        self.directory.mkdir(parents=True)
        gpu.atomic(
            self.directory / 'job.json',
            {'id': self.identity, 'state': 'maintenance', 'mode': 'roofline', 'owner': 'test', 'created': time.time()},
        )
        self.config = self.root / 'engine.json'
        self.config.write_text('{"preserve":"this exact file"}')

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_engine_restart_if_maintenance_was_cancelled_before_stop(self):
        gpu.atomic(self.root / 'maintenance.json', {'job': self.identity, 'engine_touched': False})
        with patch.object(maintenance, 'CACHE', self.root), patch.object(maintenance, 'control') as control:
            maintenance.restore(self.identity)
        control.assert_not_called()
        self.assertFalse((self.root / 'maintenance.json').exists())

    def test_restore_cleans_only_its_lab_containers_and_leaves_configuration_intact(self):
        original = self.config.read_bytes()
        gpu.atomic(self.root / 'maintenance.json', {'job': self.identity, 'engine_touched': True})
        gpu.atomic(self.root / 'unsafe.json', {'job': self.identity})
        with (
            patch.object(maintenance, 'CACHE', self.root),
            patch.object(maintenance, 'CONFIG', self.config),
            patch.object(maintenance, 'control') as control,
            patch.object(maintenance, 'await_health') as healthy,
            patch.object(maintenance, 'workers', return_value=([{'attach_ready': True}, {'attach_ready': True}], {})),
            patch.object(maintenance.subprocess, 'run') as command,
        ):
            maintenance.restore(self.identity)
        control.assert_called_once_with('restart')
        healthy.assert_called_once()
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse((self.root / 'maintenance.json').exists())
        self.assertFalse((self.root / 'unsafe.json').exists())
        self.assertTrue((self.directory / 'restoration.json').exists())
        for call in command.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[:3], ['docker', 'rm', '-f'])
            self.assertTrue(argv[-1].startswith('kchat-roof-' + self.identity[:12]))

    def test_restore_does_not_take_over_another_capture(self):
        gpu.atomic(self.root / 'maintenance.json', {'job': 'a' * 32, 'engine_touched': True})
        with patch.object(maintenance, 'CACHE', self.root), patch.object(maintenance, 'control') as control:
            maintenance.restore(self.identity)
        control.assert_not_called()
        self.assertTrue((self.root / 'maintenance.json').exists())

    def test_failed_restore_keeps_gate_and_quarantine(self):
        gpu.atomic(self.root / 'maintenance.json', {'job': self.identity, 'engine_touched': True})
        gpu.atomic(self.root / 'unsafe.json', {'job': self.identity})
        with (
            patch.object(maintenance, 'CACHE', self.root),
            patch.object(maintenance, 'control'),
            patch.object(maintenance, 'await_health', side_effect=RuntimeError('not healthy')),
            patch.object(maintenance.subprocess, 'run'),
        ):
            with self.assertRaises(RuntimeError):
                maintenance.restore(self.identity)
        self.assertTrue((self.root / 'maintenance.json').exists())
        self.assertTrue((self.root / 'unsafe.json').exists())

    def test_supervised_starting_job_counts_as_running(self):
        with patch.object(gpu.subprocess, 'check_output', return_value='activating\n'):
            self.assertTrue(gpu.full_service_active(self.identity))

    def test_verified_archive_preserves_raw_data_and_report(self):
        raw = self.directory / 'pass-0' / 'worker-0' / 'raw'
        raw.mkdir(parents=True)
        (raw / 'profile.csv').write_text('known original counter bytes')
        (self.directory / 'report.json').write_text('{"valid":true}')
        gpu.archive_capture(self.directory)
        self.assertFalse((self.directory / 'pass-0').exists())
        self.assertTrue((self.directory / 'report.json').exists())
        with zipfile.ZipFile(self.directory / 'raw.zip') as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read('pass-0/worker-0/raw/profile.csv').decode(), 'known original counter bytes')
            self.assertNotIn('job.json', archive.namelist())

    def test_bad_archive_never_deletes_raw_data(self):
        raw = self.directory / 'worker-1'
        raw.mkdir()
        (raw / 'data.csv').write_text('retain')
        with patch.object(zipfile.ZipFile, 'testzip', return_value='data.csv'):
            with self.assertRaises(RuntimeError):
                gpu.archive_capture(self.directory)
        self.assertTrue((raw / 'data.csv').exists())

    def test_live_failure_uses_supervised_recovery_and_gates_new_chat(self):
        import threading, gpu_profiler_runtime as runtime

        m = gpu.Manager.__new__(gpu.Manager)
        m.cache = self.root
        m.root = self.root / 'jobs'
        m.guard = threading.RLock()
        m.events = {}
        m.active_own = lambda j: True
        j = {
            'id': self.identity,
            'state': 'armed',
            'mode': 'trace',
            'seconds': 3,
            'owner': 'test',
            'session': '',
            'created': time.time(),
        }
        lock = types.SimpleNamespace(close=lambda: None)
        with (
            patch.object(runtime, 'engine_metrics', side_effect=[{'running': 1}, {}]),
            patch.object(runtime, 'collect', side_effect=RuntimeError('worker lost')),
            patch.object(gpu.subprocess, 'run') as command,
        ):
            m.worker(j, threading.Event(), lock)
        self.assertEqual(gpu.read_json(self.directory / 'job.json')['state'], 'restoring')
        self.assertTrue(gpu.read_json(self.root / 'maintenance.json')['engine_touched'])
        self.assertEqual(
            command.call_args.args[0],
            ['systemctl', '--user', 'start', '--no-block', 'kchat-profiler-recover@' + self.identity + '.service'],
        )

    def test_export_excludes_private_target_logs(self):
        (self.directory / 'engine-pass-0.log').write_text('private diagnostics')
        (self.directory / 'maintenance.log').write_text('private diagnostics')
        (self.directory / 'report.json').write_text('{}')
        gpu.archive_capture(self.directory)
        with zipfile.ZipFile(self.directory / 'raw.zip') as archive:
            self.assertNotIn('engine-pass-0.log', archive.namelist())
            self.assertNotIn('maintenance.log', archive.namelist())
            self.assertIn('report.json', archive.namelist())

    def test_separate_bf16_and_fp16_empirical_ceilings(self):
        report = {
            'full_roofline': {
                'peaks': {
                    '0': {
                        'MFMABF16Flops': 85000,
                        'MFMAF16Flops': 165000,
                        'BF16Flops': 1100,
                        'FP16Flops': 11000,
                        'HBMBw': 1400,
                    }
                },
                'points': [],
            }
        }
        bf16 = roofline_svg(report, dtype='BF16', memory='HBM')
        fp16 = roofline_svg(report, dtype='FP16', memory='HBM')
        self.assertIn('85.00 TFlops/s', bf16)
        self.assertNotIn('165.00 TFlops/s', bf16)
        self.assertIn('165.00 TFlops/s', fp16)
        with self.assertRaises(ValueError):
            roofline_svg(report, dtype='<script>')
        with self.assertRaises(ValueError):
            roofline_svg(report, gpu=3)


if __name__ == '__main__':
    unittest.main()
