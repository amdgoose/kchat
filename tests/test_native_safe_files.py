import os
from pathlib import Path
import tempfile
import unittest
from windows_worker.safe_files import read_project, append_project, write_new_source


class SafeFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        self.secret = self.root / 'broker-secret'
        self.secret.write_bytes(b'not-for-artifacts')

    def test_read_regular_file_but_refuse_outside_open_handle(self):
        path = self.project / 'app.dat'
        path.write_bytes(b'public')
        with read_project(path, self.project) as source:
            self.assertEqual(source.read(), b'public')
        with append_project(path, self.project) as output:
            output.write(b' log')
        self.assertEqual(path.read_bytes(), b'public log')
        with self.assertRaises(ValueError):
            with read_project(self.secret, self.project):
                self.fail('outside handle accepted')

    def test_hardlink_cannot_deliver_a_broker_file(self):
        path = self.project / 'asset.dat'
        os.link(self.secret, path)
        with self.assertRaises(ValueError):
            with read_project(path, self.project):
                self.fail('secret hardlink accepted')

    def test_retry_cannot_truncate_a_link_to_a_broker_file(self):
        path = self.project / 'main.cpp'
        os.link(self.secret, path)
        with self.assertRaises(ValueError):
            write_new_source(path, self.project, 'source replacement')
        self.assertEqual(self.secret.read_bytes(), b'not-for-artifacts')

    def test_exclusive_source_writes_preserve_utf8_lf_and_existing_revision(self):
        path = self.project / 'main.cpp'
        text = '// éàç\nint main() {}\n'
        write_new_source(path, self.project, text)
        write_new_source(path, self.project, text)
        self.assertEqual(path.read_bytes(), text.encode('utf-8'))
        with self.assertRaises(ValueError):
            write_new_source(path, self.project, 'changed')
        self.assertEqual(path.read_bytes(), text.encode('utf-8'))

    def test_appending_cannot_change_a_broker_file_outside_the_allowed_log_directory(self):
        with self.assertRaises(ValueError):
            with append_project(self.secret, self.project) as output:
                output.write(b'corruption')
        self.assertEqual(self.secret.read_bytes(), b'not-for-artifacts')
