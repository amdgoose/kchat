import json, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from common import atomic, fingerprint
from watch import decision
import regression_delivery_guard as guard


class WatchTests(unittest.TestCase):
    def test_update_must_settle_and_each_version_is_attempted_only_once(self):
        action, pending = decision({}, 'new', {}, 100, 300)
        self.assertEqual(action, 'PENDING')
        self.assertEqual(decision(pending, 'new', {}, 399, 300)[0], 'PENDING')
        self.assertEqual(decision(pending, 'new', {}, 400, 300)[0], 'READY')
        for state in ['PASS', 'FAIL', 'RUNNING', 'STALE']:
            self.assertEqual(decision(pending, 'new', {'new': {'status': state}}, 900, 300)[0], state)
        self.assertEqual(decision(pending, 'newer', {}, 900, 300)[1]['since'], 900)

    def test_source_changes_are_detected_but_runtime_outputs_are_not(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / 'app'
            core = root / 'core'
            profile = root / 'profile'
            for path in [app, core, profile]:
                path.mkdir()
            (app / 'app.py').write_text('v1')
            (core / 'gateway').mkdir()
            (core / 'gateway/run.py').write_text('v1')
            cfg = {'app': app, 'core': core, 'profile': profile}
            with patch('common.revision', return_value='commit'):
                one = fingerprint(cfg)['id']
                (app / 'cache.mp4').write_bytes(b'output')
                self.assertEqual(fingerprint(cfg)['id'], one)
                (app / 'app.py').write_text('v2')
                two = fingerprint(cfg)['id']
                self.assertNotEqual(one, two)
                (core / 'gateway/run.py').write_text('v2')
                self.assertNotEqual(two, fingerprint(cfg)['id'])

    def test_craft_registry_and_managed_guides_trigger_the_post_update_recipe(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / 'kchat'
            core = root / 'core'
            profile = root / 'profile'
            for path in [app, core, profile]:
                path.mkdir()
            craft = root / 'craft-pilot'
            guide = craft / 'skills/gridcraft/SKILL.md'
            guide.parent.mkdir(parents=True)
            guide.write_text('Guide version 1')
            registry = craft / 'apps-manifest.json'
            registry.write_text('{"apps":[]}')
            with patch('common.revision', return_value='commit'):
                one = fingerprint({'app': app, 'core': core, 'profile': profile})['id']
                guide.write_text('Guide version 2')
                two = fingerprint({'app': app, 'core': core, 'profile': profile})['id']
                self.assertNotEqual(one, two)
                registry.write_text('{"apps":["gridcraft"]}')
                self.assertNotEqual(two, fingerprint({'app': app, 'core': core, 'profile': profile})['id'])

    def test_atomic_report_is_private_and_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.json'
            atomic(path, {'status': 'PASS'})
            self.assertEqual(json.loads(path.read_text())['status'], 'PASS')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            atomic(path, {'trace_cache': b'opaque'})
            self.assertEqual(json.loads(path.read_text())['trace_cache']['bytes'], 6)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            'CREATE TABLE regression_delivery_guards(owner TEXT PRIMARY KEY,state TEXT,phone TEXT,file TEXT,caption TEXT)'
        )
        self.db.execute(
            'INSERT INTO regression_delivery_guards VALUES (?,?,?,?,?)',
            ('qa', 'disabled', '+12025550142', 'pdf', 'Expected caption'),
        )

    def claim(self, channel='whatsapp', phone='+12025550142', file='pdf', caption='Expected caption', recipient=None):
        return guard.claim(
            self.db,
            {'id': 'qa'},
            channel,
            {'phone': phone},
            {'id': file},
            {'text': caption, **({'recipient': recipient} if recipient else {})},
        )

    def test_no_send_mode_cannot_send_even_if_the_model_attempts_it(self):
        with self.assertRaises(ValueError):
            self.claim()

    def test_only_the_armed_owned_file_and_operator_number_can_be_sent_once(self):
        self.db.execute("UPDATE regression_delivery_guards SET state='armed'")
        for overrides in [
            {'channel': 'email'},
            {'phone': '+12025550143'},
            {'file': 'wrong'},
            {'caption': 'wrong'},
            {'recipient': '+12025550142'},
        ]:
            with self.assertRaises(ValueError):
                self.claim(**overrides)
        self.claim()
        self.assertEqual(self.db.execute('SELECT state FROM regression_delivery_guards').fetchone()[0], 'claimed')
        with self.assertRaises(ValueError):
            self.claim()

    def test_normal_accounts_are_not_affected(self):
        guard.claim(self.db, {'id': 'normal'}, 'email', {}, None, {})
        empty = sqlite3.connect(':memory:')
        guard.claim(empty, {'id': 'normal'}, 'email', {}, None, {})


if __name__ == '__main__':
    unittest.main()
