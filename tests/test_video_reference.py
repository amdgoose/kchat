import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import image_backend as video


class VideoReferenceTests(unittest.TestCase):
    def test_animation_and_omitted_mode_pass_exact_reference(self):
        with tempfile.TemporaryDirectory() as d:
            image = Path(d) / 'reference.png'
            image.write_bytes(b'fixture')
            for args in (
                {'prompt': 'Make the elephant run'},
                {'prompt': 'Make the elephant run', 'use_previous_image': True},
            ):
                with (
                    patch.object(video, 'previous', return_value=str(image)) as previous,
                    patch.object(
                        video.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"success":true}')
                    ) as run,
                ):
                    result = json.loads(video.generate_video(args, session_id='owned-native'))
                    self.assertTrue(result['success'])
                    payload = json.loads(run.call_args.kwargs['input'])
                    self.assertEqual(payload['image'], str(image))
                    self.assertIn('starting frame', payload['prompt'])
                    previous.assert_called_once_with('owned-native')

    def test_missing_image_never_falls_back_to_text_video(self):
        for mode in ({}, {'use_previous_image': True}):
            with (
                patch.object(video, 'previous', side_effect=ValueError('missing')),
                patch.object(video.subprocess, 'run') as run,
            ):
                result = json.loads(
                    video.generate_video({'prompt': 'Animate this photo', **mode}, session_id='no-image')
                )
                self.assertFalse(result['success'])
                self.assertEqual(result['error_code'], 'missing_reference')
                run.assert_not_called()

    def test_new_text_video_requires_explicit_false(self):
        with (
            patch.object(video, 'previous') as previous,
            patch.object(
                video.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"success":true}')
            ) as run,
        ):
            video.generate_video({'prompt': 'A new scene', 'use_previous_image': False}, session_id='native')
            self.assertNotIn('image', json.loads(run.call_args.kwargs['input']))
            previous.assert_not_called()

    def test_invalid_boolean_does_not_start_generation(self):
        with patch.object(video.subprocess, 'run') as run:
            self.assertFalse(
                json.loads(video.generate_video({'prompt': 'test', 'use_previous_image': 'false'}))['success']
            )
            run.assert_not_called()

    def test_schema_requires_reference_choice(self):
        schemas = {}

        class Context:
            def register_tool(self, **kw):
                schemas[kw['name']] = kw['schema']

        video.register(Context())
        self.assertIn('use_previous_image', schemas['khassoum_generate_video']['parameters']['required'])


if __name__ == '__main__':
    unittest.main()
