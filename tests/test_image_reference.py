"""Portrait references remain original, owned and scoped to the conversation."""

import importlib.util
import json
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from unittest.mock import patch
import test_features as fixtures
import app as a
import account_tools as account
import image_references as references

spec = importlib.util.spec_from_file_location(
    'portrait_account_plugin', Path('/home/arnaud/HERMES/.hermes-web/profiles/kchat/plugins/kchat_account/__init__.py')
)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class ImageReferenceTests(unittest.TestCase):
    setUp = fixtures.FeatureTests.setUp

    def seed(self):
        sid = secrets.token_hex(16)
        native = 'native-' + sid
        original = secrets.token_hex(24)
        generated = secrets.token_hex(24)
        (a.DATA / 'files' / original).write_bytes(b'original webcam photo')
        (a.DATA / 'files' / generated).write_bytes(b'generated replacement')
        with account.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'Portrait QA', time.time()),
            )
            for fid in (original, generated):
                db.execute(
                    'INSERT INTO files VALUES (?,?,?,?,?,?)',
                    (fid, self.owner, fid + '.png', 'image/png', 20, time.time()),
                )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (
                    sid,
                    'user',
                    'Retouch this photo',
                    json.dumps([{'id': original, 'mime': 'image/png'}]),
                    time.time() - 10,
                ),
            )
            db.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)', (generated, self.owner, sid, time.time()))
        return sid, native, original, generated

    def test_identity_uses_original_upload_after_generated_replacement(self):
        sid, native, original, generated = self.seed()
        user = account.identity(native)
        self.assertEqual(account.file_for(user, 'latest_image')['id'], generated)
        self.assertEqual(account.file_for(user, 'latest_uploaded_image')['id'], original)
        observed = []
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            output = folder / 'result.png'
            output.write_bytes(b'new rendered photo')

            def generate_image(args, session_id=None, **kw):
                with references.sqlite3.connect(references.REFERENCE_DB) as db:
                    source = Path(db.execute('SELECT path FROM images WHERE session=?', (session_id,)).fetchone()[0])
                observed.append((args, source.read_bytes()))
                return json.dumps({'success': True, 'file_path': str(output)})

            with (
                patch.object(references, 'REFERENCE_DB', folder / 'refs.db'),
                patch.object(references, 'REFERENCE_DIR', folder / 'refs'),
                patch.object(account, 'MEDIA_ROOTS', [folder]),
            ):
                result = json.loads(
                    plugin.media_handler(generate_image)(
                        {'prompt': 'Change clothing and lighting only', 'edit_previous': False, 'use_identity': True},
                        session_id=native,
                    )
                )
        self.assertTrue(result['success'])
        self.assertEqual(observed[0][1], (a.DATA / 'files' / original).read_bytes())
        self.assertTrue(observed[0][0]['edit_previous'])
        self.assertFalse(observed[0][0]['use_identity'])

    def test_foreign_reference_is_rejected_before_rendering(self):
        sid, native, original, generated = self.seed()
        other = secrets.token_hex(16)
        with account.db() as db:
            db.execute('UPDATE files SET owner=? WHERE id=?', (other, original))
        called = []

        def generate_image(*args, **kwargs):
            called.append(True)
            return '{}'

        for key in (original, 'latest_uploaded_image'):
            result = json.loads(
                plugin.media_handler(generate_image)(
                    {'prompt': 'Portrait', 'edit_previous': True, 'reference_file': key}, session_id=native
                )
            )
            self.assertFalse(result['success'])
        self.assertEqual(called, [])

    def test_professional_portrait_discards_invented_face_description(self):
        sid, native, original, generated = self.seed()
        observed = []
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            output = folder / 'result.png'
            output.write_bytes(b'portrait')

            def generate_image(args, session_id=None, **kw):
                with references.sqlite3.connect(references.REFERENCE_DB) as db:
                    source = Path(db.execute('SELECT path FROM images WHERE session=?', (session_id,)).fetchone()[0])
                observed.append((args, source.read_bytes()))
                return json.dumps({'success': True, 'file_path': str(output)})

            with (
                patch.object(references, 'REFERENCE_DB', folder / 'refs.db'),
                patch.object(references, 'REFERENCE_DIR', folder / 'refs'),
                patch.object(account, 'MEDIA_ROOTS', [folder]),
            ):
                result = json.loads(
                    plugin.media_handler(generate_image)(
                        {
                            'prompt': 'Invent blue eyes and a gray beard',
                            'edit_previous': False,
                            'portrait_style': 'professional',
                            'portrait_clothing': 'dark_suit',
                            'portrait_background': 'office',
                        },
                        session_id=native,
                    )
                )
        self.assertTrue(result['success'])
        self.assertEqual(observed[0][1], (a.DATA / 'files' / original).read_bytes())
        self.assertNotIn('blue eyes', observed[0][0]['prompt'])
        self.assertNotIn('gray beard', observed[0][0]['prompt'])
        self.assertIn('dark suit', observed[0][0]['prompt'])
        self.assertIn('office background', observed[0][0]['prompt'])
        self.assertTrue(observed[0][0]['edit_previous'])

    def test_invalid_portrait_options_fail_before_rendering(self):
        sid, native, original, generated = self.seed()
        called = []

        def generate_image(*args, **kwargs):
            called.append(True)
            return '{}'

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with (
                patch.object(references, 'REFERENCE_DB', folder / 'refs.db'),
                patch.object(references, 'REFERENCE_DIR', folder / 'refs'),
            ):
                result = json.loads(
                    plugin.media_handler(generate_image)(
                        {'prompt': 'Portrait', 'portrait_style': 'professional', 'portrait_clothing': 'invented'},
                        session_id=native,
                    )
                )
        self.assertFalse(result['success'])
        self.assertEqual(called, [])


if __name__ == '__main__':
    unittest.main()
