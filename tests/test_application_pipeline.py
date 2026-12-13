import json, time, unittest, secrets, asyncio
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
import test_app
import test_features
import app as a
import application_agent as agent
from application_project import validate_bundle

BUNDLE = {
    'title': 'Test app',
    'summary': 'Compteur avec remise à zéro.',
    'dependencies': [],
    'files': [
        {'path': 'src/app.rs', 'content': 'fn main(){}\n#[test]fn known_value(){assert_eq!(2+2,4);}'},
        {'path': 'README.md', 'content': 'Counter example.'},
    ],
}


class PipelineTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def session(self):
        sid = secrets.token_hex(16)
        native = 'application-test-' + sid
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'Test', time.time()),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Crée une application Windows compteur.', '[]', time.time()),
            )
        return sid, native

    def test_route_accepts_creation_but_not_questions_or_quoted_logs(self):
        for text in (
            'tu me fait une application windows ou je peux naviguer dans une fractale de Mandelbrot',
            'Peux-tu me faire une application Windows calculatrice ?',
            'Fait moi une application Windows Tetris',
            'Je voudrais une application Windows de dessin',
        ):
            self.assertTrue(agent.windows_intent(text), text)
        for text in (
            'Est-ce que Rust peut compiler une application Windows ?',
            'je veux savoir comment faire une application Windows',
            'Explique la création d’une application Windows',
            'Crée une application web pour Windows',
            'ARNAUD\nfait moi une application Windows\nASSISTANT\nça ne marche pas',
            'Voici un log : crée une application windows',
        ):
            self.assertFalse(agent.windows_intent(text), text)

    def test_followup_uses_only_latest_owned_application_requirement(self):
        sid, native = self.session()
        with a.db() as db:
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (
                    sid,
                    'user',
                    'Crée une application Windows permettant de naviguer avec zoom dans une fractale de Mandelbrot.',
                    '[]',
                    time.time(),
                ),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'assistant', 'INTERNAL DRAFT MUST NOT BE USED', '[]', time.time()),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', "vas y fait l’application windows", '[]', time.time()),
            )
        _, request = agent.request_text(a.account_tools.identity(native))
        self.assertIn('Mandelbrot', request)
        self.assertNotIn('INTERNAL', request)
        with a.db() as db:
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', 'Crée une application Windows calculatrice.', '[]', time.time()),
            )
        _, request = agent.request_text(a.account_tools.identity(native))
        self.assertEqual(request, 'Crée une application Windows calculatrice.')

    def test_bundle_blocks_traversal_ffi_backend_replacement_and_dependency_path(self):
        for path in ('../secret.rs', '/etc/passwd', 'src/native_canvas.rs', 'build.rs'):
            bad = {**BUNDLE, 'files': [{'path': path, 'content': 'x'}, BUNDLE['files'][1]]}
            with self.assertRaises(ValueError):
                validate_bundle(bad)
        bad = {
            **BUNDLE,
            'dependencies': [{'name': 'danger', 'version': '../other-account', 'features': [], 'windows_only': False}],
        }
        with self.assertRaises(ValueError):
            validate_bundle(bad)

    def test_compiler_feedback_drives_repair_then_single_owned_export(self):
        sid, native = self.session()
        fid = secrets.token_hex(24)
        key = a.DATA / 'tools-bridge.key'
        key.write_text('isolated-test-key')
        self.addCleanup(lambda: key.unlink(missing_ok=True))
        path = a.DATA / 'files' / fid
        path.write_bytes(b'zip')
        with a.db() as db:
            db.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (fid, self.owner, 'application.zip', 'application/zip', 3, time.time()),
            )
        diagnostics = []
        commands = []
        inputs = []

        async def generate(request, previous, feedback, job):
            inputs.append(previous)
            diagnostics.append(feedback)
            return ({**BUNDLE, 'title': 'Broken candidate'} if len(diagnostics) == 3 else BUNDLE), {
                'model': 'Qwen',
                'tokens': {},
            }

        async def terminal(native, command, timeout=120):
            commands.append(command)
            if 'from application_project import apply' not in command:
                return ''
            if len(diagnostics) in (1, 3):
                return json.dumps({'success': False, 'error': 'Rust type mismatch at src/app.rs:12'})
            return json.dumps(
                {
                    'success': True,
                    'archive': '/workspace/test.zip',
                    'model_tests_passed': 1,
                    'tests': {'summary': ['test result: ok. 1 passed; 0 failed']},
                    'binaries': [{'name': 'application.exe'}],
                }
            )

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def post(self, *args, **kwargs):
                return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {'attachment_id': fid})

        reviewer = AsyncMock(
            side_effect=[
                ({'accepted': True, 'issues': ['Missing requested control']}, {'model': 'Qwen', 'tokens': {}}),
                ({'accepted': True, 'scenarios': []}, {'model': 'Qwen', 'tokens': {}}),
                ({'accepted': True, 'scenarios': []}, {'model': 'Qwen', 'tokens': {}}),
            ]
        )
        with (
            patch('native_windows_chat.windows_intent', return_value=False),
            patch.object(agent, 'model', generate),
            patch.object(agent, 'repair', generate),
            patch.object(agent, 'terminal', terminal),
            patch.object(agent, 'review', reviewer),
            patch.object(agent, 'smoke', AsyncMock(side_effect=[ValueError('Invalid review event'), {'passed': True}])),
            patch.object(agent.httpx, 'AsyncClient', return_value=Client()),
        ):
            result = asyncio.run(agent.create({}, native))
            self.assertTrue(result['success'], result)
            self.assertIn('type mismatch', diagnostics[1])
            self.assertEqual(result['report']['attempts'], 4)
            self.assertEqual(inputs[3], BUNDLE)
            self.assertIn('ROLLED BACK', diagnostics[3])
            self.assertEqual(reviewer.await_count, 3)
            self.assertIn('Invalid review event', reviewer.await_args_list[2].args[3])
            again = asyncio.run(agent.create({}, native))
            self.assertEqual(again['attachment_id'], fid)
            self.assertEqual(len(diagnostics), 4)
            self.assertIn('--template canvas', commands[0])
            self.assertNotIn('--template tetris', ' '.join(commands))
        with a.db() as db:
            db.execute('DELETE FROM application_jobs WHERE owner=?', (self.owner,))
            db.execute('DELETE FROM files WHERE id=?', (fid,))
        path.unlink()

    def test_targeted_repair_preserves_unchanged_files_and_rejects_bad_matches(self):
        patched = agent.apply_edits(
            BUNDLE, {'edits': [{'path': 'src/app.rs', 'old': 'fn main(){}', 'new': 'fn main(){println!("ok");}'}]}
        )
        self.assertEqual(patched['files'][1], BUNDLE['files'][1])
        self.assertIn('known_value', patched['files'][0]['content'])
        self.assertNotIn('println!', BUNDLE['files'][0]['content'])
        with self.assertRaises(ValueError):
            agent.apply_edits(BUNDLE, {'edits': [{'path': 'src/app.rs', 'old': 'not current source', 'new': 'x'}]})
        with self.assertRaisesRegex(ValueError, 'response metadata'):
            agent.apply_edits(
                BUNDLE,
                {
                    'edits': [
                        {'path': 'src/app.rs', 'start_line': 1, 'end_line': 0, 'replacement': 'path": "src/app.rs",'}
                    ]
                },
            )

    def test_numbered_repairs_apply_bottom_up_to_the_original_source(self):
        original = {
            **BUNDLE,
            'files': [{'path': 'src/app.rs', 'content': 'one\ntwo\nthree\nfour\n'}, BUNDLE['files'][1]],
        }
        fixed = agent.apply_edits(
            original,
            {
                'edits': [
                    {'path': 'src/app.rs', 'start_line': 2, 'end_line': 2, 'replacement': 'TWO\nNEW'},
                    {'path': 'src/app.rs', 'start_line': 4, 'end_line': 4, 'replacement': 'FOUR'},
                ]
            },
        )
        self.assertEqual(fixed['files'][0]['content'], 'one\nTWO\nNEW\nthree\nFOUR\n')
        self.assertIn('4 | four', agent.source_prompt('requirement', original))

    def test_repair_receives_actual_callback_contract(self):
        captured = []

        async def completion(body, *args):
            captured.append(body)
            return {
                'choices': [
                    {
                        'finish_reason': 'stop',
                        'message': {
                            'content': json.dumps(
                                {
                                    'title': '',
                                    'summary': '',
                                    'edits': [
                                        {
                                            'path': 'src/app.rs',
                                            'start_line': 1,
                                            'end_line': 0,
                                            'replacement': ['// fixed'],
                                        }
                                    ],
                                }
                            )
                        },
                    }
                ]
            }

        with patch.object(agent, 'complete', side_effect=completion), patch.object(agent, 'alive'):
            asyncio.run(agent.repair('Application Windows', BUNDLE, 'compiler diagnostic', {}))
        system = captured[0]['messages'][0]['content']
        self.assertIn('fn draw(&self,c:&Canvas)', system)
        self.assertIn('pub fn create()->Box<dyn CanvasApplication>', system)
        self.assertIn('c.blit(x:i32,y:i32,w:i32,h:i32,pixels:&[u32])', system)

    def test_generated_line_arrays_preserve_code_after_comments(self):
        bundle = {
            **BUNDLE,
            'files': [
                {'path': 'src/app.rs', 'content': ['// a comment', 'pub fn create() {}']},
                {'path': 'README.md', 'content': ['# Application', '', 'Instructions.']},
            ],
        }

        async def completion(*args):
            return {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(bundle)}}]}

        with patch.object(agent, 'complete', side_effect=completion), patch.object(agent, 'alive'):
            result, _ = asyncio.run(agent.model('Application Windows', None, '', {}))
        self.assertEqual(result['files'][0]['content'], '// a comment\npub fn create() {}\n')
        self.assertEqual(result['files'][1]['content'], '# Application\n\nInstructions.\n')

    def test_review_event_separators_are_canonicalized_without_source_changes(self):
        assessment = {'scenarios': [{'events': 'K 49; C 49; K 13'}]}
        commands = []

        async def terminal(native, command, timeout):
            commands.append(command)
            return '{"passed":true}'

        with patch.object(agent, 'terminal', side_effect=terminal):
            result = asyncio.run(agent.smoke('native', '/workspace/applications/test', 'job', assessment))
        self.assertTrue(result['passed'])
        self.assertEqual(assessment['scenarios'][0]['events'], 'K 49\n C 49\n K 13')

    def test_truncated_review_is_retried_without_modifying_application(self):
        bodies = []

        async def completion(body, *args):
            bodies.append(json.loads(json.dumps(body)))
            return {
                'choices': [
                    {
                        'finish_reason': 'length' if len(bodies) == 1 else 'stop',
                        'message': {'content': '{"accepted":true,"issues":[],"scenarios":[]}'},
                    }
                ]
            }

        with patch.object(agent, 'complete', side_effect=completion), patch.object(agent, 'alive'):
            assessment, _ = asyncio.run(agent.review('Application Windows', BUNDLE, {}))
        self.assertTrue(assessment['accepted'])
        self.assertEqual(len(bodies), 2)
        self.assertTrue(bodies[0]['chat_template_kwargs']['enable_thinking'])
        self.assertFalse(bodies[1]['chat_template_kwargs']['enable_thinking'])
        self.assertEqual(bodies[0]['messages'][0], bodies[1]['messages'][0])
        self.assertTrue(bodies[1]['messages'][1]['content'].startswith(bodies[0]['messages'][1]['content']))
        self.assertIn('Functional review was truncated', bodies[1]['messages'][1]['content'])

    def test_requested_keyboard_entry_cannot_be_omitted_from_review(self):
        request = 'Calculatrice Windows avec saisie clavier et souris'
        mouse = {'accepted': True, 'issues': [], 'scenarios': [{'events': 'B 1\nB +\nB 2\nB =\nKEY ESCAPE'}]}
        self.assertIn('keyboard input', agent.coverage_error(request, mouse))
        mouse['scenarios'].append({'events': 'TYPE 12\nB +\nTYPE 3\nKEY ENTER'})
        self.assertIn('FULLY KEYBOARD-ONLY', agent.coverage_error(request, mouse))
        mouse['scenarios'].append({'events': 'TYPE 12+3\nKEY ENTER'})
        self.assertEqual(agent.coverage_error(request, mouse), '')

    def test_repair_does_not_reapply_resolved_test_diagnostics(self):
        feedback = agent.repair_feedback(
            [
                'cargo test failed: left 68 right 67',
                'Functional review rejected: image must be initialized',
                'REPLAY SCENARIOS: keyboard result should be 20; actual 133100',
            ]
        )
        self.assertNotIn('left 68 right 67', feedback)
        self.assertIn('image must be initialized', feedback)
        self.assertIn('actual 133100', feedback)
        self.assertIn('CURRENT numbered source', feedback)

    def test_review_actions_are_typed_before_callback_replay(self):
        action = lambda op, text='', x=0, y=0, value=0: dict(op=op, text=text, x=x, y=y, value=value)
        assessment = {
            'scenarios': [
                {
                    'events': [
                        action('type', '12+34'),
                        action('key', 'ENTER'),
                        action('button', '+'),
                        action('move', x=100, y=200),
                        action('down', x=100, y=200, value=1),
                    ]
                }
            ]
        }
        events = agent.normalize_review_actions(assessment)['scenarios'][0]['events']
        self.assertEqual(events, 'TYPE "12+34"\nKEY ENTER\nB "+"\nM 100 200\nD 100 200 1')
        with self.assertRaises(ValueError):
            agent.normalize_review_actions({'scenarios': [{'events': [action('down', value=0)]}]})

    def test_cancelled_job_closes_inflight_model_request(self):
        closed = []

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def post(self, *args, **kwargs):
                try:
                    await asyncio.Event().wait()
                finally:
                    closed.append(True)

        with (
            patch.object(agent, 'alive', side_effect=[None, ValueError('cancelled')]),
            patch.object(agent.httpx, 'AsyncClient', return_value=Client()),
        ):
            with self.assertRaisesRegex(ValueError, 'cancelled'):
                asyncio.run(
                    agent.complete(
                        {},
                        {'base_url': 'http://127.0.0.1:9', 'api_key': 'test'},
                        {'deadline': time.monotonic() + 10},
                        10,
                    )
                )
        self.assertEqual(closed, [True])

    def test_legacy_builder_reports_only_verified_delivery(self):
        sid, native = self.session()
        fid = secrets.token_hex(24)
        key = a.DATA / 'tools-bridge.key'
        key.write_text('isolated-test-key')
        self.addCleanup(lambda: key.unlink(missing_ok=True))
        artifact = {'id': fid, 'name': 'app.zip', 'mime': 'application/zip', 'size': 10}
        result = {
            'success': True,
            'attachment_id': fid,
            'report': {
                'title': 'App',
                'summary': 'Contrôles clavier.',
                'model_tests_passed': 4,
                'attempts': 1,
                'model_calls': [],
            },
        }

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def post(self, *args, **kwargs):
                return SimpleNamespace(raise_for_status=lambda: None, json=lambda: result)

        def forbidden(*args, **kwargs):
            raise AssertionError('The general Hermes loop must not generate this app')

        with (
            patch('native_windows_chat.windows_intent', return_value=False),
            patch.object(a.httpx, 'AsyncClient', return_value=Client()),
            patch.object(a.chat_stream, 'stream', forbidden),
            patch.object(a.account_tools, 'artifacts', return_value=[artifact]),
            patch('web_image_lookup.record_turn'),
        ):
            reply = self.c.post(
                '/api/sessions/' + sid + '/chat',
                headers=self.h,
                json={
                    'text': 'tu me fait une application windows ou je peux naviguer dans une fractale de Mandelbrot',
                    'files': [],
                    'documents': [],
                },
            )
            self.assertEqual(reply.status_code, 200, reply.text)
            events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith('data: ')]
            final = next(e for e in events if e['type'] == 'complete')
            self.assertEqual(final['stats']['workflow'], 'native_windows_application')
            self.assertEqual(final['files'], [artifact])
            self.assertNotIn('</parameter>', final['text'])
            result = {'success': False, 'error': 'compile failed'}
            reply = self.c.post(
                '/api/sessions/' + sid + '/chat',
                headers=self.h,
                json={'text': 'Crée une application Windows calculatrice', 'files': [], 'documents': []},
            )
            events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith('data: ')]
            final = next(e for e in events if e['type'] == 'complete')
            self.assertEqual(final['files'], [])
            self.assertIn('Aucun exécutable', final['text'])


if __name__ == '__main__':
    unittest.main()
