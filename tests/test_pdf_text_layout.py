import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import document_renderer as renderer
import pymupdf as fitz

TEXT = '''## 📄 Documents & fichiers
| Compétence | Description |
|---|---|
| node-inspect-debugger | Déboguer Node.js et vérifier chaque étape. |
| test-driven-development | Tests et développement. |
| requesting-code-review | Relecture du code. |
| email-inbox-triage | Classer les messages reçus. |
| teams-meeting-pipeline | Réunions et résumés. |
| computer-use | Accès au bureau privé. |

## 🌐🎨💻📧🖥️🛠️🤖 Autres compétences
Texte intégral : mémoire, économie, français. Ne pas supprimer de contenu.
'''


def plan(blocks):
    return {
        'title': 'Compétences Hermes',
        'subtitle': '',
        'orientation': 'portrait',
        'groups': [{'heading': '', 'block_ids': [b['id'] for b in blocks]}],
    }


class TextLayoutTests(unittest.TestCase):
    def test_wrapped_identifiers_and_emoji_pass_without_lost_content(self):
        blocks = renderer.parse_source(TEXT)
        with tempfile.TemporaryDirectory() as d:
            pdf = renderer.render_pdf(plan(blocks), blocks, Path(d) / 'document.pdf')
            report = renderer.validate_pdf(pdf, blocks, Path(d) / 'previews')
            self.assertTrue(report['ok'], report)
            self.assertEqual(report['missing_source_words'], {})

    def test_fontless_emoji_has_readable_fallback(self):
        blocks = renderer.parse_source(TEXT)
        with patch.object(renderer, 'emoji_image', return_value=None), tempfile.TemporaryDirectory() as d:
            pdf = renderer.render_pdf(plan(blocks), blocks, Path(d) / 'document.pdf')
            report = renderer.validate_pdf(pdf, blocks, Path(d) / 'previews')
            self.assertTrue(report['ok'], report)
            with fitz.open(pdf) as doc:
                self.assertIn('page facing up', ''.join(p.get_text() for p in doc))

    def test_real_omission_or_changed_identifier_still_fails(self):
        blocks = renderer.parse_source(TEXT)
        for replacement in ('node-inspect', 'another-identifier'):
            changed = renderer.parse_source(TEXT.replace('node-inspect-debugger', replacement))
            with tempfile.TemporaryDirectory() as d:
                pdf = renderer.render_pdf(plan(changed), changed, Path(d) / 'bad.pdf')
                report = renderer.validate_pdf(pdf, blocks, Path(d) / 'previews')
                self.assertFalse(report['ok'])
                self.assertTrue(report['missing_source_words'])


if __name__ == '__main__':
    unittest.main()
