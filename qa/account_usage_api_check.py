import hashlib, os, secrets, sqlite3, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

# Import the candidate against disposable data, never production account storage.
_boot = tempfile.TemporaryDirectory()
os.environ['KCHAT_DATA'] = _boot.name
import app
from fastapi.testclient import TestClient
import account_usage


class UsageApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        r = Path(self.temp.name)
        self.path = r / 'accounts.sqlite3'
        self.home = r / 'home'
        self.home.mkdir()
        with sqlite3.connect(self.path) as c:
            c.executescript('''CREATE TABLE users(id TEXT PRIMARY KEY);INSERT INTO users VALUES ('A'),('B');
    CREATE TABLE logins(token TEXT PRIMARY KEY,owner TEXT,expires REAL);CREATE TABLE kchat_disabled_accounts(owner TEXT);CREATE TABLE admin_deletions(owner TEXT);
    CREATE TABLE sessions(native TEXT,owner TEXT);INSERT INTO sessions VALUES ('native-A','A'),('native-B','B');
    CREATE TABLE agent_runs(native TEXT,owner TEXT);''')
            self.token = secrets.token_hex(32)
            c.execute(
                'INSERT INTO logins VALUES (?,?,?)',
                (hashlib.sha256(self.token.encode()).hexdigest(), 'A', time.time() + 300),
            )
        with sqlite3.connect(self.home / 'state.db') as c:
            c.executescript('''CREATE TABLE sessions(id TEXT,parent_session_id TEXT,input_tokens INTEGER,output_tokens INTEGER,started_at REAL);
    INSERT INTO sessions VALUES ('native-A',NULL,1000,200,123),('native-B',NULL,9000000,2000000,123);
    CREATE TABLE session_model_usage(session_id TEXT,task TEXT,input_tokens INTEGER,output_tokens INTEGER);''')
        account_usage.init(self.path)
        self.patches = [patch.object(app, 'DB', self.path), patch.object(app, 'HOME', self.home)]
        for p in self.patches:
            p.start()
        self.client = TestClient(app.app)

    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def test_unauthenticated_usage_is_not_exposed(self):
        self.assertEqual(self.client.get('/api/usage').status_code, 401)

    def test_owner_query_cannot_select_another_accounts_total(self):
        self.client.cookies.set('kchat_session', self.token)
        response = self.client.get('/api/usage?owner=B')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['total_tokens'], 1200)
        self.assertEqual(response.json()['scope'], 'account')
        self.assertNotIn('owner', response.json())
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_new_session_has_no_effect_on_the_existing_global_total(self):
        self.client.cookies.set('kchat_session', self.token)
        before = self.client.get('/api/usage').json()
        with sqlite3.connect(self.path) as c:
            c.execute("INSERT INTO sessions VALUES ('unused','A')")
        after = self.client.get('/api/usage').json()
        self.assertEqual(before['total_tokens'], after['total_tokens'])
        self.assertEqual(before['cloud_equivalent_usd'], after['cloud_equivalent_usd'])


if __name__ == '__main__':
    unittest.main()
