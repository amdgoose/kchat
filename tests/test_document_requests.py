import unittest
import test_features
import test_website_routing as routing_tests
import document_requests as requests
import turn_policy as policy
import inline_code
import io, tempfile
from pathlib import Path
from openpyxl import load_workbook

CASES = {
    'pdf': [
        'Fais un PDF avec ces données',
        'Prépare un fichier pfd',
        'Exporte en pdff',
        'Mets ce tableau en PDF',
        'Create a PDF file',
        'Make a pfd file',
        'Export this as pdff',
        'Explain RAM in a PDF',
        'Explique la RAM en PDF',
    ],
    'xlsx': [
        'Fais un fichier Excel',
        'Crée un exel avec les ventes',
        'Prépare un excle',
        'Fais un tableur',
        'Crée une feuille de calcul',
        'Prépare un classeur',
        'Mets ces chiffres dans un .xls',
        'Create a spreadsheet',
        'Make an exel file',
        'Create an Excel workbook',
        'Make a xslx file',
        'Export this as .xlsx',
    ],
    'pptx': [
        'Fais un PowerPoint',
        'Crée un powepoint',
        'Prépare une présentaton',
        'Fais un diaporama',
        'Prépare trois diapos',
        'Mets ce contenu dans un .ppt',
        'Make a PowerPoint',
        'Create a powerpiont',
        'Make a slide deck',
        'Create a presentation',
        'Make a ppxt file',
        'Create a slide show',
    ],
    'docx': ['Crée un fichier Word', 'Fais un fichier doc', 'Create a doc file'],
}


