import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from common import fingerprint


class ProfilingFingerprintTests(unittest.TestCase):
    def test_counter_plan_and_startup_changes_trigger_regression(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / 'app'
            core = root / 'core'
            profile = root / 'profile'
            for p in (app, core, profile):
                p.mkdir()
            folder = app / 'profiling'
            folder.mkdir()
            plan = folder / 'roofline-gfx90a.json'
            plan.write_text('{"passes":[]}')
            startup = folder / 'sitecustomize.py'
            startup.write_text('prepare_v1')
            cfg = {'app': app, 'core': core, 'profile': profile, 'video_engine': str(root / 'no-runtime')}
            with patch('common.revision', return_value='commit'):
                one = fingerprint(cfg)['id']
                plan.write_text('{"passes":[[]]}')
                two = fingerprint(cfg)['id']
                self.assertNotEqual(one, two)
                startup.write_text('prepare_v2')
                self.assertNotEqual(two, fingerprint(cfg)['id'])


if __name__ == '__main__':
    unittest.main()
