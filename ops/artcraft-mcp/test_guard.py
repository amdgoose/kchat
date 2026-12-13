import importlib.util, json, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')
spec = importlib.util.spec_from_file_location('candidate_guard', ROOT / 'craft_tools.py')
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
SCHEMAS = {
    app: {t['name']: t['inputSchema'] for t in info['tools']}
    for app, info in json.loads((ROOT / 'prefix/tool-schemas.json').read_text()).items()
}


class GuardTests(unittest.TestCase):
    def test_verified_app_operations_pass_real_schema_validation(self):
        smoke = json.loads((ROOT / 'smoke-results.json').read_text())
        with patch.object(guard, 'schemas', return_value=SCHEMAS):
            for app, row in smoke.items():
                self.assertEqual(row['status'], 'PASS')
                for call in row['calls']:
                    with self.subTest(app=app, tool=call['tool']):
                        guard.validate(
                            guard.PREFIX + 'craft_call_tool',
                            {'app': app, 'tool': call['tool'], 'arguments': call['arguments']},
                        )

    def test_unknown_apps_wrong_envelopes_and_window_actions_are_rejected(self):
        with patch.object(guard, 'schemas', return_value=SCHEMAS):
            for payload in [
                {'app': 'fake', 'tool': 'save'},
                {'app': 'gridcraft', 'tool': 'set_cell', 'cell': 'A1'},
                {'app': 'photocraft', 'tool': 'ui_pointer', 'arguments': {}},
                {'app': 'figcraft', 'tool': 'screenshot', 'arguments': {}},
            ]:
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    guard.validate(guard.PREFIX + 'craft_call_tool', payload)

    def test_existing_word_and_deck_tools_remain_available(self):
        with patch.object(guard, 'schemas', return_value=SCHEMAS):
            guard.validate(
                guard.PREFIX + 'craft_call_tool',
                {'app': 'wordcraft', 'tool': 'type_text', 'arguments': {'text': 'Existant', 'paragraphs': True}},
            )
            guard.validate(
                guard.PREFIX + 'craft_call_tool',
                {'app': 'deckcraft', 'tool': 'add_slide', 'arguments': {'layout': 'title', 'title': 'Existant'}},
            )


if __name__ == '__main__':
    unittest.main()
