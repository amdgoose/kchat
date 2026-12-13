import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import account_tools as account
import document_agent as agent


class DocumentRequestKeyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.override = patch.object(account, 'DATA', self.root)
        self.override.start()
        self.u = {'id': 'owner', 'session': 'session'}
        with account.db() as c:
            c.executescript(
                "CREATE TABLE sessions(id TEXT,owner TEXT);CREATE TABLE messages(id INTEGER PRIMARY KEY,session TEXT,role TEXT);INSERT INTO sessions VALUES ('session','owner');INSERT INTO messages VALUES (1,'session','user');"
            )

    def tearDown(self):
        self.override.stop()
        self.tmp.cleanup()

    def test_missing_key_is_stable_across_retries_and_argument_order(self):
        one = agent.request_key({'content': 'Hello', 'format': 'pdf'}, self.u)
        self.assertEqual(one, agent.request_key({'format': 'pdf', 'content': 'Hello'}, self.u))
        self.assertRegex(one, r'^auto-doc-[a-f0-9]{48}$')

    def test_changed_content_and_new_human_turn_get_distinct_keys(self):
        args = {'content': 'Hello', 'format': 'pdf'}
        one = agent.request_key(args, self.u)
        self.assertNotEqual(one, agent.request_key(dict(args, content='Changed'), self.u))
        with account.db() as c:
            c.execute("INSERT INTO messages VALUES (2,'session','user')")
        self.assertNotEqual(one, agent.request_key(args, self.u))

    def test_cannot_invent_a_turn_for_other_owner(self):
        with self.assertRaises(ValueError):
            agent.request_key({'content': 'Hello'}, {'id': 'other', 'session': 'session'})

    def test_explicit_keys_and_invalid_values_retain_their_contract(self):
        self.assertEqual(agent.request_key({'request_id': 'explicit-key'}, self.u), 'explicit-key')
        for key in ('', None, 1, 'bad/key'):
            with self.assertRaises(ValueError):
                agent.request_key({'request_id': key}, self.u)


if __name__ == '__main__':
    unittest.main()
