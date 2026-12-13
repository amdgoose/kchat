"""New and repaired PDFs are exported; old files and failed output are not substituted."""

import json
import unittest
from unittest.mock import patch
import test_features  # Establish the isolated database before importing account-backed tools.
import sandbox_tools as tools


class SandboxPdfExports(unittest.TestCase):
    def exercise(self, before, after, exit_code=0):
        calls = []
        snapshots = iter([before, after])

        def call(kind, args, native):
            calls.append((kind, args, native))
            if kind == 'execute' and args['code'] == 'USER_CODE':
                return {'exit_code': exit_code, 'timed_out': False, 'output': 'PDF created successfully'}
            if kind == 'execute':
                return {'exit_code': 0, 'timed_out': False, 'output': json.dumps(next(snapshots))}
            return {'attachment_id': 'owned-pdf-id', 'mime': 'application/pdf', 'name': args['path']}

        with (
            patch.object(tools.account, 'identity', return_value={'id': 'owner', 'session': 'own-session'}),
            patch.object(tools.account, 'requested_attachment_mime', return_value='application/pdf'),
            patch.object(tools, 'call', side_effect=call),
        ):
            result = tools.execute({'language': 'python', 'code': 'USER_CODE'}, 'own-native')
        return result, calls

    def test_new_pdf_is_exported_and_attachment_returned(self):
        result, calls = self.exercise({'old.pdf': [10, 1]}, {'old.pdf': [10, 1], 'new.pdf': [20, 2]})
        self.assertEqual(result['files'][0]['attachment_id'], 'owned-pdf-id')
        self.assertEqual([args['path'] for kind, args, native in calls if kind == 'file'], ['new.pdf'])
        self.assertTrue(all(native == 'own-native' for kind, args, native in calls))

    def test_repaired_file_overwriting_partial_pdf_is_exported(self):
        result, calls = self.exercise({'comparison.pdf': [0, 1]}, {'comparison.pdf': [2000, 2]})
        self.assertEqual(result['files'][0]['name'], 'comparison.pdf')

    def test_failed_execution_does_not_export_partial_file(self):
        result, calls = self.exercise({}, {'partial.pdf': [0, 2]}, exit_code=1)
        self.assertNotIn('files', result)
        self.assertFalse(any(kind == 'file' for kind, args, native in calls))

    def test_success_without_changed_pdf_never_reuses_an_old_file(self):
        result, calls = self.exercise({'old.pdf': [10, 1]}, {'old.pdf': [10, 1]})
        self.assertNotIn('files', result)
        self.assertFalse(any(kind == 'file' for kind, args, native in calls))

    def test_non_pdf_execution_keeps_regular_behavior(self):
        with (
            patch.object(tools.account, 'identity', return_value={'id': 'owner'}),
            patch.object(tools.account, 'requested_attachment_mime', return_value=None),
            patch.object(tools, 'call', return_value={'exit_code': 0, 'output': '42'}) as call,
        ):
            result = tools.execute({'language': 'python', 'code': 'print(42)'}, 'native')
        self.assertEqual(result['output'], '42')
        call.assert_called_once()


if __name__ == '__main__':
    unittest.main()
