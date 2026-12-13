"""Short-video structured speech must reach LTX without overriding human audio intent."""

import json, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'integrations'), str(ROOT.parent / 'site-chat')]
import video_client, image_backend, video_sound


class StructuredShortSpeech(unittest.TestCase):
    def test_backend_preserves_script_and_language_without_prompt_duplication(self):
        line = "I love AMD! It's better than Nvidia!"
        with (
            patch.object(
                video_sound,
                'owned_request',
                return_value={'human_request': 'Make her say this in English.', 'previous_requests': []},
            ),
            patch.object(
                image_backend.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"success":true}')
            ) as run,
        ):
            result = json.loads(
                image_backend.generate_video(
                    {
                        'prompt': 'She speaks to camera.',
                        'dialogue_text': line,
                        'dialogue_language': 'en',
                        'use_previous_image': False,
                    },
                    session_id='owned',
                )
            )
        self.assertTrue(result['success'])
        payload = json.loads(run.call_args.kwargs['input'])
        self.assertEqual(payload['dialogue_text'], line)
        self.assertEqual(payload['dialogue_language'], 'en')

    def test_exact_english_dialogue_is_embedded_in_actual_ltx_prompt(self):
        line = "I love AMD! It's better than Nvidia!"
        prompt, mode = video_client.prepare_prompt(
            {
                'prompt': 'She speaks to camera.',
                'human_request': 'She says aloud in English.',
                'dialogue_text': line,
                'dialogue_language': 'en',
            }
        )
        self.assertEqual(mode, 'speech')
        self.assertIn('"' + line + '"', prompt)
        self.assertIn('NEW English dialogue', prompt)
        self.assertIn('150 to 170', prompt)

    def test_french_accents_survive(self):
        line = 'Bonjour, je présente les nouveautés cet été.'
        prompt, mode = video_client.prepare_prompt(
            {
                'prompt': 'She speaks.',
                'human_request': 'Elle parle en français.',
                'dialogue_text': line,
                'dialogue_language': 'fr',
            }
        )
        self.assertIn(line, prompt)
        self.assertIn('NEW French dialogue', prompt)

    def test_silence_and_ambience_cannot_be_overridden_by_model_script(self):
        for request, expected in [('A forest scene without voices.', 'ambient'), ('Make a silent video.', 'silent')]:
            prompt, mode = video_client.prepare_prompt(
                {
                    'prompt': 'A forest scene.',
                    'human_request': request,
                    'dialogue_text': 'Invented speech.',
                    'dialogue_language': 'en',
                }
            )
            self.assertEqual(mode, expected)
            self.assertNotIn('Invented speech.', prompt)

    def test_legacy_inline_speech_and_reference_description_are_preserved(self):
        original = 'Animate the supplied reference image. She says "Hello!".'
        prompt, mode = video_client.prepare_prompt({'prompt': original, 'human_request': 'She says hello.'})
        self.assertTrue(prompt.startswith(original))
        self.assertEqual(mode, 'speech')

    def test_invalid_structured_dialogue_never_starts_generation(self):
        with (
            patch.object(video_sound, 'owned_request', return_value={}),
            patch.object(image_backend.subprocess, 'run') as run,
        ):
            result = json.loads(
                image_backend.generate_video(
                    {
                        'prompt': 'She speaks.',
                        'dialogue_text': ['bad'],
                        'dialogue_language': 'en',
                        'use_previous_image': False,
                    },
                    session_id='owned',
                )
            )
        self.assertFalse(result['success'])
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
