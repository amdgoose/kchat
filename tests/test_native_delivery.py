"""Delivery tests use a synthetic ZIP, never claim to compile or launch Windows."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import zipfile

import native_delivery as delivery
from native_windows import Store
from native_windows_chat import render


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.store = Store(self.data)
        with self.db() as c:
            c.executescript('''
                CREATE TABLE users(id TEXT PRIMARY KEY);
                CREATE TABLE sessions(id TEXT PRIMARY KEY,owner TEXT,updated REAL);
                CREATE TABLE files(id TEXT PRIMARY KEY,owner TEXT,name TEXT,mime TEXT,size INTEGER,created REAL);
                CREATE TABLE library(id TEXT PRIMARY KEY,owner TEXT,parent TEXT,kind TEXT,name TEXT,file TEXT,status TEXT,created REAL);
                CREATE TABLE messages(id INTEGER PRIMARY KEY,session TEXT,role TEXT,content TEXT,files TEXT,created REAL);
                CREATE TABLE account_artifacts(id TEXT PRIMARY KEY,owner TEXT,session TEXT,created REAL);
                CREATE TABLE admin_deletions(owner TEXT PRIMARY KEY);
                INSERT INTO users VALUES ('owner');
                INSERT INTO users VALUES ('other');
                INSERT INTO sessions VALUES ('chat','owner',0);
            ''')
        p = self.store.create('owner', 'chat', 'counter', 'request', title='Mon compteur C#', profile='csharp-dotnet')
        self.pid = p['id']
        self.bid = 'b' * 32
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w') as z:
            z.writestr('app/app.exe', b'synthetic delivery fixture')
        self.raw = raw.getvalue()
        self.store.artifact_path(self.bid).write_bytes(self.raw)
        with self.store.db() as c:
            c.execute(
                '''INSERT INTO builds(id,project,revision,state,phase,created,updated,artifact_sha256,artifact_size)
                VALUES (?,?,1,'succeeded','ready',?,?,?,?)''',
                (self.bid, self.pid, time.time(), time.time(), hashlib.sha256(self.raw).hexdigest(), len(self.raw)),
            )

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.data / 'accounts.sqlite3', timeout=30)
        c.execute('PRAGMA foreign_keys=ON')
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def publish(self, **kw):
        return delivery.publish(self.data, 'owner', self.pid, self.bid, check_quota=lambda *args: None, **kw)

    def test_copy_library_and_real_chat_attachment(self):
        f = self.publish(notify=True)
        self.assertEqual((self.data / 'files' / f['id']).read_bytes(), self.raw)
        self.assertTrue((self.data / 'files' / (f['id'] + '.txt')).is_file())
        with self.db() as c:
            node = c.execute('SELECT owner,name,status,parent FROM library WHERE id=?', (f['node'],)).fetchone()
            self.assertEqual(node[:3], ('owner', f['name'], 'application'))
            self.assertEqual(
                c.execute('SELECT name FROM library WHERE id=?', (node[3],)).fetchone()[0], 'Applications Windows'
            )
            message = c.execute('SELECT content,files FROM messages').fetchone()
            self.assertIn('https://kchat.toure.pro/api/files/' + f['id'], message[0])
            self.assertEqual(json.loads(message[1])[0]['id'], f['id'])

    def test_parallel_retries_create_only_one_file_and_notification(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.publish(notify=True), range(4)))
        self.assertEqual(len({f['id'] for f in results}), 1)
        with self.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM files').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT count(*) FROM messages').fetchone()[0], 1)

    def test_other_owner_cannot_publish_even_with_known_ids(self):
        with self.assertRaises(LookupError):
            delivery.publish(self.data, 'other', self.pid, self.bid)
        with self.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM files').fetchone()[0], 0)

    def test_retract_only_failed_bound_delivery_and_preserve_build_archive(self):
        f = self.publish(notify=True)
        with self.assertRaises(ValueError):
            delivery.retract_failed(self.data, 'owner', self.pid, self.bid)
        other = 'f' * 48
        (self.data / 'files' / other).write_bytes(b'unrelated user file')
        with self.db() as c:
            c.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (other, 'other', 'unrelated.bin', 'application/octet-stream', 19, time.time()),
            )
        digest = hashlib.sha256(self.raw).hexdigest()
        with self.store.db() as c:
            c.execute("UPDATE builds SET state='failed' WHERE id=?", (self.bid,))
            c.execute(
                'INSERT INTO native_validation_failures VALUES (?,?,?,?,?)',
                (self.bid, 'owner', digest, '{}', time.time()),
            )
        result = delivery.retract_failed(self.data, 'owner', self.pid, self.bid)
        self.assertEqual(result['file'], f['id'])
        self.assertIsNone(delivery.retract_failed(self.data, 'owner', self.pid, self.bid))
        self.assertFalse((self.data / 'files' / f['id']).exists())
        self.assertTrue(self.store.artifact_path(self.bid).exists())
        self.assertEqual((self.data / 'files' / other).read_bytes(), b'unrelated user file')
        with self.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM files WHERE owner=?', ('owner',)).fetchone()[0], 0)
            message = c.execute('SELECT content,files FROM messages').fetchone()
            self.assertIn('Livrable retiré', message[0])
            self.assertEqual(json.loads(message[1]), [])

    def test_quota_failure_does_not_delete_the_build(self):
        def reject(*args):
            raise ValueError('quota')

        with self.assertRaisesRegex(ValueError, 'quota'):
            delivery.publish(self.data, 'owner', self.pid, self.bid, check_quota=reject)
        self.assertEqual(self.store.download('owner', self.pid, self.bid).read_bytes(), self.raw)
        with self.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM files').fetchone()[0], 0)

    def test_corrupt_archive_copy_rolls_back_everything(self):
        self.store.artifact_path(self.bid).write_bytes(b'X' * len(self.raw))
        with self.assertRaisesRegex(ValueError, 'Empreinte'):
            self.publish(notify=True)
        self.assertEqual(list((self.data / 'files').iterdir()), [])
        with self.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM library').fetchone()[0], 0)

    def test_library_removal_keeps_native_project_archive(self):
        f = self.publish()
        with self.db() as c:
            c.execute('DELETE FROM library WHERE id=?', (f['node'],))
            c.execute('DELETE FROM files WHERE id=?', (f['id'],))
        (self.data / 'files' / f['id']).unlink()
        new = self.publish()
        self.assertNotEqual(f['id'], new['id'])
        self.assertEqual(self.store.download('owner', self.pid, self.bid).read_bytes(), self.raw)

    def test_download_request_is_resolved_only_for_this_conversation(self):
        self.assertEqual(
            delivery.download_command(self.data, 'owner', 'chat', "donnes moi le lien pour télécharger l'application"),
            {'action': 'status', 'project': self.pid},
        )
        self.assertIsNone(delivery.download_command(self.data, 'other', 'chat', "lien télécharger application"))
        self.assertIsNone(delivery.download_command(self.data, 'owner', 'other-chat', "lien télécharger application"))
        self.assertIsNone(
            delivery.download_command(
                self.data, 'owner', 'chat', "modifie l'application puis donne le lien de téléchargement"
            )
        )

    def test_failed_build_is_never_published(self):
        with self.store.db() as c:
            c.execute("UPDATE builds SET state='failed' WHERE id=?", (self.bid,))
        with self.assertRaises(LookupError):
            self.publish()

    def test_status_render_uses_canonical_absolute_origin(self):
        p = self.store.status('owner', self.pid)
        answer = render(p)
        self.assertIn('(https://kchat.toure.pro/api/native-projects/', answer)
        self.assertNotIn('api.kchat.toure.pro', answer)


if __name__ == '__main__':
    unittest.main()
