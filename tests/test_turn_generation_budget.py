import unittest
import turn_generation as g


class DefaultThinkingTests(unittest.TestCase):
    def test_native_low_is_default_including_general_and_source_turns(self):
        for name in ['qwen4-35b-a3b', 'Qwen/Qwen4-35B-A3B']:
            for profile in [None, 'precise']:
                options = g.default_model_options(profile, name)
                self.assertEqual(options, {'reasoning_effort': 'low', 'thinking_token_budget': 8192})
                self.assertNotIn('tool_choice', options)
                self.assertNotIn('max_tokens', options)

    def test_direct_mode_is_explicitly_off(self):
        self.assertEqual(g.default_model_options('direct', 'qwen4-35b-a3b'), {'reasoning_effort': 'none'})

    def test_unrelated_models_are_unchanged(self):
        for name in ['qwen3.6-35b-a3b', 'other', 'qwen4-other', None]:
            for profile in [None, 'precise', 'direct']:
                self.assertEqual(g.default_model_options(profile, name), {})

    def test_legacy_qwen36_budget_preserved(self):
        self.assertEqual(g.thinking_budget('precise', 'qwen3.6-35b-a3b'), 2048)
        for profile in [None, 'direct', 'precise']:
            self.assertIsNone(g.thinking_budget(profile, 'qwen4-35b-a3b'))


if __name__ == '__main__':
    unittest.main()
