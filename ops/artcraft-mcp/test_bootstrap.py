import importlib.util, json, tempfile, unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('craft_bootstrap', '/opt/craft/bootstrap.py')
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class BootstrapTests(unittest.TestCase):
    def test_restored_two_app_registry_gains_all_apps_without_erasing_user_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / 'config.yaml').write_text(
                'model: {default: existing-model}\nmcp_servers: {custom: {command: /custom/tool}}\n'
            )
            registry = home / 'craft-mcp'
            registry.mkdir()
            (registry / 'apps.json').write_text(
                json.dumps(
                    {
                        'version': 1,
                        'apps': [
                            {'id': 'wordcraft', 'command': '/opt/craft/wordcraft/bin/wordcraft-cli', 'args': ['mcp']},
                            {'id': 'deckcraft', 'command': '/opt/craft/deckcraft/bin/deckcraft-cli', 'args': ['mcp']},
                            {'id': 'custom-app', 'command': '/custom/app'},
                        ],
                    }
                )
            )
            skill = home / 'skills/craft/deckcraft/SKILL.md'
            skill.parent.mkdir(parents=True)
            skill.write_text('User-maintained guide')
            bootstrap.provision(home)
            once = (registry / 'apps.json').read_bytes()
            bootstrap.provision(home)
            self.assertEqual(once, (registry / 'apps.json').read_bytes())
            apps = json.loads(once)['apps']
            self.assertEqual(len(apps), 18)
            self.assertEqual(len({a['id'] for a in apps}), 18)
            self.assertEqual(next(a for a in apps if a['id'] == 'custom-app')['command'], '/custom/app')
            self.assertEqual(skill.read_text(), 'User-maintained guide')
            import yaml

            cfg = yaml.safe_load((home / 'config.yaml').read_text())
            self.assertEqual(cfg['model']['default'], 'existing-model')
            self.assertIn('custom', cfg['mcp_servers'])
            self.assertIn('kchat-craft', cfg['mcp_servers'])
            self.assertEqual((registry / 'apps.json').stat().st_mode & 0o777, 0o600)

    def test_custom_override_of_a_managed_app_is_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / 'config.yaml').write_text('{}')
            registry = home / 'craft-mcp'
            registry.mkdir()
            (registry / 'apps.json').write_text(
                json.dumps({'version': 1, 'apps': [{'id': 'gridcraft', 'command': '/custom/grid'}]})
            )
            bootstrap.provision(home)
            apps = json.loads((registry / 'apps.json').read_text())['apps']
            self.assertEqual(len(apps), 17)
            self.assertEqual(next(a for a in apps if a['id'] == 'gridcraft')['command'], '/custom/grid')


if __name__ == '__main__':
    unittest.main()
