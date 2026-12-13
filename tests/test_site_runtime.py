import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import test_repair_regressions as fixtures
import account_tools as account
import site_runtime


class SiteRuntimeTests(unittest.TestCase):
    setUp = fixtures.RepairTests.setUp

    def test_publication_reports_javascript_startup_failure_instead_of_success(self):
        failure = {
            'available': True,
            'runtime_ok': False,
            'page_errors': ['localStorage SecurityError'],
            'functional_tested': False,
        }
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(account, 'SITES', Path(folder)),
            patch.object(site_runtime, 'request', return_value=failure),
        ):
            result = account.site(
                {
                    'action': 'publish',
                    'files': [
                        {
                            'path': 'game/index.html',
                            'content': '<button>Jouer</button><script>localStorage.getItem("best")</script>',
                        }
                    ],
                },
                self.native,
            )
            self.assertFalse(result['success'])
            self.assertEqual(result['published'], ['game/index.html'])
            self.assertIn('localStorage', result['validation']['pages']['game/index.html']['page_errors'][0])
            self.assertFalse(result['validation']['functional_tested'])

    def test_browser_check_refuses_paths_not_owned_by_the_session_before_starting_a_process(self):
        with patch.object(site_runtime.subprocess, 'run', side_effect=AssertionError('Browser started')):
            with self.assertRaisesRegex(ValueError, 'introuvable'):
                site_runtime.check({'path': 'another-account/index.html'}, self.native, image='unused')
            with self.assertRaises(ValueError):
                site_runtime.check({'path': '../index.html'}, self.native, image='unused')

    def test_check_dispatch_and_automatic_batch_limit(self):
        with patch.object(site_runtime, 'request', return_value={'available': True, 'runtime_ok': True}) as check:
            account.site({'action': 'check', 'path': 'game/index.html', 'click': ['#play']}, self.native)
            check.assert_called_once_with(self.native, 'game/index.html', ['#play'])
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(account, 'SITES', Path(folder)),
            patch.object(site_runtime, 'request', return_value={'available': True, 'runtime_ok': True}) as check,
        ):
            result = account.site(
                {
                    'action': 'publish',
                    'files': [{'path': f'page-{i}.html', 'content': '<script>let x=1;</script>'} for i in range(4)],
                },
                self.native,
            )
            self.assertTrue(result['success'])
            self.assertEqual(check.call_count, 3)
            self.assertIsNone(result['validation']['pages']['page-3.html']['runtime_ok'])


if __name__ == '__main__':
    unittest.main()
