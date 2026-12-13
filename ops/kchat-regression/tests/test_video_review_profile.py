import contextlib, importlib.util, io, json, secrets, sys, tempfile, unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sequence_client as c
import video_dialogue as dialogue


class VideoReview(unittest.TestCase):
    def test_clean_reference_is_preserved_and_reused_at_every_continuation(self):
        import gradio_client, video_audio

        with tempfile.TemporaryDirectory() as temp:
            r = Path(temp)
            job = secrets.token_hex(16)
            folder = r / job
            folder.mkdir()
            studio = r / 'studio'
            (studio / 'outputs').mkdir(parents=True)
            fixture = r / 'video.mp4'
            fixture.write_bytes(b'owned generated fixture')
            seen = []

            class Response:
                def done(self):
                    return True

                def result(self):
                    return [str(fixture)]

            class Client:
                def __init__(self, *a, **k):
                    pass

                def submit(self, prompt, initial, previous, seed, key, *anchor, api_name):
                    i = int(key.rsplit('-', 1)[1])
                    seen.append((i, api_name, anchor))
                    out = studio / 'outputs' / ('kchat-sequence-' + key)
                    out.mkdir(exist_ok=True)
                    (out / ('retake-full.mp4' if i else 'first-full.mp4')).write_bytes(b'raw')
                    return Response()

            args = {
                'directory': str(folder),
                'job': job,
                'duration': 21,
                'prompt': 'A fixed frontal head and shoulders portrait of a presenter speaking naturally',
                'seed': 22,
                'audio_required': True,
                'dialogue_text': 'Bonjour voici notre presentation. Le visage conserve ses details. La conversation continue maintenant.',
                'dialogue_language': 'fr',
            }

            def anchor(video, destination):
                destination.write_bytes(b'original clean frame')

            with (
                patch.object(c, 'STUDIO', studio),
                patch.object(c, 'validate'),
                patch.object(c.subprocess, 'run', return_value=SimpleNamespace(returncode=1)),
                patch.object(c, 'make_anchor', side_effect=anchor) as make,
                patch.object(video_audio, 'validate'),
                patch.object(gradio_client, 'Client', Client),
                patch.object(gradio_client, 'handle_file', lambda x: x),
                patch.object(sys, 'stdin', io.StringIO(json.dumps(args))),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                c.main()
            self.assertEqual(make.call_count, 1)
            self.assertEqual(
                [x[1] for x in seen], ['/sequence_segment', '/sequence_segment_anchored', '/sequence_segment_anchored']
            )
            self.assertEqual(seen[1][2], seen[2][2])
            self.assertEqual((folder / 'anchor.png').read_bytes(), b'original clean frame')
            manifest = json.loads((folder / 'manifest.json').read_text())
            self.assertEqual(manifest['anchor_sha256'], c.digest(folder / 'anchor.png'))

    def test_anchor_keeps_native_av_context_and_restores_the_pipeline(self):
        source = Path(c.__file__).with_name('anchor_guidance.py')
        if not source.exists():
            source = Path('/home/arnaud/Arnaud/AI/ltx25-studio/anchor_guidance.py')
        spec = importlib.util.spec_from_file_location('review_anchor', source)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)

        @dataclass(frozen=True)
        class Modality:
            conditionings: list

        captured = {}
        audio = object()

        def stage(**kw):
            captured.update(kw)
            raise RuntimeError('owned inference failure')

        pipeline = SimpleNamespace(stage=stage, device='cpu', image_conditioner=lambda fn: fn('encoder'))

        def combine(**kw):
            captured['input'] = kw['images'][0]
            return ['clean reference']

        with patch.dict(
            sys.modules,
            {
                'ltx_pipelines.utils.args': SimpleNamespace(ImageConditioningInput=lambda **kw: kw),
                'ltx_pipelines.utils.helpers': SimpleNamespace(combined_image_conditionings=combine),
            },
        ):
            with self.assertRaisesRegex(RuntimeError, 'owned inference'):
                with m.guide(pipeline, 'original.png', 1280, 768, 193, 'bf16', None):
                    pipeline.stage(video=Modality(['native prefix']), audio=audio)
        self.assertIs(pipeline.stage, stage)
        self.assertIs(captured['audio'], audio)
        self.assertEqual(captured['video'].conditionings, ['native prefix', 'clean reference'])
        self.assertEqual(captured['input']['frame_idx'], 192)

    def test_slower_native_speech_does_not_change_user_words(self):
        text = 'Bonjour, nous prenons le temps de parler avec une voix naturelle.'
        prompt = dialogue.continuation_prompt('Same person', text, 'fr')
        self.assertIn(text, prompt)
        self.assertIn('150 to 170', prompt)
        self.assertIn('same speaker', prompt)

    def test_profile_distinguishes_moving_shots_from_static_portraits(self):
        for scene in [
            'A salesperson presents HP laptops. Camera slowly zooms in.',
            'Fixed camera. The presenter walks across the showroom.',
            'A salesperson demonstrates a laptop with enthusiastic gestures.',
        ]:
            self.assertEqual(c.continuity_profile({'prompt': scene}, 'spoken words'), 'previous-final-frame-v1')
        self.assertEqual(
            c.continuity_profile(
                {'prompt': 'Fixed head and shoulders portrait. No camera movement or zoom.'}, 'spoken words'
            ),
            'original-image-v1',
        )
        self.assertEqual(
            c.continuity_profile(
                {'prompt': 'A headshot', 'segment_prompts': ['Camera pans to the laptop.']}, 'spoken words'
            ),
            'previous-final-frame-v1',
        )

    def test_moving_sequence_uses_each_previous_clip_without_original_anchor(self):
        import gradio_client, video_audio

        with tempfile.TemporaryDirectory() as temp:
            r = Path(temp)
            job = secrets.token_hex(16)
            folder = r / job
            folder.mkdir()
            studio = r / 'studio'
            (studio / 'outputs').mkdir(parents=True)
            fixture = r / 'video.mp4'
            fixture.write_bytes(b'owned rendered fixture')
            seen = []

            class Response:
                def done(self):
                    return True

                def result(self):
                    return [str(fixture)]

            class Client:
                def __init__(self, *args, **kw):
                    pass

                def submit(self, prompt, initial, previous, seed, key, *anchor, api_name):
                    i = int(key.rsplit('-', 1)[1])
                    seen.append((i, previous, anchor, api_name))
                    out = studio / 'outputs' / ('kchat-sequence-' + key)
                    out.mkdir(exist_ok=True)
                    (out / ('retake-full.mp4' if i else 'first-full.mp4')).write_bytes(b'raw')
                    return Response()

            args = {
                'directory': str(folder),
                'job': job,
                'duration': 21,
                'prompt': 'A woman presents laptops. Camera slowly zooms in.',
                'seed': 22,
                'audio_required': True,
                'dialogue_text': 'The new laptop is powerful. It supports our creative projects. We continue the demonstration.',
                'dialogue_language': 'en',
            }
            with (
                patch.object(c, 'STUDIO', studio),
                patch.object(c, 'validate'),
                patch.object(c.subprocess, 'run', return_value=SimpleNamespace(returncode=1)),
                patch.object(
                    c, 'make_anchor', side_effect=AssertionError('A moving scene must not reuse the original pose')
                ),
                patch.object(video_audio, 'validate'),
                patch.object(gradio_client, 'Client', Client),
                patch.object(gradio_client, 'handle_file', lambda x: x),
                patch.object(sys, 'stdin', io.StringIO(json.dumps(args))),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                c.main()
            self.assertEqual(
                [x[3] for x in seen],
                ['/sequence_segment', '/sequence_segment_continuous', '/sequence_segment_continuous'],
            )
            self.assertEqual(seen[1][1], str(folder / 'segment-0.mp4'))
            self.assertEqual(seen[2][1], str(folder / 'segment-1.mp4'))
            self.assertTrue(all(not x[2] for x in seen))
            self.assertFalse((folder / 'anchor.png').exists())
            self.assertEqual(
                json.loads((folder / 'manifest.json').read_text())['continuity_profile'], 'previous-final-frame-v1'
            )

    def test_new_dialogue_continues_the_current_camera_without_replaying_the_intro(self):
        line = 'HP delivers power for creative projects.'
        prompt = dialogue.continuation_prompt('A woman presents HP laptops.', line, 'en', 'play it safe')
        self.assertIn(line, prompt)
        self.assertIn('final pose, framing, camera trajectory', prompt)
        self.assertIn('Do not replay the opening movement', prompt)

    def test_default_continuation_does_not_reestablish_the_opening_scene(self):
        args = {'prompt': 'A woman stands beside a laptop display. Camera slowly zooms in.'}
        message = c.prompts(args['prompt'], 3, None)[1]
        self.assertIn(args['prompt'], c.dialogue_scene(args, message, 0, 'previous-final-frame-v1'))
        continued = c.dialogue_scene(args, message, 1, 'previous-final-frame-v1')
        self.assertNotIn('stands beside a laptop display', continued)
        self.assertIn('current camera distance', continued)
        explicit = {**args, 'segment_prompts': ['First', 'Then she points toward a new laptop.', 'Finally']}
        self.assertIn(
            'points toward a new laptop',
            c.dialogue_scene(explicit, explicit['segment_prompts'][1], 1, 'previous-final-frame-v1'),
        )
        self.assertIn(args['prompt'], c.dialogue_scene(args, message, 1, 'original-image-v1'))

    def studio_module(self, name):
        source = Path(c.__file__).with_name(name + '.py')
        if not source.exists():
            source = Path('/home/arnaud/Arnaud/AI/ltx25-studio') / (name + '.py')
        spec = importlib.util.spec_from_file_location('review_' + name, source)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def test_current_frame_keyframe_is_at_the_new_video_boundary(self):
        m = self.studio_module('anchor_guidance')
        captured = {}

        @dataclass(frozen=True)
        class Modality:
            conditionings: list

        def stage(**kw):
            captured.update(kw)

        pipeline = SimpleNamespace(stage=stage, device='cpu', image_conditioner=lambda fn: fn('encoder'))
        audio = object()

        def combined(**kw):
            captured['input'] = kw['images'][0]
            return ['current last frame']

        with patch.dict(
            sys.modules,
            {
                'ltx_pipelines.utils.args': SimpleNamespace(ImageConditioningInput=lambda **kw: kw),
                'ltx_pipelines.utils.helpers': SimpleNamespace(combined_image_conditionings=combined),
            },
        ):
            with m.guide(pipeline, 'previous-final.png', 1280, 768, 193, 'bf16', None, frame_idx=25, strength=1.0):
                pipeline.stage(video=Modality(['native AV prefix']), audio=audio)
        self.assertEqual(captured['input']['frame_idx'], 25)
        self.assertEqual(captured['input']['strength'], 1.0)
        self.assertIs(captured['audio'], audio)
        self.assertEqual(captured['video'].conditionings, ['native AV prefix', 'current last frame'])
        self.assertIs(pipeline.stage, stage)

    def test_reference_extraction_reads_the_last_frame_of_the_actual_predecessor(self):
        m = self.studio_module('continuation')
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / 'current.png'
            seen = []

            def run(argv):
                seen.append(argv)
                destination.write_bytes(b'frame 167')

            with (
                patch.object(
                    m,
                    'metadata',
                    return_value={'streams': [{'codec_type': 'video', 'nb_frames': '168', 'avg_frame_rate': '24/1'}]},
                ),
                patch.object(m, 'command', side_effect=run),
            ):
                m.last_frame('segment-previous.mp4', destination)
            self.assertIn('segment-previous.mp4', seen[0])
            self.assertIn('select=eq(n\\,167)', seen[0])
        with patch.object(
            m,
            'metadata',
            return_value={'streams': [{'codec_type': 'video', 'nb_frames': '193', 'avg_frame_rate': '24/1'}]},
        ):
            with self.assertRaisesRegex(ValueError, 'canonical'):
                m.last_frame('untrimmed.mp4', 'never.png')

    def test_new_conditioning_cannot_hit_an_old_cached_request(self):
        import ast, hashlib

        source = Path(c.__file__).with_name('studio_app.py')
        if not source.exists():
            source = Path('/home/arnaud/Arnaud/AI/ltx25-studio/app.py')
        node = next(
            n
            for n in ast.parse(source.read_text(encoding='utf-8-sig')).body
            if isinstance(n, ast.FunctionDef) and n.name == 'sequence_fingerprint'
        )
        scope = {'hashlib': hashlib, 'json': json}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), scope)
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'previous.mp4'
            source.write_bytes(b'previous')
            fn = scope['sequence_fingerprint']
            old = fn('scene', None, source, 22)
            self.assertEqual(old, fn('scene', None, source, 22, continuity_anchor=False))
            self.assertNotEqual(old, fn('scene', None, source, 22, continuity_anchor=True))
