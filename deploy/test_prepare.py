import ast
import importlib.util
from pathlib import Path
import tempfile
import tomllib
import unittest

spec = importlib.util.spec_from_file_location('prepare', Path(__file__).with_name('prepare.py'))
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class PrepareTests(unittest.TestCase):
    def config(self):
        with Path(__file__).with_name('deployment.example.toml').open('rb') as f:
            return tomllib.load(f)

    def test_alternate_server_has_no_old_paths_and_compiles(self):
        c = self.config()
        c.update(
            root='/opt/tenantchat',
            hermes_home='/srv/hermes-private',
            hermes_repo='/srv/hermes-code',
            python='/opt/venv/bin/python',
            admin_user='new-admin',
            web_port=19120,
            tools_port=19121,
        )
        with tempfile.TemporaryDirectory() as d:
            target = prepare.prepare(c, Path(d) / 'bundle')
            for p in (target / 'app').rglob('*.py'):
                text = p.read_text(encoding='utf-8')
                ast.parse(text, filename=str(p))
                self.assertNotIn('/home/arnaud', text, str(p))
                self.assertNotIn('toure.pro', text, str(p))
            admin = (target / 'app/hermes_admin/dashboard/plugin_api.py').read_text()
            self.assertIn("session.user_id != 'new-admin'", admin)
            self.assertNotIn("'arnaud'", admin)
            self.assertIn('127.0.0.1:19120', admin)
            self.assertIn('/opt/tenantchat/mail.env', (target / 'app/app.py').read_text())
            self.assertTrue((target / 'app/integrations/media_context.py').is_file())
            self.assertIn('EMAILS = frozenset(())', (target / 'app/gpu_profiling.py').read_text())
            self.assertIn('--port 19121', (target / 'kchat-tools.service').read_text())
            self.assertIn('Content-Security-Policy', (target / 'nginx.conf').read_text())
            with self.assertRaises(ValueError):
                prepare.prepare(c, target)

    def test_rejects_unsafe_configuration(self):
        for key, value in [
            ('root', '/'),
            ('python', '/path with spaces/python'),
            ('admin_user', "x' or True"),
            ('chat_origin', 'http://unsafe.test'),
            ('image_url', 'http://10.0.0.1:8000/generate'),
            ('web_port', 80),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                prepare.validate({**self.config(), key: value})

    def test_profiling_allowlist_is_explicit_and_backward_compatible(self):
        c = self.config()
        c.pop('profiler_emails', None)
        self.assertEqual(prepare.validate(c)['profiler_emails'], [])
        c['profiler_emails'] = ['owner@example.invalid']
        rendered = prepare.render("EMAILS=frozenset(('original@example.invalid',))\n", c)
        self.assertIn("EMAILS=frozenset(('owner@example.invalid',))", rendered)
        self.assertNotIn('original@example.invalid', rendered)
        compact = prepare.render("    if session.user_id!='arnaud':\n", c)
        self.assertIn('session.user_id!=' + repr(c['admin_user']), compact)
        self.assertNotIn('arnaud', compact)
        for value in ['all', ['invalid'], ["x'@example.invalid"], ['a@example.invalid'] * 21]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                prepare.validate({**c, 'profiler_emails': value})


if __name__ == '__main__':
    unittest.main()
