import unittest
from workspace_arguments import normalize


class WorkspaceArguments(unittest.TestCase):
    def test_path_and_file_alias_export_same_exact_path(self):
        for name in ('path', 'file'):
            args = {'action': 'export', name: '/workspace/game-windows-x86_64.zip'}
            self.assertEqual(normalize(args), {'action': 'export', 'path': '/workspace/game-windows-x86_64.zip'})
            self.assertIn(name, args)  # Caller input never mutated.

    def test_missing_and_conflicting_paths_are_explicit(self):
        for args in (
            {'action': 'export'},
            {'action': 'export', 'path': ' '},
            {'action': 'export', 'path': 'a.zip', 'file': 'b.zip'},
        ):
            with self.assertRaises(ValueError):
                normalize(args)

    def test_import_keeps_owner_attachment_identifier(self):
        args = {'action': 'import', 'file': 'account-attachment-id', 'path': 'input.pdf'}
        self.assertEqual(normalize(args), args)

    def test_no_path_rewrite_or_security_bypass(self):
        # Worker safe_path remains the authority: normalization must not strip
        # a forbidden prefix or traversal into a permissible account filename.
        for path in ('/etc/passwd', '../other-account/file.zip', 'dir/file.zip'):
            self.assertEqual(normalize({'action': 'export', 'file': path})['path'], path)


if __name__ == '__main__':
    unittest.main()
