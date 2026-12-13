"""Exercise the real sandbox export and publication at the 200 MB boundary."""

import base64, hashlib, json, subprocess, tempfile, unittest, zipfile, time
from pathlib import Path
from unittest.mock import patch
import test_features
import app as a
import account_tools as account
import sandbox_service as broker


class LargeDownloadTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def test_exact_limit_export_publish_and_over_limit_rejected(self):
        with tempfile.TemporaryDirectory() as workspace, tempfile.TemporaryDirectory() as sites:
            Path(workspace).chmod(0o755)
            path = Path(workspace) / 'app.zip'
            # ZIP_STORED keeps the archive exactly 200,000,000 bytes.
            with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_STORED) as z:
                with z.open('app', 'w') as stream:
                    remaining = 200_000_000 - 104
                    while remaining:
                        chunk = min(remaining, 1024 * 1024)
                        stream.write(b'0' * chunk)
                        remaining -= chunk
            self.assertEqual(path.stat().st_size, 200_000_000)

            def worker():
                code = "import sys,json;sys.path.insert(0,'/opt');import worker;print(json.dumps(worker.file_action({'action':'export','path':'app.zip'})))"
                return subprocess.run(
                    [
                        'docker',
                        'run',
                        '--rm',
                        '--network',
                        'none',
                        '--read-only',
                        '--memory',
                        '2g',
                        '--cap-drop',
                        'ALL',
                        '--security-opt',
                        'no-new-privileges',
                        '-v',
                        workspace + ':/workspace:ro',
                        '--entrypoint',
                        'python',
                        'kchat-private-tools:rea-v2',
                        '-c',
                        code,
                    ],
                    capture_output=True,
                    timeout=90,
                )

            run = worker()
            self.assertEqual(run.returncode, 0, run.stderr.decode()[-1000:])
            sid = a.secrets.token_hex(16)
            native = 'large-' + sid
            with a.db() as c:
                c.execute(
                    'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                    (sid, self.owner, native, 'Large QA', time.time()),
                )
            exported = broker.export(account.identity(native), json.loads(run.stdout))
            del run
            response = self.c.get('/api/files/' + exported['attachment_id'], headers={'Range': 'bytes=0-15'})
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.headers['content-range'], 'bytes 0-15/200000000')
            self.assertTrue(response.content.startswith(b'PK'))
            with patch.object(account, 'SITES', Path(sites)):
                published = account.site(
                    {'action': 'publish', 'files': [{'path': 'apps/app.zip', 'file_id': exported['attachment_id']}]},
                    native,
                )
                self.assertEqual(published['files'][0]['size'], 200_000_000)
                target = Path(sites) / 'person_test/apps/app.zip'
                self.assertEqual(
                    hashlib.file_digest(path.open('rb'), 'sha256').digest(),
                    hashlib.file_digest(target.open('rb'), 'sha256').digest(),
                )
                with path.open('ab') as stream:
                    stream.write(b'X')
                run = worker()
                self.assertNotEqual(run.returncode, 0)
                stored = account.file_for(account.identity(native), exported['attachment_id'])['path']
                with stored.open('ab') as stream:
                    stream.write(b'X')
                with self.assertRaisesRegex(ValueError, '200 Mo'):
                    account.site(
                        {'action': 'publish', 'files': [{'path': 'too-big.zip', 'file_id': exported['attachment_id']}]},
                        native,
                    )


if __name__ == '__main__':
    unittest.main()
