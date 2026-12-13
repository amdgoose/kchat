import json, sqlite3, tempfile, unittest
from pathlib import Path
from web_sources import append_sources


class SourceTests(unittest.TestCase):
    def test_only_successful_pages_from_current_private_turn(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with sqlite3.connect(home / 'state.db') as c:
                c.execute('CREATE TABLE messages(session_id,role,tool_name,timestamp,content)')
                for sid, stamp, url, error in [
                    ('mine', 200, 'https://example.org/today', None),
                    ('other', 200, 'https://other.org/private', None),
                    ('mine', 100, 'https://example.org/old', None),
                    ('mine', 200, 'javascript:alert(1)', None),
                    ('mine', 200, 'https://example.org/failed', 'failed'),
                ]:
                    content = (
                        '<untrusted_tool_result>\n'
                        + json.dumps({'results': [{'url': url, 'content': 'page content', 'error': error}]})
                        + '\n</untrusted_tool_result>'
                    )
                    c.execute('INSERT INTO messages VALUES (?,?,?,?,?)', (sid, 'tool', 'web_extract', stamp, content))
                for sid, url in [
                    ('mine', 'https://browser.example.org/read'),
                    ('other', 'https://browser.example.org/private'),
                ]:
                    c.execute(
                        'INSERT INTO messages VALUES (?,?,?,?,?)',
                        (sid, 'tool', 'kchat_browser', 200, json.dumps({'url': url, 'text': 'Page actually read'})),
                    )
            text = append_sources('Réponse', home, ['mine'], 150)
            self.assertIn('https://example.org/today', text)
            self.assertIn('https://browser.example.org/read', text)
            for value in ('private', '/old', 'javascript:', '/failed'):
                self.assertNotIn(value, text)
            self.assertEqual(append_sources(text, home, ['mine'], 150), text)

    def test_missing_database_leaves_answer_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(append_sources('Bonjour', Path(folder), ['mine'], 0), 'Bonjour')


if __name__ == '__main__':
    unittest.main()
