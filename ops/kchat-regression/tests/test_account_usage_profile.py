import concurrent.futures, json, sqlite3, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
import account_usage as u


class AccountUsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        r = Path(self.temp.name)
        self.a = SimpleNamespace(DB=r / 'accounts.sqlite3', HOME=r / 'home', DATA=r)
        self.a.HOME.mkdir()
        with sqlite3.connect(self.a.DB) as c:
            c.executescript('''CREATE TABLE users(id TEXT PRIMARY KEY); INSERT INTO users VALUES ('A'),('B'),('C');
    CREATE TABLE sessions(native TEXT,owner TEXT);CREATE TABLE agent_runs(native TEXT,owner TEXT);
    CREATE TABLE document_jobs(id TEXT,owner TEXT,report TEXT,created REAL);
    CREATE TABLE application_jobs(id TEXT,owner TEXT,report TEXT,created REAL);''')
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.executescript('''CREATE TABLE sessions(id TEXT PRIMARY KEY,parent_session_id TEXT,input_tokens INTEGER,output_tokens INTEGER,started_at REAL);
    CREATE TABLE session_model_usage(session_id TEXT,task TEXT,input_tokens INTEGER,output_tokens INTEGER);''')
        u.init(self.a.DB)

    def tearDown(self):
        self.temp.cleanup()

    def native(self, native, owner, incoming, outgoing, parent=None):
        with sqlite3.connect(self.a.DB) as c:
            c.execute('INSERT INTO sessions VALUES (?,?)', (native, owner))
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute('INSERT INTO sessions VALUES (?,?,?,?,?)', (native, parent, incoming, outgoing, 123.0))
            c.execute('INSERT INTO session_model_usage VALUES (?,?,?,?)', (native, '', incoming, outgoing))

    def aux(self, native, task, incoming, outgoing):
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute('INSERT INTO session_model_usage VALUES (?,?,?,?)', (native, task, incoming, outgoing))

    def test_account_total_sums_conversations_and_auxiliary_calls_once(self):
        self.native('first', 'A', 100, 20)
        self.native('second', 'A', 30, 5)
        self.native('foreign', 'B', 9000, 9000)
        self.aux('first', 'title_generation', 10, 2)
        value = u.snapshot(self.a, 'A')
        self.assertEqual((value['input_tokens'], value['output_tokens'], value['total_tokens']), (140, 27, 167))
        self.assertEqual(value['cloud_equivalent_usd'], round((140 * 0.248 + 27 * 1.485) / 1e6, 8))
        self.assertEqual(value, u.snapshot(self.a, 'A') | {'observed': value['observed']})

    def test_new_conversation_does_not_reset_existing_total(self):
        self.native('first', 'A', 100, 20)
        u.snapshot(self.a, 'A')
        self.native('next', 'A', 20, 4)
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 144)

    def test_usage_is_retained_after_conversation_and_native_history_deletion(self):
        self.native('first', 'A', 100, 20)
        u.snapshot(self.a, 'A')
        with sqlite3.connect(self.a.DB) as c:
            c.execute("DELETE FROM sessions WHERE owner='A'")
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute('DELETE FROM sessions')
            c.execute('DELETE FROM session_model_usage')
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 120)

    def test_compression_rotation_keeps_parent_and_new_child_without_replaying_old_tokens(self):
        self.native('parent', 'A', 100, 20)
        u.snapshot(self.a, 'A')
        with sqlite3.connect(self.a.DB) as c:
            c.execute("UPDATE sessions SET native='child' WHERE owner='A'")
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute("INSERT INTO sessions VALUES ('child','parent',30,5,130)")
            c.execute("INSERT INTO session_model_usage VALUES ('child','',30,5)")
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 155)

    def test_cross_account_child_and_descendant_are_not_counted_for_parent_owner(self):
        self.native('parent', 'A', 100, 20)
        self.native('foreign', 'B', 800, 100, parent='parent')
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute("INSERT INTO sessions VALUES ('foreign-child','foreign',40,4,130)")
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 120)
        self.assertEqual(u.snapshot(self.a, 'B')['total_tokens'], 944)

    def test_ambiguous_unbound_ancestor_is_not_charged_to_either_user(self):
        self.native('left', 'A', 10, 1, parent='shared')
        self.native('right', 'B', 20, 2, parent='shared')
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute("INSERT INTO sessions VALUES ('shared',NULL,900,90,100)")
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 11)
        self.assertEqual(u.snapshot(self.a, 'B')['total_tokens'], 22)

    def test_voice_task_already_in_session_counters_is_not_added_twice(self):
        self.native('voice', 'A', 100, 20)
        self.aux('voice', 'voice_chat', 30, 5)
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute("UPDATE sessions SET input_tokens=130,output_tokens=25 WHERE id='voice'")
        self.aux('voice', 'title_generation', 10, 2)
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 167)

    def test_legacy_absolute_counter_residual_and_auxiliary_usage_are_both_kept(self):
        self.native('legacy', 'A', 100, 20)
        self.aux('legacy', 'title_generation', 10, 2)
        with sqlite3.connect(self.a.HOME / 'state.db') as c:
            c.execute("UPDATE sessions SET input_tokens=500,output_tokens=80 WHERE id='legacy'")
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 592)

    def test_document_model_calls_are_counted_once_including_failed_jobs(self):
        self.native('chat', 'A', 100, 20)
        calls = {
            'model_calls': [
                {'tokens': {'prompt_tokens': 10, 'completion_tokens': 2}},
                {'tokens': {'input_tokens': 15, 'output_tokens': 3}},
            ]
        }
        with sqlite3.connect(self.a.DB) as c:
            c.execute('INSERT INTO document_jobs VALUES (?,?,?,?)', ('doc', 'A', json.dumps(calls), 125))
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 150)
        self.assertEqual(u.snapshot(self.a, 'A')['total_tokens'], 150)

    def test_unavailable_native_store_does_not_reset_account_to_zero(self):
        self.native('chat', 'A', 100, 20)
        u.snapshot(self.a, 'A')
        (self.a.HOME / 'state.db').rename(self.a.HOME / 'offline.db')
        value = u.snapshot(self.a, 'A')
        self.assertEqual(value['total_tokens'], 120)
        self.assertTrue(value['stale'])
        self.assertIsNone(u.snapshot(self.a, 'C')['total_tokens'])

    def test_concurrent_refreshes_do_not_double_account(self):
        self.native('chat', 'A', 100, 20)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            values = list(pool.map(lambda _: u.snapshot(self.a, 'A'), range(8)))
        self.assertEqual({v['total_tokens'] for v in values}, {120})

    def test_deleting_an_account_erases_its_usage_but_not_another_accounts(self):
        self.native('first', 'A', 100, 20)
        self.native('foreign', 'B', 30, 4)
        u.snapshot(self.a, 'A')
        u.snapshot(self.a, 'B')
        with u.database(self.a.DB) as c:
            c.execute("DELETE FROM users WHERE id='A'")
            self.assertEqual(c.execute("SELECT count(*) FROM account_usage_sources WHERE owner='A'").fetchone()[0], 0)
        self.assertEqual(u.snapshot(self.a, 'B')['total_tokens'], 34)

    def test_invalid_counters_cannot_inflate_the_estimate(self):
        self.assertEqual(
            u._report_usage(
                json.dumps(
                    {
                        'model_calls': [
                            {'tokens': {'input_tokens': True, 'output_tokens': -1}},
                            {'tokens': {'prompt_tokens': 1e30, 'completion_tokens': 5}},
                        ]
                    }
                )
            ),
            (0, 5),
        )


if __name__ == '__main__':
    unittest.main()
