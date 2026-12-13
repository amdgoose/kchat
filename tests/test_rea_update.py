import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import rea_update as update


def metadata(published='6.6.0', announced='6.7.0'):
    return {
        'published': published,
        'announced': announced,
        'integrity': 'sha512-' + base64.b64encode(hashlib.sha512(b'package').digest()).decode(),
        'tarball': update.REGISTRY + '/-/rea-agents-' + published + '.tgz',
        'release_url': 'https://github.com/morluto/rea/releases/tag/rea-agents-' + announced,
    }


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manager = update.Updater(self.root, self.root / 'source')
        self.job = {'id': 'a' * 32, 'owner': 'operator', 'state': 'queued', 'check_only': False}

    def test_failed_validation_keeps_live_image_unchanged(self):
        before = update.descriptor(self.root)
        with (
            patch.object(update, 'releases', return_value=metadata()),
            patch.object(self.manager, 'candidate', side_effect=RuntimeError('MCP validation failed')),
        ):
            self.manager.run(self.job, self.manager.lock())
        self.assertEqual(update.descriptor(self.root), before)
        self.assertEqual(self.manager.status(self.job['id'])['state'], 'failed')

    def test_github_ahead_of_npm_is_not_installed(self):
        with (
            patch.object(update, 'releases', return_value=metadata('6.5.0')),
            patch.object(self.manager, 'candidate') as build,
        ):
            self.manager.run(self.job, self.manager.lock())
        build.assert_not_called()
        self.assertEqual(self.manager.status(self.job['id'])['outcome'], 'awaiting_package')

    def test_validated_candidate_commits_and_saves_previous(self):
        image = 'kchat-private-tools:rea-update-6.6.0-' + 'b' * 12
        with (
            patch.object(update, 'releases', return_value=metadata()),
            patch.object(self.manager, 'candidate', return_value=image),
        ):
            self.manager.run(self.job, self.manager.lock())
        active = update.descriptor(self.root)
        self.assertEqual(active['version'], '6.6.0')
        self.assertEqual(active['previous']['version'], '6.5.0')
        self.assertTrue((self.manager.root / self.job['id'] / 'previous-runtime.json').exists())
        self.assertEqual(self.manager.status(self.job['id'])['outcome'], 'updated')

    def test_check_never_builds(self):
        self.job['check_only'] = True
        with (
            patch.object(update, 'releases', return_value=metadata()),
            patch.object(self.manager, 'candidate') as build,
        ):
            self.manager.run(self.job, self.manager.lock())
        build.assert_not_called()
        self.assertEqual(self.manager.status(self.job['id'])['outcome'], 'available')

    def test_downgrade_and_concurrent_state_changes_are_rejected(self):
        self.assertRaises(
            ValueError, self.manager.activate, self.job, metadata('6.4.0'), update.descriptor(self.root), 'unused'
        )
        current = update.descriptor(self.root)
        update.atomic(self.root / 'rea-runtime.json', {'image': 'kchat-private-tools:rea-v3', 'version': '6.5.0'})
        self.assertRaises(ValueError, self.manager.activate, self.job, metadata(), current, 'unused')

    def test_interrupted_job_is_not_claimed_successful(self):
        self.manager.write_job(self.job, state='running')
        self.assertEqual(self.manager.status(self.job['id'])['outcome'], 'interrupted')

    def test_commit_receipt_survives_interrupted_status_write(self):
        self.manager.write_job(self.job, state='running', installed='6.5.0')
        self.manager.activate(
            self.job, metadata(), update.descriptor(self.root), 'kchat-private-tools:rea-update-6.6.0-' + 'b' * 12
        )
        status = self.manager.status(self.job['id'])
        self.assertEqual(
            (status['outcome'], status['previous_version'], status['installed']), ('updated', '6.5.0', '6.6.0')
        )

    def test_second_request_reuses_locked_job(self):
        self.manager.write_job(self.job, state='running')
        update.atomic(self.manager.root / 'latest.json', {'id': self.job['id']})
        lock = self.manager.lock()
        try:
            self.assertEqual(self.manager.start('another-operator')['id'], self.job['id'])
        finally:
            lock.close()

    def test_only_explicit_update_operators_are_allowed(self):
        update.atomic(
            self.root / 'server-access.json', {'diagnostic_owners': ['reader'], 'rea_update_owners': ['operator']}
        )
        self.assertFalse(update.allowed(self.root, {'id': 'reader'}))
        self.assertTrue(update.allowed(self.root, {'id': 'operator'}))
        self.assertFalse(update.allowed(self.root, {'id': 'operator', '_agent_run': {'id': 'job'}}))

    def test_archive_digest_mismatch_is_rejected(self):
        m = metadata()

        class Response(io.BytesIO):
            def geturl(self):
                return m['tarball']

        with patch.object(update.urllib.request, 'urlopen', return_value=Response(b'tampered')):
            self.assertRaises(ValueError, update.archive, m, self.root / 'package.tgz')

    def test_nonofficial_package_metadata_is_rejected(self):
        m = metadata()
        npm = {
            'version': m['published'],
            'repository': {'url': 'https://github.com/other/rea.git'},
            'dist': {'integrity': m['integrity'], 'tarball': m['tarball']},
        }
        with patch.object(update, 'fetch_json', return_value=npm):
            self.assertRaises(ValueError, update.releases)


if __name__ == '__main__':
    unittest.main()
