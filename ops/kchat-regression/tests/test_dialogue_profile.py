import json, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'stage'))
import video_dialogue as d, video_requests as r


class DialogueContract(unittest.TestCase):
    def test_exact_words_survive_accents_and_punctuation_only(self):
        self.assertTrue(
            d.compare('La voix reste identique, même au raccord.', 'la voix reste identique même au raccord')['ok']
        )
        self.assertFalse(d.compare('de façon naturelle', 'de facon naturelle')['ok'])
        for heard in [
            'La voix mouvement au raccord',
            'La voix reste même au raccord',
            'La voix reste identique identique même au raccord',
        ]:
            self.assertFalse(d.compare('La voix reste identique même au raccord', heard)['ok'])

    def test_context_and_new_dialogue_are_distinct(self):
        prompt = d.continuation_prompt('The same man', 'reste identique', 'fr', 'que la voix')
        self.assertIn('AFTER 1.041667', prompt)
        self.assertIn('que la voix', prompt)
        self.assertIn('reste identique', prompt)

    def test_split_keeps_all_words_and_supplied_dialogue(self):
        text = 'Bonjour, voici notre démonstration vidéo. La voix reste identique et les lèvres suivent chaque mot.'
        for count in (2, 3, 4):
            parts = d.split_script(text, count)
            self.assertEqual(len(parts), count)
            self.assertEqual(' '.join(parts), text)
        parts = [
            'Bonjour, voici notre démonstration vidéo.',
            'La voix reste identique et les lèvres suivent chaque mot.',
        ]
        self.assertEqual(d.split_script(text, 2, ['He says "' + p + '".' for p in parts]), parts)

    def test_internal_seven_is_not_a_second_total(self):
        for text in [
            'Vidéo de 14 secondes, raccord à 7 secondes.',
            'Make a 21-second video with segments of 7 seconds.',
            'Vidéo de 28s, tronçons de 7s.',
        ]:
            self.assertIn(r.duration(text), (14, 21, 28))
        for text in ['7 secondes ou 14 secondes', '14 secondes ou 21 secondes', '14 secondes et 20 secondes']:
            with self.assertRaises(ValueError):
                r.duration(text)

    def test_phonetic_homophones_do_not_hide_missing_or_wrong_words(self):
        script = Path(d.__file__).with_name('dialogue_phonemes.py')
        for text, heard, expected in [
            ('La voix reste identique', 'La voie restent identiques', True),
            ('entre ses différentes parties', 'entre ces différentes parties', True),
            ('entre ses différentes parties', 'entre les différentes parties', False),
            ('entre ses différentes parties', 'entre ses parties', False),
            ('La voix reste identique', 'La voix identique', False),
            ('de façon naturelle', 'de fakon naturelle', False),
        ]:
            result = subprocess.run(
                ['/home/arnaud/miniconda3/envs/coqui/bin/python', str(script)],
                input=json.dumps({'text': text, 'heard': heard, 'language': 'fr'}),
                text=True,
                capture_output=True,
                timeout=25,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['ok'], expected)


if __name__ == '__main__':
    unittest.main()
