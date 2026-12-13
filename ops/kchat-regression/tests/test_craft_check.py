import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import checks


class CraftReadinessTests(unittest.TestCase):
    def probe(self, *, missing=False, broken=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            craft = root / 'craft-pilot'
            craft.mkdir()
            (root / 'tools-bridge.key').write_text('test-only-key')
            apps = [{'id': 'gridcraft'}, {'id': 'pdfcraft'}]
            (craft / 'apps-manifest.json').write_text(json.dumps({'apps': apps}))
            (craft / 'tool-schemas.json').write_text(
                json.dumps({a['id']: {'tools': [{'name': 'inspect_document'}]} for a in apps})
            )
            described = []

            def transport(request):
                payload = json.loads(request.content)
                self.assertEqual(payload['native'], 'qa-native')
                if payload['action'] == 'search':
                    value = {
                        'tools': [
                            {'name': 'mcp__kchat_craft__' + name, 'available': True}
                            for name in [
                                'craft_list_apps',
                                'craft_find_tools',
                                'craft_describe_tool',
                                'craft_call_tool',
                            ]
                        ]
                    }
                elif payload['name'].endswith('craft_list_apps'):
                    value = {'apps': apps[:1] if missing else apps}
                else:
                    self.assertTrue(payload['name'].endswith('craft_describe_tool'), 'Readiness must not mutate an app')
                    described.append(payload['args']['app'])
                    value = (
                        {'success': False, 'error': 'Child server unavailable'}
                        if broken
                        else {'name': 'inspect_document', 'inputSchema': {'type': 'object'}}
                    )
                return httpx.Response(200, json=value)

            client = httpx.Client
            with patch('httpx.Client', side_effect=lambda **kw: client(transport=httpx.MockTransport(transport), **kw)):
                result = checks.craft({'app': root / 'kchat', 'data': root}, 'qa-native')
            return result, described

    def test_each_installed_child_server_must_answer_before_passing(self):
        result, described = self.probe()
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(described, ['gridcraft', 'pdfcraft'])
        self.assertEqual(result['mutations'], 0)

    def test_missing_private_registration_fails(self):
        with self.assertRaisesRegex(RuntimeError, 'missing installed'):
            self.probe(missing=True)

    def test_a_closed_child_server_fails_instead_of_claiming_readiness(self):
        with self.assertRaisesRegex(RuntimeError, 'private broker failed'):
            self.probe(broken=True)


if __name__ == '__main__':
    unittest.main()
