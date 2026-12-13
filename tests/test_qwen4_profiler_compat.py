import unittest, tempfile, json, hashlib
from pathlib import Path
from unittest.mock import patch
import gpu_profiler_runtime as runtime
import gpu_profiling as gpu


class RuntimeCompatibilityTests(unittest.TestCase):
    def info(self, image, model):
        return {
            'Config': {
                'Image': image,
                'Cmd': [
                    '--served-model-name',
                    model,
                    'qwen3.6-35b-a3b',
                    '--dtype',
                    'bfloat16',
                    '--tensor-parallel-size',
                    '2',
                ],
            }
        }

    def test_qwen4_uses_its_native_sdk_and_actual_model(self):
        p = runtime.runtime_profile(self.info(runtime.QWEN4_IMAGE, 'qwen4-35b-a3b'))
        self.assertEqual(p['model_id'], 'qwen4-35b-a3b')
        self.assertIn('_rocm_sdk_devel', p['rocprof_binary'])
        self.assertIn('0.35.0', p['engine'])

    def test_old_engine_keeps_its_validated_tools(self):
        p = runtime.runtime_profile(self.info(runtime.LEGACY_IMAGE, 'qwen3.6-35b-a3b'))
        self.assertIn('sdk-next/bin', p['rocprof_binary'])

    def test_unknown_image_is_rejected(self):
        with self.assertRaises(RuntimeError):
            runtime.runtime_profile(self.info('unvalidated:latest', 'qwen4-35b-a3b'))

    def test_wrong_model_and_parallelism_are_rejected(self):
        with self.assertRaises(RuntimeError):
            runtime.runtime_profile(self.info(runtime.QWEN4_IMAGE, 'qwen3.6-35b-a3b'))
        data = self.info(runtime.QWEN4_IMAGE, 'qwen4-35b-a3b')
        data['Config']['Cmd'][-1] = '1'
        with self.assertRaises(RuntimeError):
            runtime.runtime_profile(data)

    def test_engine_change_disables_ready_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            gpu.atomic(p / 'ready.json', {'engine_config_sha256': hashlib.sha256(b'validated').hexdigest()})
            with patch.object(Path, 'read_bytes', return_value=b'validated'):
                self.assertTrue(gpu.installation_ready(p))
            with patch.object(Path, 'read_bytes', return_value=b'different'):
                self.assertFalse(gpu.installation_ready(p))


if __name__ == '__main__':
    unittest.main()
