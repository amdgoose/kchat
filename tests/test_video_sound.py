import importlib.util, json, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'stage' if (ROOT / 'stage').is_dir() else ROOT))
sys.path.append(str(ROOT / 'integrations' if (ROOT / 'integrations').is_dir() else ROOT.parent / 'site-chat'))
import video_sound as sound


class SoundIntent(unittest.TestCase):
    def test_visual_scene_defaults_to_ambience_even_with_human_subject(self):
        for text in [
            "fais moi une video d'unescrimeuse qui enleve son casque, il faut que la video zoom sur le visage",
            'A woman removes her helmet; slow camera zoom.',
            'Create a cinematic forest scene with wind and footsteps.',
        ]:
            self.assertEqual(sound.mode(text), 'ambient')

    def test_negation_and_lists_do_not_enable_speech(self):
        for text in [
            'Ambiance sonore sans voix',
            'sans paroles ni narration',
            'No speech or dialogue',
            'No human voices, narration or singing',
            'She does not speak',
            'elle ne parle pas',
            'Eine Szene ohne Sprache',
            'Un vídeo sin voces',
            'without voice-over',
            'no talking, only footsteps',
        ]:
            self.assertEqual(sound.mode(text), 'ambient', text)

    def test_explicit_speech_and_presentations_remain_speaking(self):
        for text in [
            'The girl says aloud "I love AMD!"',
            'Une vidéo parlante en français',
            'Une commerciale vante les ordinateurs HP en anglais',
            'A woman presents HP laptops',
            'No singing, she says hello',
            'Fais-la parler.',
            'Elle chante une chanson',
            'He explains the product',
        ]:
            self.assertEqual(sound.mode(text), 'speech', text)

    def test_silence_is_separate_from_an_ambient_scene(self):
        for text in ['vidéo sans son', 'silent video', 'without audio', 'no audio']:
            self.assertEqual(sound.mode(text), 'silent')
        self.assertEqual(sound.mode('no audio cuts, continuous forest ambience'), 'ambient')

    def test_followup_preserves_audio_and_explicit_override_wins(self):
        self.assertEqual(sound.mode('Refais avec une lumière plus douce', ['Une fille parle en anglais']), 'speech')
        self.assertEqual(sound.mode('Refais sans voix', ['Une fille parle en anglais']), 'ambient')
        self.assertEqual(sound.mode('Make it brighter', ['a silent video']), 'silent')
        self.assertEqual(sound.mode('A forest video', ['a girl speaks']), 'ambient')

    def test_prompt_contract_separates_modes(self):
        p = sound.prompt('A fencer removes her mask.', 'ambient')
        self.assertIn('non-vocal environmental', p)
        self.assertNotIn('words per minute', p)
        self.assertNotIn('synchronize', p)
        self.assertIn('150 to 170', sound.prompt('She says "Bonjour".', 'speech'))
        with self.assertRaises(ValueError):
            sound.prompt('scene', 'invalid')

    def test_sport_and_sound_guidance_preserves_the_human_subject(self):
        import image_request_context as context

        value = context.context("fais moi une video d'unescrimeuse qui enleve son casque")
        self.assertIn('female/male fencer', value)
        self.assertIn('sans voix', value)
        self.assertNotIn('SPORT VOCABULARY', context.context('a woman removes a helmet in a video'))

    def test_speech_in_kchat_languages(self):
        for text in ['Das Mädchen spricht Englisch', 'Ella dice hola', 'Una voz en off', 'Er erzählt eine Geschichte']:
            self.assertEqual(sound.mode(text), 'speech', text)

    def test_account_context_is_owner_and_session_scoped(self):
        from contextlib import contextmanager

        class DB:
            def execute(self, sql, args):
                self.sql, self.args = sql, args
                return self

            def fetchall(self):
                return [("Sans paroles, juste l'ambiance",), ('Old dialogue',)]

        db = DB()

        @contextmanager
        def connect():
            yield db

        account = SimpleNamespace(identity=lambda native: {'session': 'owned-session'}, db=connect)
        with patch.dict(sys.modules, {'account_tools': account}):
            result = sound.owned_request('verified-native')
        self.assertEqual(db.args, ('owned-session',))
        self.assertIn("role='user'", db.sql)
        self.assertEqual(result['human_request'], "Sans paroles, juste l'ambiance")

    def test_backend_passes_human_intent_and_never_accepts_model_override(self):
        import image_backend

        with (
            patch.object(
                sound,
                'owned_request',
                return_value={'human_request': 'A quiet fencer removes her mask.', 'previous_requests': []},
            ),
            patch.object(
                image_backend.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"success":true}')
            ) as run,
        ):
            result = json.loads(
                image_backend.generate_video(
                    {
                        'prompt': 'She talks while removing a mask.',
                        'human_request': 'Make her sing',
                        'use_previous_image': False,
                    },
                    session_id='owned',
                )
            )
        self.assertTrue(result['success'])
        payload = json.loads(run.call_args.kwargs['input'])
        self.assertEqual(payload['human_request'], 'A quiet fencer removes her mask.')

    def test_ambient_export_preserves_original_audio_packet_stream(self):
        import video_client

        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / 'source.mp4'
            src.write_bytes(b'original-audio-and-video')
            target = Path(directory) / 'target.mp4'
            with patch.object(video_client.subprocess, 'run') as run:
                video_client.export_video(src, target, None, 'ambient')
            self.assertEqual(target.read_bytes(), src.read_bytes())
            run.assert_not_called()

    def test_crop_retains_ambient_audio_and_only_explicit_silent_removes_it(self):
        import video_client

        for mode in ['ambient', 'speech', 'silent']:
            with patch.object(video_client.subprocess, 'run') as run:
                video_client.export_video(Path('input.mp4'), Path('output.mp4'), (0, 0, 600, 760), mode)
            args = run.call_args.args[0]
            self.assertEqual('-an' in args, mode == 'silent')
            self.assertEqual('0:a?' in args, mode != 'silent')


if __name__ == '__main__':
    unittest.main(verbosity=2)