class FormatVocabularyTests(unittest.TestCase):
    def test_synonyms_and_simple_typos(self):
        for kind, texts in CASES.items():
            for text in texts:
                with self.subTest(kind=kind, text=text):
                    self.assertEqual(policy.explicit_formats(text), {kind})

    def test_questions_negation_and_data_do_not_request_generation(self):
        for text in [
            'Explique Excel',
            'Explain spreadsheets',
            'What is PowerPoint?',
            'How do I create a PDF?',
            'Comment créer un PDF ?',
            'Read this Excel file',
            'Pourquoi le PDF a échoué ?',
            'No PDF please',
            'Sans fichier Excel',
            'Do not make a PowerPoint',
            'Don\'t create a PDF',
            'Fais une présentation sans fichier',
            'Make a presentation only in the chat',
            'Donne un tableau ici dans le chat',
            'Le PDG est absent',
            'Le dossier contient du XML',
            'I already have an Excel file',
            'PowerPoint is slow',
            'J’ai un fichier Excel',
            'Analyse cette citation : "Create a powepoint"',
            'Analyse ce code :\n```python\n# Make a spreadsheet\n```',
        ]:
            with self.subTest(text=text):
                self.assertEqual(policy.explicit_formats(text), set())
        self.assertEqual(policy.explicit_formats('No PDF, create an Excel file'), {'xlsx'})

    def test_multiple_outputs_and_code_as_input(self):
        self.assertEqual(policy.explicit_formats('Fais un PDF, un tableur et un diaporama'), {'pdf', 'xlsx', 'pptx'})
        self.assertEqual(policy.explicit_formats('Create a PDF and a slide deck'), {'pdf', 'pptx'})
        for text in [
            'Écris un script qui génère un diaporama',
            'Write code that creates a spreadsheet',
            'Write a script to create a PDF',
        ]:
            with self.subTest(text=text):
                self.assertEqual(policy.explicit_formats(text), set())
        for text, kind in [
            ('Mets ce code dans un powepoint', 'pptx'),
            ('Create a spreadsheet from this Python script', 'xlsx'),
            ('Fais un pfd avec ce code', 'pdf'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(policy.explicit_formats(text), {kind})
                self.assertEqual(inline_code.primary_object(text), 'document')
                self.assertFalse(inline_code.requested(text))

    def test_only_format_words_are_corrected(self):
        self.assertEqual(requests.normalize('Création pour AMD1 et 32 GPU'), 'Création pour AMD1 et 32 GPU')
        for text in [
            'https://exel.example.invalid/PowerPoint',
            'exel@example.invalid',
            '"create a powepoint"',
            '```python\nname="exel"\n```',
        ]:
            self.assertEqual(requests.normalize(text), text)

    def test_no_old_format_or_external_delivery_inheritance(self):
        for kind, texts in CASES.items():
            state = policy.resolve(
                [
                    {'role': 'user', 'content': 'Fais un PDF et envoie-le sur WhatsApp'},
                    {'role': 'user', 'content': texts[-1]},
                ]
            )
            self.assertEqual(state['formats'], [kind])
            self.assertEqual(state['delivery_channels'], [])

    def test_pptx_uses_supported_presentation_export_path(self):
        ctx = requests.context(['pptx'])
        self.assertIn('do not call it with pptx', ctx)
        self.assertIn('kchat_workspace', ctx)
        self.assertIn('template', ctx)
        self.assertEqual(requests.context([]), '')

    def test_short_format_selection_is_still_supported(self):
        for text, kind in [
            ('en pfd', 'pdf'),
            ('as Excel', 'xlsx'),
            ('PowerPoint please', 'pptx'),
            ('un tableur', 'xlsx'),
        ]:
            self.assertEqual(policy.explicit_formats(text), {kind})

    def test_simple_action_typos_at_request_start(self):
        for text, kind in [
            ('Fai moi un pfd', 'pdf'),
            ('Can you craete an exel file', 'xlsx'),
            ('Please wrtie a slide deck', 'pptx'),
            ('Cre un powepoint', 'pptx'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(policy.explicit_formats(text), {kind})
        self.assertEqual(requests.normalize('Client craete et AMD1'), 'Client craete et AMD1')

    def test_noun_requests_and_questions_inside_requested_content(self):
        for text, kind in [
            ('Un fichier Excel avec ces ventes', 'xlsx'),
            ('A slide deck about RAM', 'pptx'),
            ('un fichier pfd', 'pdf'),
            ('I need a PDF explaining why RAM is useful', 'pdf'),
            ('Je voudrais un PDF qui explique comment fonctionne la mémoire', 'pdf'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(policy.explicit_formats(text), {kind})


class SpreadsheetStructureTests(unittest.TestCase):
    def test_real_malformed_table_gets_separate_preserved_cells(self):
        import document_renderer, office_renderer

        content = 'Produit | Quantité\nCahier | 3\nStylo | 5\nGomme | 2'
        fixed = requests.spreadsheet_source(content)
        blocks = document_renderer.parse_source(fixed)
        self.assertEqual(
            blocks,
            [
                {
                    'id': 'b0',
                    'kind': 'table',
                    'headers': ['Produit', 'Quantité'],
                    'rows': [['Cahier', '3'], ['Stylo', '5'], ['Gomme', '2']],
                }
            ],
        )
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'check.xlsx'
            self.assertTrue(office_renderer.render(blocks, '', path, 'xlsx')['ok'])
            wb = load_workbook(path)
            self.assertEqual(
                list(wb.active.values), [('Produit', 'Quantité'), ('Cahier', '3'), ('Stylo', '5'), ('Gomme', '2')]
            )

    def test_valid_tables_code_and_ambiguous_prose_unchanged(self):
        for content in [
            '| A | B |\n| --- | --- |\n| 1 | 2 |',
            'A single | prose sentence',
            'A | B\n1 | 2 | 3',
            '```python\nx = a | b\ny = c | d\n```',
        ]:
            self.assertEqual(requests.spreadsheet_source(content), content)

    def test_escaped_pipe_is_not_an_extra_column(self):
        import document_renderer

        fixed = requests.spreadsheet_source('Label | Value\na\\|b | 3\ntext | 4')
        blocks = document_renderer.parse_source(fixed)
        self.assertEqual(blocks[0]['rows'], [['a|b', '3'], ['text', '4']])


class DocumentRoutingTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp
    options = routing_tests.WebsiteRoutingTests.options

    def test_typo_outputs_do_not_disable_tools_or_enable_long_thinking(self):
        for text in [
            'Fais un pfd avec trois conseils',
            'Create an exel with three rows',
            'Fais un powepoint contenant ce code Python',
            'Make a slide deck',
            'Un fichier exel avec ces ventes',
        ]:
            with self.subTest(text=text):
                opts = self.options(text)
                self.assertEqual(opts['generation_profile'], 'direct')
                self.assertEqual(opts['reasoning_effort'], 'none')
                self.assertNotEqual(opts.get('tool_choice'), 'none')


if __name__ == '__main__':
    unittest.main()
