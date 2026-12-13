import unittest
import test_features
import test_website_routing as routing_tests
from turn_policy import resolve, explicit_formats

PROMPT = 'for sure can you write me a doc file where the is the AMD good points against Nvidia ?'


class DocAliasTests(unittest.TestCase):
    def test_real_request_and_common_word_aliases(self):
        for text in [
            PROMPT,
            'Can you make me a doc file?',
            'Please create a docfile about GPUs',
            'Fais un fichier doc',
            'Fais un fichier au format doc',
            'Crée une fiche.doc',
            'Export this as .doc',
            'Write me a doc about AMD',
            'Crée un document Word',
            'Prepare a DOCX file',
        ]:
            with self.subTest(text=text):
                self.assertEqual(explicit_formats(text), {'docx'})

    def test_mentions_data_code_and_negations_are_not_document_requests(self):
        for text in [
            'Explain what a doc file is',
            'Read this doc file',
            'What is .doc?',
            'No doc file, just answer here',
            'Without a doc file please',
            'Pas de fichier doc',
            'Écris un script qui génère un fichier doc',
            'Write a Python script that creates a doc file',
            'Write code to create a doc file',
            'Analyse cette citation : "create a doc file"',
            'Analyse ce code :\n```python\n# create a doc file\n```',
        ]:
            with self.subTest(text=text):
                self.assertEqual(explicit_formats(text), set())

    def test_code_as_input_to_requested_document(self):
        for text in [
            'Put this code in a doc file',
            'Convert this script to a doc file',
            'Mets ce code dans un fichier doc',
        ]:
            with self.subTest(text=text):
                self.assertEqual(explicit_formats(text), {'docx'})

    def test_real_turn_replaces_old_task_without_granting_external_send(self):
        state = resolve(
            [
                {'role': 'user', 'content': 'Fais-moi un PDF et envoie-le sur WhatsApp'},
                {'role': 'user', 'content': PROMPT},
            ]
        )
        self.assertEqual(state['formats'], ['docx'])
        self.assertEqual(state['delivery_channels'], [])
        state = resolve([{'role': 'user', 'content': PROMPT}, {'role': 'user', 'content': 'try again'}])
        self.assertEqual(state['formats'], ['docx'])
        state = resolve([{'role': 'user', 'content': PROMPT}, {'role': 'user', 'content': 'Now write me Python code'}])
        self.assertEqual(state['formats'], [])


class AliasRoutingTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp
    options = routing_tests.WebsiteRoutingTests.options

    def test_doc_file_enters_document_profile_with_tools_available(self):
        options = self.options(PROMPT)
        self.assertEqual(options['generation_profile'], 'direct')
        self.assertEqual(options['reasoning_effort'], 'none')
        self.assertNotEqual(options.get('tool_choice'), 'none')


if __name__ == '__main__':
    unittest.main()
