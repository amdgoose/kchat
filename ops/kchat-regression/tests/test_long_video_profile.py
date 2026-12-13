import ast, contextlib, importlib.util, io, json, secrets, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
import video_requests as p
import sequence_client as c


class LongVideo(unittest.TestCase):
    def test_both_blind_recognizers_reject_missing_words_without_crashing(self):
        import dialogue_check as d
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / 'report.json'
            spec = {
                'audio': 'owned-fixture.wav',
                'language': 'fr',
                'text': 'Bonjour tout le monde',
                'report': str(report),
            }

            class Whisper:
                def __init__(self, *args, **kw):
                    pass

                def transcribe(self, *args, **kw):
                    return ([SimpleNamespace(text='Bonjour', words=[])], None)

            def execute(argv, **kwargs):
                if '--turbo' in argv:
                    fallback = json.loads(kwargs['input'])
                    Path(fallback['report']).write_text(
                        json.dumps({'ok': False, 'match': None, 'transcript': 'Bonjour'})
                    )
                    return SimpleNamespace(returncode=2)
                return SimpleNamespace(returncode=1)

            with (
                patch.dict(sys.modules, {'faster_whisper': SimpleNamespace(WhisperModel=Whisper)}),
                patch.object(d.subprocess, 'run', side_effect=execute),
                patch.object(sys, 'stdin', io.StringIO(json.dumps(spec))),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                with self.assertRaises(SystemExit) as rejected:
                    d.main()
                self.assertEqual(rejected.exception.code, 2)
            result = json.loads(report.read_text())
            self.assertFalse(result['ok'])
            self.assertIsNone(result['match'])
            self.assertFalse(result['fallback']['ok'])

    def test_paragraphs_and_sentence_boundaries_preserve_all_words(self):
        import video_dialogue as d

        text = 'Bonjour, notre voix reste claire et naturelle. Nous allons poursuivre cette longue presentation avec le meme personnage.'
        parts = d.split_script(text, 2)
        self.assertEqual(' '.join(parts), text)
        self.assertTrue(parts[0].endswith('.'))
        paragraphs = [
            'La voix reste claire pendant cette presentation.',
            'Le visage reste identique pendant notre demonstration.',
        ]
        self.assertEqual(d.split_script('\n\n'.join(paragraphs), 2), paragraphs)
        old = {
            'text': text,
            'language': 'fr',
            'parts': [
                'Bonjour, notre voix reste claire et naturelle. Nous allons',
                'poursuivre cette longue presentation avec le meme personnage.',
            ],
        }
        with patch.object(d, 'split_script', side_effect=AssertionError('Must not replan saved work')):
            self.assertEqual(d.admitted_plan(text, 'fr', 2, saved=old), old)
        with self.assertRaises(ValueError):
            d.admitted_plan(text + ' extra', 'fr', 2, saved=old)

    def test_cpu_stages_cancel_and_stop_their_owned_child(self):
        import test_features
        import video_sequences as v

        for stopping in (False, True):
            with tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                stop = threading.Event()
                row = {'id': 'a' * 32}
                if stopping:
                    stop.set()
                else:
                    (folder / 'cancel').touch()
                real = v.subprocess.Popen
                children = []

                def launch(*args, **kwargs):
                    child = real(*args, **kwargs)
                    children.append(child)
                    return child

                with (
                    (folder / 'log').open('w') as log,
                    patch.object(v, 'folder', return_value=folder),
                    patch.object(v.subprocess, 'Popen', side_effect=launch),
                ):
                    with self.assertRaises(v.WorkerStopped if stopping else InterruptedError):
                        v.cpu_stage([sys.executable, '-c', 'import time; time.sleep(30)'], row, stop, log, 60)
                self.assertIsNotNone(children[0].poll())

    def test_studio_accepts_twentieth_owned_key_without_path_escape(self):
        source = Path(__file__).parent / 'studio_app.py'
        if not source.exists():
            source = Path('/home/arnaud/Arnaud/AI/ltx25-studio/app.py')
        tree = ast.parse(source.read_text())
        node = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == 'valid_sequence_key')
        namespace = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
        valid = namespace['valid_sequence_key']
        jid = 'a' * 32
        for i in range(20):
            self.assertTrue(valid(jid + '-' + str(i)))
        for suffix in ('20', '99', '01', '-1', '../1', '1/x'):
            self.assertFalse(valid(jid + '-' + suffix))
        self.assertFalse(valid(None))

    def test_duration_policy_and_internal_context(self):
        self.assertEqual(len(p.LONG_DURATIONS), 19)
        for value in (7, 14, 35, 70, 133, 140):
            self.assertTrue(p.valid_duration(value))
        for value in (True, 0, 8, 139, 141, 147, 140.0):
            self.assertFalse(p.valid_duration(value))
        for text in (
            'Video de 140 secondes, troncons de 7 secondes.',
            'Make a 140-second video with a cut at 7 seconds.',
            'cent quarante secondes',
        ):
            self.assertEqual(p.resolve(text), 140)
        with self.assertRaises(ValueError):
            p.resolve('140 secondes ou 70 secondes')
        self.assertGreater(p.file_budget(140), 140 * 900_000)
        self.assertLessEqual(p.file_budget(140), 160 * 1024 * 1024)
        self.assertGreater(p.generation_timeout(140), 20 * 230)
        self.assertGreater(p.merge_timeout(140), 240)
        self.assertGreater(p.speech_timeout(140), 240)

    def test_restart_skips_finished_segments_and_reaches_index_19(self):
        import gradio_client, video_audio

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = secrets.token_hex(16)
            folder = root / job
            folder.mkdir()
            studio = root / 'studio'
            (studio / 'outputs').mkdir(parents=True)
            # An admitted legacy plan must keep its original API/cache inputs.
            (folder / 'manifest.json').write_text(json.dumps({'segments': [], 'crop': None}))
            fixture = root / 'fixture.mp4'
            fixture.write_bytes(b'isolated serialized API fixture')
            seen = []
            fail = [True]

            class Result:
                def done(self):
                    return True

                def result(self):
                    return [str(fixture)]

            class Client:
                def __init__(self, *args, **kw):
                    pass

                def submit(self, prompt, image, previous, seed, key, **kw):
                    index = int(key.rsplit('-', 1)[1])
                    seen.append(index)
                    if index == 5 and fail[0]:
                        raise RuntimeError('simulated client restart')
                    out = studio / 'outputs' / ('kchat-sequence-' + key)
                    out.mkdir(exist_ok=True)
                    (out / ('retake-full.mp4' if index else 'first-full.mp4')).write_bytes(b'raw fixture')
                    return Result()

            args = {
                'directory': str(folder),
                'job': job,
                'duration': 140,
                'prompt': 'A lake with audible water',
                'seed': 123,
                'audio_required': True,
            }
            with (
                patch.object(c, 'STUDIO', studio),
                patch.object(c, 'validate'),
                patch.object(video_audio, 'validate'),
                patch.object(gradio_client, 'Client', Client),
                patch.object(gradio_client, 'handle_file', lambda x: x),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                with patch.object(sys, 'stdin', io.StringIO(json.dumps(args))):
                    with self.assertRaisesRegex(RuntimeError, 'restart'):
                        c.main()
                saved = json.loads((folder / 'manifest.json').read_text())
                self.assertEqual(len(saved['segments']), 5)
                fail[0] = False
                seen.clear()
                with patch.object(sys, 'stdin', io.StringIO(json.dumps(args))):
                    c.main()
            self.assertEqual(seen, list(range(5, 20)))
            saved = json.loads((folder / 'manifest.json').read_text())
            self.assertEqual(len(saved['segments']), 20)
            self.assertEqual(saved['segments'][19]['source_in_frames'], 25)
