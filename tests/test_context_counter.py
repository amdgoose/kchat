import tempfile, unittest
from pathlib import Path
from agent.usage_anchor import capture_usage_anchor
from persistence_assembly import open_persistence, profile_scope
from persistence.conversation.messages import NewMessage
from persistence.conversation.sessions import NewSession
import context_usage


class CounterReplayTests(unittest.TestCase):
    def test_gateway_bookkeeping_does_not_invalidate_a_real_measurement(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            question = {'role': 'user', 'content': 'Bonjour'}
            anchor = capture_usage_anchor(23215, 68, [question])
            with open_persistence(profile_scope(home=home)) as store:
                store.sessions.create(NewSession(session_id='native', source='api_server', model='test'))
                store.messages.append_batch(
                    'native',
                    [
                        NewMessage(**question),
                        NewMessage(role='assistant', content='Salut'),
                        NewMessage(role='session_meta', content='{"tools":[]}'),
                    ],
                )
                store.sessions.patch_model_config('native', {'_usage_anchor': anchor})
            value = context_usage.native_usage(home, 'native')
            self.assertEqual(value['context_used'], 23283)
            self.assertFalse(value['context_estimated'])

    def test_resumed_anchor_can_include_gateway_bookkeeping_in_its_priced_prefix(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            messages = [
                {'role': 'user', 'content': 'Bonjour'},
                {'role': 'assistant', 'content': 'Salut'},
                {'role': 'session_meta', 'content': '{"tools":[]}'},
                {'role': 'user', 'content': 'Un autre poème'},
            ]
            with open_persistence(profile_scope(home=home)) as store:
                store.sessions.create(NewSession(session_id='native', source='api_server', model='test'))
                store.messages.append_batch(
                    'native',
                    [NewMessage(**row) for row in messages]
                    + [NewMessage(role='assistant', content='Un autre résultat')],
                )
                store.sessions.patch_model_config(
                    'native', {'_usage_anchor': capture_usage_anchor(25000, 70, messages)}
                )
            value = context_usage.native_usage(home, 'native')
            self.assertEqual(value['context_used'], 25070)
            self.assertFalse(value['context_estimated'])


if __name__ == '__main__':
    unittest.main()
