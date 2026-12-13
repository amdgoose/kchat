import hashlib, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import account_tools as account
import document_media as media


class DocumentImageReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'files').mkdir()
        self.override = patch.object(account, 'DATA', self.root)
        self.override.start()
        self.identity = 'a' * 48
        self.foreign = 'b' * 48
        self.user = {'id': 'owner', 'session': 'session'}
        with account.db() as c:
            c.executescript(
                'CREATE TABLE files(id TEXT PRIMARY KEY,owner TEXT,name TEXT,mime TEXT,size INTEGER,created REAL); CREATE TABLE library(id TEXT,owner TEXT,file TEXT);'
            )
            for identity, owner in ((self.identity, 'owner'), (self.foreign, 'other')):
                path = self.root / 'files' / identity
                Image.new('RGB', (32, 40), 'blue').save(path, format='PNG')
                c.execute(
                    'INSERT INTO files VALUES (?,?,?,?,?,?)',
                    (identity, owner, 'portrait.png', 'image/png', path.stat().st_size, time.time()),
                )

    def tearDown(self):
        self.override.stop()
        self.tmp.cleanup()

    def test_extension_alias_keeps_exact_original_file_and_pixels(self):
        plain = media.asset(self.user, self.identity)
        for suffix in ('.png', '.PNG'):
            resolved = media.asset(self.user, self.identity + suffix)
            self.assertEqual(resolved['file'], self.identity)
            self.assertEqual(resolved['data'], plain['data'])
            self.assertEqual(
                resolved['source_sha256'],
                hashlib.sha256((self.root / 'files' / self.identity).read_bytes()).hexdigest(),
            )

    def test_alias_never_crosses_account_boundary_or_guesses_latest(self):
        for reference in (
            self.foreign + '.png',
            'c' * 48 + '.png',
            '../' + self.identity + '.png',
            self.identity + '.png/extra',
        ):
            with self.assertRaises(ValueError, msg=reference):
                media.asset(self.user, reference)

    def test_extension_must_match_the_existing_mime_type(self):
        with self.assertRaises(ValueError):
            media.asset(self.user, self.identity + '.jpeg')


if __name__ == '__main__':
    unittest.main()
