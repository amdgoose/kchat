import json, secrets, time, unittest
from unittest.mock import patch
import test_features as fixtures
import app as a


class DeleteTests(unittest.TestCase):
    setUp = fixtures.FeatureTests.setUp
    post = fixtures.FeatureTests.post

    def session(self, owner=None):
        sid = secrets.token_hex(16)
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, owner or self.owner, 'native-' + sid, 'Delete test', time.time()),
            )
        return sid

    def upstream(self, status=200):
        outer = self
        outer.calls = []

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def delete(self, url, headers):
                outer.calls.append(url)
                return type('Response', (), {'status_code': status})()

        return Client

    def test_delete_history_sources_and_exclusive_files_keep_library_and_shared(self):
        sid = self.session()
        other = self.session()
        ids = [secrets.token_hex(24) for _ in range(3)]
        with a.db() as c:
            for fid in ids:
                c.execute('INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, self.owner, 'note.txt', 'text/plain', 4, 0))
                (a.DATA / 'files' / fid).write_text('text')
            c.execute(
                'INSERT INTO library VALUES (?,?,?,?,?,?,?,?)',
                ('lib-' + sid, self.owner, None, 'file', 'note.txt', ids[1], 'ready', 0),
            )
            c.execute('INSERT INTO session_documents VALUES (?,?)', (sid, json.dumps(['lib-' + sid])))
        mid = a.save_message(sid, 'assistant', 'Hello', [{'id': x} for x in ids])
        a.save_message(other, 'user', 'Keep shared', [{'id': ids[2]}])
        with a.db() as c:
            c.execute('INSERT INTO message_sources VALUES (?,?)', (mid, '[]'))
        with patch.object(a.httpx, 'AsyncClient', self.upstream()), patch.object(a, 'headers', return_value={}):
            self.assertEqual(self.post('/api/sessions/' + sid + '/delete', {}).status_code, 200)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0].endswith('native-' + sid))
        self.assertEqual(self.c.get('/api/sessions/' + sid).status_code, 404)
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT 1 FROM message_sources WHERE message=?', (mid,)).fetchone())
            self.assertIsNone(c.execute('SELECT 1 FROM session_documents WHERE session=?', (sid,)).fetchone())
            self.assertEqual(c.execute('SELECT count(*) FROM files WHERE owner=?', (self.owner,)).fetchone()[0], 2)
        self.assertFalse((a.DATA / 'files' / ids[0]).exists())
        self.assertTrue((a.DATA / 'files' / ids[1]).exists())
        self.assertTrue((a.DATA / 'files' / ids[2]).exists())

    def test_owner_running_and_delete_race_guards(self):
        sid = self.session()
        other = 'other-' + self.owner
        with a.db() as c:
            c.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (other, other + '@example.invalid', 'Other', 'Person', '', 0, 'unused', 0),
            )
        private = self.session(other)
        with patch.object(a.httpx, 'AsyncClient', self.upstream()), patch.object(a, 'headers', return_value={}):
            self.assertEqual(self.post('/api/sessions/' + private + '/delete', {}).status_code, 404)
            self.assertEqual(self.post('/api/sessions/not-owned/delete', {}).status_code, 404)
            self.assertEqual(self.calls, [])
            a.running[sid] = {'owner': self.owner}
            try:
                self.assertEqual(self.post('/api/sessions/' + sid + '/delete', {}).status_code, 409)
            finally:
                a.running.pop(sid)
            a.deleting.add(sid)
            try:
                self.assertEqual(self.post('/api/sessions/' + sid + '/delete', {}).status_code, 409)
                self.assertEqual(self.post('/api/sessions/' + sid + '/chat', {'text': 'Hello'}).status_code, 409)
            finally:
                a.deleting.discard(sid)
            self.assertEqual(self.calls, [])

    def test_upstream_failure_preserves_history_and_missing_native_allows_retry(self):
        sid = self.session()
        a.save_message(sid, 'user', 'Keep me', [])
        with patch.object(a.httpx, 'AsyncClient', self.upstream(503)), patch.object(a, 'headers', return_value={}):
            self.assertEqual(self.post('/api/sessions/' + sid + '/delete', {}).status_code, 503)
        self.assertNotIn(sid, a.deleting)
        self.assertEqual(self.c.get('/api/sessions/' + sid).json()['messages'][0]['content'], 'Keep me')
        with patch.object(a.httpx, 'AsyncClient', self.upstream(404)), patch.object(a, 'headers', return_value={}):
            self.assertEqual(self.post('/api/sessions/' + sid + '/delete', {}).status_code, 200)


if __name__ == '__main__':
    unittest.main()
