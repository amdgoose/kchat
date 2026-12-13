import hashlib
import io
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
import types
import zipfile
import subprocess

from native_windows import Store, fingerprint
from native_recipes import GENERIC, profile_for, validate_sources, dotnet_projects
import native_windows_chat as chat
from test_native_windows import pe_fixture


def sources(profile):
    return {
        'cpp-cmake': {'CMakeLists.txt': 'project(app)'},
        'rust-cargo': {'Cargo.toml': '[package]', 'src/main.rs': 'fn main() {}'},
        'csharp-dotnet': {'App.csproj': '<Project/>', 'Tests/Tests.csproj': '<Project/>'},
    }[profile]


class GenericTests(unittest.TestCase):
    def test_observed_dotnet_configuration_errors_require_source_changes(self):
        from native_windows import source_failure

        for code in ('NETSDK1022', 'NETSDK1151', 'NU1201'):
            self.assertTrue(
                source_failure(
                    {
                        'state': 'failed',
                        'diagnostic': 'App.csproj : error ' + code + ': incompatible project configuration',
                    }
                )
            )
        self.assertFalse(
            source_failure(
                {'state': 'failed', 'diagnostic': 'error NU1301: Unable to load service index; network unavailable'}
            )
        )

    def validation_fixture(self, rounds=2, expired=False):
        # Synthetic metadata fixture: this unit test does not compile Windows.
        p = self.store.create(
            'alice', 's', 'Native C++ area', 'validation', profile='cpp-cmake', files=sources('cpp-cmake')
        )
        bid = p['build']['id']
        runtime = {'executable_sha256': 'a' * 64}
        with self.store.db() as db:
            db.execute(
                "UPDATE builds SET state='succeeded',artifact_sha256=?,report=? WHERE id=?",
                ('b' * 64, json.dumps({'native_runtime': runtime}), bid),
            )
            db.execute(
                "UPDATE native_flows SET state='succeeded',rounds=?,deadline=? WHERE project=?",
                (rounds, __import__('time').time() + (-1 if expired else 3600), p['id']),
            )
            flow = dict(db.execute('SELECT * FROM native_flows WHERE project=?', (p['id'],)).fetchone())
        return p, bid, flow, {'success': False, 'failures': ["3*4 expected 12, actual Entrees invalides"], **runtime}

    def test_independent_failure_reenters_same_bounded_cycle_and_is_idempotent(self):
        p, bid, old, report = self.validation_fixture(rounds=5)
        for _ in range(2):
            result = self.store.validation_failure('alice', p['id'], bid, 'b' * 64, report)
            self.assertEqual(result['build']['state'], 'failed')
            self.assertIn('NATIVE_FUNCTIONAL_ERROR', result['build']['diagnostic'])
        with self.store.db() as db:
            flow = dict(db.execute('SELECT * FROM native_flows WHERE project=?', (p['id'],)).fetchone())
            self.assertEqual(db.execute('SELECT COUNT(*) FROM native_validation_failures').fetchone()[0], 1)
        for key in ('generation', 'rounds', 'max_rounds', 'deadline', 'last_build'):
            self.assertEqual(flow[key], old[key])
        self.assertEqual(flow['state'], 'building')
        with self.assertRaises(ValueError):
            self.store.build('alice', p['id'])

    def test_validation_feedback_rejects_other_owners_hashes_success_and_stale_sources(self):
        p, bid, old, report = self.validation_fixture()
        with self.assertRaises(LookupError):
            self.store.validation_failure('other', p['id'], bid, 'b' * 64, report)
        with self.assertRaises(ValueError):
            self.store.validation_failure('alice', p['id'], bid, 'c' * 64, report)
        with self.assertRaises(ValueError):
            self.store.validation_failure('alice', p['id'], bid, 'b' * 64, {**report, 'executable_sha256': 'c' * 64})
        with self.assertRaises(ValueError):
            self.store.validation_failure('alice', p['id'], bid, 'b' * 64, {**report, 'success': True})
        self.store.update('alice', p['id'], 1, {'main.cpp': 'new source'})
        with self.assertRaises(ValueError):
            self.store.validation_failure('alice', p['id'], bid, 'b' * 64, report)

    def test_expired_validation_retracts_success_without_restarting_its_budget(self):
        p, bid, old, report = self.validation_fixture(expired=True)
        result = self.store.validation_failure('alice', p['id'], bid, 'b' * 64, report)
        self.assertEqual(result['auto_repair']['state'], 'stopped')
        self.assertEqual(result['auto_repair']['deadline'], old['deadline'])

    def test_managed_validation_is_bound_to_application_dll_not_only_apphost(self):
        p, bid, old, report = self.validation_fixture()
        with self.store.db() as db:
            db.execute("UPDATE projects SET profile='csharp-dotnet' WHERE id=?", (p['id'],))
            db.execute(
                'UPDATE builds SET report=? WHERE id=?',
                (
                    json.dumps(
                        {'native_runtime': {'executable_sha256': 'a' * 64, 'managed_application_sha256': 'd' * 64}}
                    ),
                    bid,
                ),
            )
        with self.assertRaises(ValueError):
            self.store.validation_failure('alice', p['id'], bid, 'b' * 64, report)
        with self.assertRaises(ValueError):
            self.store.validation_failure(
                'alice', p['id'], bid, 'b' * 64, {**report, 'managed_application_sha256': 'e' * 64}
            )
        self.assertEqual(
            self.store.validation_failure(
                'alice', p['id'], bid, 'b' * 64, {**report, 'managed_application_sha256': 'd' * 64}
            )['build']['state'],
            'failed',
        )

    def test_native_intent_accepts_coordinated_exclusions_of_web_platforms(self):
        for exclusion in (
            'sans WPF ni WinForms ni WebView',
            'sans WPF, WinForms ni WebView',
            'sans navigateur ni electron',
            'sans interface web',
            'pas de WebView',
        ):
            prompt = 'Cree et compile une application Windows native C# Win32 ' + exclusion
            self.assertTrue(chat.windows_intent(prompt), exclusion)
            self.assertTrue(chat.wants_build(prompt), exclusion)
        self.assertFalse(chat.windows_intent('Cree une application web pour Windows'))

    def test_negative_calculator_starter_reference_keeps_generic_contract(self):
        from native_recipes import acceptance_profile

        for text in (
            'Pas de modèle calculatrice, pas de reprise existante.',
            'aucun modele de calculatrice',
            'sans socle de calculatrice',
            'pas de calculatrice',
            'sans calculator',
        ):
            self.assertEqual(acceptance_profile('csharp-dotnet', text, 'csurface'), '')
        self.assertEqual(
            acceptance_profile('csharp-dotnet', 'Clone la calculatrice sans modèle calculatrice', 'other'),
            'calculator-basic-v1',
        )
        self.assertEqual(acceptance_profile('csharp-dotnet', 'Sans socle calculatrice', 'kcalc'), 'calculator-basic-v1')
        self.assertEqual(acceptance_profile('csharp-dotnet', 'Clone calc.exe', 'other'), 'calculator-basic-v1')

    def rea_handoff_fixture(self, text):
        import hashlib
        import sqlite3

        root = Path(self.temp.name)
        fid = 'a' * 48
        (root / 'files').mkdir(exist_ok=True)
        (root / 'files' / fid).write_bytes(b'owned REA target')
        digest = hashlib.sha256(b'owned REA target').hexdigest()
        with closing(sqlite3.connect(root / 'accounts.sqlite3')) as db, db:
            db.executescript(
                'CREATE TABLE sessions(id TEXT,owner TEXT,native TEXT); CREATE TABLE messages(id INTEGER,session TEXT,role TEXT,content TEXT,files TEXT); CREATE TABLE files(id TEXT,owner TEXT);'
            )
            db.execute('INSERT INTO sessions VALUES (?,?,?)', ('rea', 'alice', 'native-rea'))
            db.execute(
                'INSERT INTO messages VALUES (?,?,?,?,?)',
                (42, 'rea', 'user', text, json.dumps([{'id': fid, 'mime': 'application/x-kchat-analysis-target'}])),
            )
            db.execute('INSERT INTO files VALUES (?,?)', (fid, 'alice'))
        proof = {
            'evidence_id': 'ev_real',
            'subject': {'name': 'calc.exe', 'digest': {'sha256': digest}},
            'operation': 'binary_overview',
            'normalized_result': {'procedure_count': 61},
        }
        history = root / 'hermes.db'
        with closing(sqlite3.connect(history)) as db, db:
            db.executescript(
                'CREATE TABLE messages(session_id TEXT,role TEXT,content TEXT,tool_name TEXT,tool_calls TEXT,tool_call_id TEXT);'
            )
            db.execute(
                'INSERT INTO messages(session_id,role,content,tool_name) VALUES (?,?,?,?)',
                ('native-rea', 'user', text, None),
            )
            db.execute(
                'INSERT INTO messages(session_id,role,content,tool_name) VALUES (?,?,?,?)',
                (
                    'native-rea',
                    'tool',
                    json.dumps({'success': True, 'result': {'structuredContent': proof}}),
                    'kchat_rea',
                ),
            )
        return history, proof

    def test_rea_final_handoff_creates_empty_project_once_with_real_evidence(self):
        text = '/REA Recree une application Windows C++ nommee kcalc depuis un projet vide ; explique la limite du lanceur.'
        history, proof = self.rea_handoff_fixture(text)
        for _ in range(2):
            final = chat.reconcile(self.temp.name, 'alice', 'rea', 42, text, history=history, native='native-rea')
            self.assertIn('arrière-plan', final)
        projects = self.store.list('alice')
        self.assertEqual(len(projects), 1)
        p = projects[0]
        self.assertEqual(p['profile'], 'cpp-cmake')
        self.assertEqual(self.store.files('alice', p['id']), {})
        self.assertEqual(p['revision'], 1)
        self.assertIsNone(p['source_seed'])
        self.assertIn(proof['evidence_id'], p['request'])
        self.assertEqual(p['requirements']['human_request'], text)
        self.assertEqual(p['auto_repair']['max_rounds'], 5)

    def test_rea_handoff_rejects_other_owner_stale_evidence_and_false_claim(self):
        import sqlite3

        text = '/REA Recree une application Windows C++ depuis ce fichier.'
        history, _ = self.rea_handoff_fixture(text)
        self.assertIsNone(chat.reconcile(self.temp.name, 'bob', 'rea', 42, text, history=history, native='native-rea'))
        with closing(sqlite3.connect(history)) as db, db:
            db.execute(
                'INSERT INTO messages(session_id,role,content,tool_name) VALUES (?,?,?,?)',
                ('native-rea', 'user', text, None),
            )
            db.execute(
                'INSERT INTO messages(session_id,role,content,tool_name) VALUES (?,?,?,?)',
                ('native-rea', 'assistant', 'Le projet est cree et les tests passes.', None),
            )
        final = chat.reconcile(self.temp.name, 'alice', 'rea', 42, text, history=history, native='native-rea')
        self.assertIn('aucune preuve REA', final)
        self.assertEqual(self.store.list('alice'), [])

    def test_rea_handoff_binds_owned_target_hash_and_no_compile_intent(self):
        import sqlite3

        text = '/REA Recree une application Windows C++ depuis ce fichier.'
        history, proof = self.rea_handoff_fixture(text)
        proof['subject']['digest']['sha256'] = 'b' * 64
        with closing(sqlite3.connect(history)) as db, db:
            db.execute(
                "UPDATE messages SET content=? WHERE role='tool'",
                (json.dumps({'success': True, 'result': {'structuredContent': proof}}),),
            )
        final = chat.reconcile(self.temp.name, 'alice', 'rea', 42, text, history=history, native='native-rea')
        self.assertIn('aucune preuve REA', final)
        self.assertEqual(self.store.list('alice'), [])
        self.assertIsNone(
            chat.ensure_draft(self.temp.name, 'alice', 'rea', 42, text + ' Sans compiler.', history, 'native-rea')
        )

    def test_explicit_empty_sources_and_secondary_explanation_keep_build_intent(self):
        for text in (
            'Cree kcalc Windows C# depuis un projet reellement vide ; explique la limite du lanceur.',
            'Recree calc.exe Windows C# sans socle WPF.',
            'Cree Windows Rust sans sources preparees.',
        ):
            self.assertTrue(chat.windows_intent(text))
            self.assertTrue(chat.empty_source_intent(text))
        self.assertFalse(chat.windows_intent('Explique comment creer une application Windows C++'))
        self.assertFalse(chat.windows_intent('Pourquoi creer une application Windows'))

    def test_human_name_supports_named_and_french_adjectives(self):
        from native_recipes import requested_name

        for phrase in (
            'nommée kcalc',
            'nommee kcalc',
            'nommé kcalc',
            'appelée kcalc',
            'appelee kcalc',
            'named kcalc',
            "doit s’appeler kcalc",
            'nom: kcalc',
        ):
            self.assertEqual(requested_name('Une application Windows ' + phrase), 'kcalc', phrase)
        self.assertEqual(requested_name('application Windows normale'), '')

    def test_empty_csharp_tool_ignores_starter_and_foreground_source_tree(self):
        import sqlite3

        text = '/REA Cree kcalc Windows C# depuis un projet vide, sans socle.'
        self.rea_handoff_fixture(text)
        account = types.SimpleNamespace(
            DATA=self.temp.name,
            identity=lambda _: {'id': 'alice', 'session': 'rea'},
            db=lambda: closing(sqlite3.connect(Path(self.temp.name) / 'accounts.sqlite3')),
        )
        with (
            patch.dict(
                sys.modules, {'account_tools': account, 'agent_jobs': types.SimpleNamespace(guard=lambda *a: None)}
            ),
            patch.object(chat, 'note_turn'),
            patch('native_calculator.for_attachments', side_effect=AssertionError('Starter forbidden')),
        ):
            result = chat.tool(
                {'action': 'create', 'profile': 'csharp-dotnet', 'title': 'kcalc', 'files': sources('csharp-dotnet')},
                'native',
            )
        self.assertEqual(result['revision'], 1)
        self.assertIsNone(result['source_seed'])
        self.assertEqual(self.store.files('alice', result['id']), {})
        self.assertEqual(result['build']['phase'], 'Génération initiale des sources')

    def test_rea_clipped_envelope_keeps_complete_evidence_text(self):
        import sqlite3

        text = '/REA Recree une application Windows C++ depuis ce fichier.'
        history, proof = self.rea_handoff_fixture(text)
        envelope = json.dumps({'content': [{'type': 'text', 'text': json.dumps(proof)}]})
        with closing(sqlite3.connect(history)) as db, db:
            db.execute(
                "UPDATE messages SET content=? WHERE role='tool'",
                (json.dumps({'success': True, 'result': {'excerpt': envelope[:-1] + ', clipped', 'truncated': True}}),),
            )
        digests = [proof['subject']['digest']['sha256']]
        self.assertEqual(chat.rea_evidence(history, 'native-rea', text, digests)[0]['evidence_id'], 'ev_real')

    def test_rea_gateway_evidence_requires_matching_real_tool_call(self):
        import sqlite3

        text = '/REA Recree une application Windows C++ depuis ce fichier.'
        history, proof = self.rea_handoff_fixture(text)
        with closing(sqlite3.connect(history)) as db, db:
            db.execute("DELETE FROM messages WHERE role='tool'")
            call = {
                'id': 'gateway-rea',
                'function': {
                    'name': 'kchat_hermes',
                    'arguments': json.dumps(
                        {'action': 'call', 'name': 'kchat_rea', 'args': {'action': 'call', 'tool': 'binary_overview'}}
                    ),
                },
            }
            db.execute(
                'INSERT INTO messages(session_id,role,tool_calls) VALUES (?,?,?)',
                ('native-rea', 'assistant', json.dumps([call])),
            )
            db.execute(
                'INSERT INTO messages(session_id,role,tool_name,tool_call_id,content) VALUES (?,?,?,?,?)',
                (
                    'native-rea',
                    'tool',
                    'kchat_hermes',
                    'unrelated',
                    json.dumps({'success': True, 'result': {'structuredContent': proof}}),
                ),
            )
        digests = [proof['subject']['digest']['sha256']]
        self.assertEqual(chat.rea_evidence(history, 'native-rea', text, digests), [])
        with closing(sqlite3.connect(history)) as db, db:
            db.execute("UPDATE messages SET tool_call_id='gateway-rea' WHERE role='tool'")
        self.assertEqual(chat.rea_evidence(history, 'native-rea', text, digests)[0]['evidence_id'], 'ev_real')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.store.provision('vm', ['alice'], 'x' * 48)
        self.worker = self.store.authenticate('x' * 48)

    def claim(self, profiles=GENERIC):
        return self.store.claim(self.worker, {'platform': 'windows', 'profiles': list(profiles)})

    def test_named_native_executable_is_preserved_and_ambiguous_outputs_rejected(self):
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parent.parent / 'windows_worker'), *sys.path]):
            from generic_builder import GenericBuilder
        out = Path(self.temp.name) / 'publish'
        out.mkdir()
        runner = types.SimpleNamespace(
            run=lambda command, **kwargs: subprocess.run(command, check=True, capture_output=True)
        )
        target = out / 'surface.exe'
        target.write_bytes(b'native bytes')
        GenericBuilder.publish_executable(runner, out, 'surface.exe')
        self.assertEqual(target.read_bytes(), b'native bytes')
        source = out / 'app.exe'
        source.write_bytes(b'ambiguous')
        with self.assertRaises(subprocess.CalledProcessError):
            GenericBuilder.publish_executable(runner, out, 'surface.exe')
        self.assertEqual(target.read_bytes(), b'native bytes')
        self.assertEqual(source.read_bytes(), b'ambiguous')
        target.unlink()
        GenericBuilder.publish_executable(runner, out, 'surface.exe')
        self.assertEqual(target.read_bytes(), b'ambiguous')
        self.assertFalse(source.exists())

    def test_compiler_errors_survive_a_long_warning_tail(self):
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parent.parent / 'windows_worker'), *sys.path]):
            from generic_builder import GenericBuilder
        log = Path(self.temp.name) / 'compiler.log'
        log.write_text('App/Main.cs(2,3): error CS0103: MissingSymbol\n' + ('warning CS8625: nullable detail\n' * 3000))
        self.assertNotIn('MissingSymbol', log.read_text()[-24000:])
        runner = object.__new__(GenericBuilder)
        runner.log = log
        runner.summarize_errors(RuntimeError('Command failed'))
        self.assertIn('error CS0103: MissingSymbol', runner.tail())
        self.assertLess(len(runner.tail()), 25000)

    def test_cargo_declared_binary_can_keep_the_human_name(self):
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parent.parent / 'windows_worker'), *sys.path]):
            from generic_builder import cargo_binary
        root = Path(self.temp.name)
        package = {
            'manifest_path': str(root / 'Cargo.toml'),
            'targets': [{'name': 'humanname', 'kind': ['bin']}, {'name': 'core', 'kind': ['lib']}],
        }
        self.assertEqual(cargo_binary({'packages': [package]}, root, 'humanname'), 'humanname')
        package['targets'].append({'name': 'helper', 'kind': ['bin']})
        with self.assertRaises(ValueError):
            cargo_binary({'packages': [package]}, root, 'unknown')
        self.assertEqual(cargo_binary({'packages': [package]}, root, 'humanname'), 'humanname')
        package['targets'].append({'name': 'app', 'kind': ['bin']})
        self.assertEqual(cargo_binary({'packages': [package]}, root, 'humanname'), 'app')
        with self.assertRaises(ValueError):
            cargo_binary({'packages': []}, root)

    def test_archiving_preserves_sources_and_flow_budget_and_is_owner_scoped(self):
        p = self.store.create(
            'alice', 's', 'Windows C++', 'archive-test', profile='cpp-cmake', files=sources('cpp-cmake')
        )
        with self.assertRaises(ValueError):
            self.store.archive('alice', p['id'])
        with self.assertRaises(LookupError):
            self.store.archive('bob', p['id'])
        self.store.cancel('alice', p['id'])
        before = self.store.status('alice', p['id'])
        files = self.store.files('alice', p['id'])
        archived = self.store.archive('alice', p['id'])
        self.assertTrue(archived['archived'])
        self.assertEqual(archived['auto_repair'], before['auto_repair'])
        self.assertEqual(archived['build'], before['build'])
        self.assertEqual(self.store.files('alice', p['id']), files)
        self.assertEqual(self.store.list('alice'), [])
        self.assertEqual(len(self.store.list('alice', include_archived=True)), 1)
        with self.assertRaises(ValueError):
            self.store.build('alice', p['id'])
        with self.assertRaises(ValueError):
            self.store.update('alice', p['id'], 1, {'README.txt': 'new'})
        restored = Store(self.temp.name).archive('alice', p['id'], False)
        self.assertFalse(restored['archived'])
        self.assertEqual(restored['auto_repair'], before['auto_repair'])
        self.assertEqual(restored['revision'], before['revision'])

    def test_archive_releases_active_slot_but_does_not_bypass_restore_limit(self):
        projects = [
            self.store.create('alice', 's', 'Windows C++', 'slot-' + str(n), profile='cpp-cmake') for n in range(30)
        ]
        with self.assertRaises(ValueError):
            self.store.create('alice', 's', 'Windows C++', 'over', profile='cpp-cmake')
        self.store.archive('alice', projects[0]['id'])
        self.store.create('alice', 's', 'Windows C++', 'new-slot', profile='cpp-cmake')
        with self.assertRaises(ValueError):
            self.store.archive('alice', projects[0]['id'], False)
        self.assertEqual(len(self.store.list('alice')), 30)
        self.assertEqual(len(self.store.list('alice', include_archived=True)), 31)
        self.assertEqual(self.store.files('alice', projects[0]['id']), {})

    def test_archive_chat_commands_require_explicit_project_and_can_list_history(self):
        p = self.store.create('alice', 's', 'Windows C++', 'archive-command', profile='cpp-cmake')
        self.assertEqual(chat.parse('/native archive ' + p['id'])['action'], 'archive')
        with self.assertRaises(ValueError):
            chat.execute(self.temp.name, 'alice', 's', chat.parse('/native archive'), 't')
        text = chat.execute(self.temp.name, 'alice', 's', chat.parse('/native archive ' + p['id']), 't')
        self.assertIn('/native unarchive ' + p['id'], text)
        self.assertIn(p['id'], chat.execute(self.temp.name, 'alice', 's', chat.parse('/native archives'), 't'))

    def test_draft_requires_sources_and_survives_restart(self):
        p = self.store.create('alice', 's', 'REA C++ Windows', 'one', profile='cpp-cmake')
        self.assertIsNone(p['build'])
        self.assertIsNone(self.claim())
        with self.assertRaises(ValueError):
            self.store.build('alice', p['id'])
        self.store.update('alice', p['id'], 1, sources('cpp-cmake'))
        restarted = Store(self.temp.name)
        restarted.build('alice', p['id'])
        self.assertEqual(self.claim()['revision'], 2)
        self.assertIn('MSVC', restarted.status('alice', p['id'])['contract'])

    def test_native_calculator_seed_is_a_complete_renamable_source_tree(self):
        from native_calculator import starter
        from native_recipes import executable_name

        files = starter('kcalc')
        validate_sources('csharp-dotnet', files)
        self.assertEqual(executable_name('csharp-dotnet', files, 'kcalc'), 'kcalc.exe')
        self.assertNotIn('PackageReference', files['Tests/Tests.csproj'])
        self.assertIn('CalculatorEngine.cs', files['Tests/Tests.csproj'])
        self.assertIn('Scientific/programmer/converter modes are not included', files['README-native.txt'])

    def test_empty_automatic_draft_is_durable_and_hands_off_only_its_own_turn(self):
        p = self.store.create('alice', 's', 'Windows C++', 'auto-draft', profile='cpp-cmake')
        self.store.record_turn('alice', 's', 42, p['id'], 'create', 1)
        final = chat.reconcile(self.temp.name, 'alice', 's', 42, 'Crée une application Windows C++.')
        current = Store(self.temp.name).status('alice', p['id'])
        self.assertEqual(current['build']['phase'], 'Génération initiale des sources')
        self.assertEqual(current['auto_repair']['state'], 'building')
        self.assertIsNone(self.claim())
        self.assertIn('arrière-plan', final)
        self.assertTrue(chat.generation_handoff(self.temp.name, 'alice', 's', 42))
        self.assertFalse(chat.generation_handoff(self.temp.name, 'alice', 's', 43))
        self.assertFalse(chat.generation_handoff(self.temp.name, 'bob', 's', 42))
        self.store.cancel('alice', p['id'])
        self.assertFalse(chat.generation_handoff(self.temp.name, 'alice', 's', 42))

    def test_failed_resume_requests_source_repair_and_never_requeues_unchanged_code(self):
        p = self.store.create(
            'alice', 's', 'native WPF', 'repair', profile='csharp-dotnet', files=sources('csharp-dotnet')
        )
        job = self.claim(['csharp-dotnet'])
        self.store.finish(
            self.worker,
            job['id'],
            job['lease'],
            False,
            {},
            'App.xaml(4,43): error : MC3000: missing Application close tag',
        )
        with self.assertRaisesRegex(ValueError, 'déjà échoué'):
            self.store.build('alice', p['id'])
        # While an automatic cycle owns the failure, resume never starts a second repair.
        self.assertIsNone(chat.repair_request(self.temp.name, 'alice', {'action': 'resume', 'project': p['id']}))
        with self.store.db() as db:
            db.execute("UPDATE native_flows SET state='stopped' WHERE project=?", (p['id'],))
        instruction = chat.repair_request(self.temp.name, 'alice', {'action': 'resume', 'project': p['id']})
        self.assertIn(p['id'], instruction)
        self.assertIn('update(expected_revision)', instruction)
        self.assertTrue(chat.wants_build('/native resume ' + p['id']))
        with self.assertRaises(LookupError):
            chat.repair_request(self.temp.name, 'bob', {'action': 'resume', 'project': p['id']})
        self.assertIsNone(chat.repair_request(self.temp.name, 'alice', {'action': 'status', 'project': p['id']}))
        unchanged = self.store.update('alice', p['id'], 1, sources('csharp-dotnet'))
        self.assertEqual(unchanged['revision'], 1)
        corrected = self.store.update('alice', p['id'], 1, {'App.xaml': '<Application/>'})
        self.assertEqual(self.store.build('alice', p['id'])['build']['revision'], corrected['revision'])

    def test_infrastructure_failure_can_retry_and_status_never_claims_active_correction(self):
        p = self.store.create('alice', 's', 'native C++', 'infra', profile='cpp-cmake', files=sources('cpp-cmake'))
        job = self.claim(['cpp-cmake'])
        self.store.finish(
            self.worker,
            job['id'],
            job['lease'],
            False,
            {},
            'warning CS0109: redundant new\nNetwork connection timed out',
        )
        final = chat.render(self.store.status('alice', p['id']))
        self.assertIn(
            'Correction automatique 0/' + str(self.store.status('alice', p['id'])['auto_repair']['max_rounds']), final
        )
        self.assertEqual(self.store.build('alice', p['id'])['build']['state'], 'queued')

    def test_xaml_compile_preflight_reports_truncated_xml_without_losing_draft(self):
        files = dict(sources('csharp-dotnet'), **{'App.xaml': '<Application>'})
        p = self.store.create('alice', 's', 'WPF draft', 'xml', profile='csharp-dotnet')
        p = self.store.update('alice', p['id'], 1, files)
        result = self.store.build('alice', p['id'])
        self.assertIn('App.xaml : XML invalide', result['build']['diagnostic'])
        self.assertEqual(self.store.files('alice', p['id'])['App.xaml'], '<Application>')
        self.assertEqual(result['build']['state'], 'failed')
        self.assertEqual(result['auto_repair']['state'], 'building')

    def test_xaml_compile_preflight_rejects_repeated_style_triggers(self):
        files = dict(
            sources('csharp-dotnet'),
            **{
                'MainWindow.xaml': '<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"><Style><Style.Triggers/><Style.Triggers/></Style></Window>'
            },
        )
        with self.assertRaisesRegex(ValueError, 'MainWindow.xaml : plusieurs Style.Triggers'):
            validate_sources('csharp-dotnet', files)
        files['MainWindow.xaml'] = files['MainWindow.xaml'].replace(
            '<Style.Triggers/><Style.Triggers/>', '<Style.Triggers/>'
        )
        validate_sources('csharp-dotnet', files)

    def test_calculator_gate_is_bound_to_build_and_rejects_missing_or_wrong_app_proof(self):
        from native_recipes import CALCULATOR_CHECKS, acceptance_profile

        self.assertEqual(acceptance_profile('cpp-cmake', 'a calculator'), '')
        p = self.store.create(
            'alice',
            's',
            'Crée une calculatrice Windows.',
            'calculator-gate',
            profile='csharp-dotnet',
            files=sources('csharp-dotnet'),
        )
        job = self.claim(['csharp-dotnet'])
        self.assertEqual(job['acceptance_profile'], 'calculator-basic-v1')
        report = {
            'profile': job['profile'],
            'revision': job['revision'],
            'source_sha256': job['source_sha256'],
            'native_pe_verified': True,
            'compiler_account': 'KChatCompiler',
            'tests': 'passed',
            'native_runtime': {
                'success': True,
                'native_window': True,
                'window_title': 'Fixture',
                'executable': job['executable'],
                'executable_sha256': hashlib.sha256(pe_fixture(gui=True)).hexdigest(),
                'managed_application_sha256': hashlib.sha256(b'synthetic managed fixture').hexdigest(),
            },
        }
        with self.assertRaisesRegex(ValueError, 'fonctionnelle'):
            self.deliver(job, report)
        qa = {
            'profile': 'calculator-basic-v1',
            'success': True,
            'checks': list(CALCULATOR_CHECKS),
            'failures': [],
            'executable_sha256': report['native_runtime']['executable_sha256'],
            'managed_application_sha256': report['native_runtime']['managed_application_sha256'],
        }
        with self.assertRaisesRegex(ValueError, 'fonctionnelle'):
            self.deliver(job, dict(report, functional_qa=dict(qa, checks=['initial'])))
        with self.assertRaisesRegex(ValueError, 'autre application'):
            self.deliver(job, dict(report, functional_qa=dict(qa, managed_application_sha256='0' * 64)))
        self.deliver(job, dict(report, functional_qa=qa))
        self.assertEqual(self.store.status('alice', p['id'])['build']['state'], 'succeeded')

    def test_native_cpp_gate_rejects_incomplete_checks_wrong_binary_and_bad_close(self):
        from native_recipes import CALCULATOR_NATIVE_CHECKS

        p = self.store.create(
            'alice',
            's',
            'Clone calc.exe Windows C++, nom: kcalc',
            'native-gate',
            profile='cpp-cmake',
            files=sources('cpp-cmake'),
        )
        job = self.claim(['cpp-cmake'])
        self.assertEqual(job['acceptance_profile'], 'calculator-native-v2')
        sha = hashlib.sha256(pe_fixture(gui=True)).hexdigest()
        report = {
            'profile': job['profile'],
            'revision': job['revision'],
            'source_sha256': job['source_sha256'],
            'native_pe_verified': True,
            'compiler_account': 'KChatCompiler',
            'tests': 'passed',
            'native_runtime': {
                'success': True,
                'native_window': True,
                'window_title': 'kcalc',
                'executable': 'kcalc.exe',
                'executable_sha256': sha,
            },
        }
        qa = {
            'profile': 'calculator-native-v2',
            'success': True,
            'checks': list(CALCULATOR_NATIVE_CHECKS),
            'failures': [],
            'executable_sha256': sha,
            'normal_close': True,
            'application_exit_code': 0,
            'application_requested_visible': True,
        }
        for bad in (
            None,
            {**qa, 'checks': qa['checks'][:-1]},
            {**qa, 'executable_sha256': '0' * 64},
            {**qa, 'normal_close': False},
        ):
            with self.assertRaises(ValueError):
                self.deliver(job, {**report, **({'functional_qa': bad} if bad else {})})
        self.deliver(job, {**report, 'functional_qa': qa})
        current = self.store.status('alice', p['id'])
        self.assertEqual(current['build']['state'], 'succeeded')
        self.assertIn('30 scénarios', chat.render(current))
        current['build']['report']['functional_qa']['executable_sha256'] = '0' * 64
        self.assertNotIn('30 scénarios', chat.render(current))

    def test_native_calculator_profile_does_not_select_other_math_apps_or_negative_mentions(self):
        from native_recipes import acceptance_profile, CALCULATOR_NATIVE_CHECKS

        self.assertEqual(len(CALCULATOR_NATIVE_CHECKS), 30)
        self.assertEqual(acceptance_profile('cpp-cmake', 'Clone calc.exe', 'other'), 'calculator-native-v2')
        self.assertEqual(acceptance_profile('rust-cargo', 'Clone calc.exe', 'rcalc'), '')
        self.assertEqual(acceptance_profile('cpp-cmake', 'Sans socle calc.exe', 'area'), '')
        self.assertEqual(acceptance_profile('cpp-cmake', 'Area application', 'surface'), '')
        text = (Path(__file__).resolve().parent.parent / 'windows_worker/calculator_native_probe.ps1').read_text(
            encoding='utf-8-sig'
        )
        import re

        self.assertEqual(tuple(re.findall(r"^ Scenario '([^']+)'", text, re.M)), CALCULATOR_NATIVE_CHECKS)

    def test_worker_native_probe_keeps_negative_diagnostics_and_binds_the_binary(self):
        from native_recipes import CALCULATOR_NATIVE_CHECKS

        with patch.object(sys, 'path', [str(Path(__file__).resolve().parent.parent / 'windows_worker'), *sys.path]):
            from generic_builder import GenericBuilder
        # Synthetic unit fixture; actual Windows execution is checked separately.
        builder = GenericBuilder.__new__(GenericBuilder)
        builder.project = Path(self.temp.name) / 'probe'
        builder.run_dir = builder.project / 'build'
        out = builder.run_dir / 'publish'
        out.mkdir(parents=True)
        builder.log = builder.project / 'probe.log'
        builder.log.touch()
        builder.job = {'id': 'a' * 32, 'project': 'b' * 32, 'application_name': 'kcalc'}
        image = pe_fixture(gui=True)
        (out / 'kcalc.exe').write_bytes(image)
        report = {
            'profile': 'calculator-native-v2',
            'build': 'a' * 32,
            'proof_nonce': 'a' * 32,
            'executable_sha256': hashlib.sha256(image).hexdigest(),
            'success': False,
            'checks': [],
            'failures': ['2+3 expected5 actual6'],
        }

        def run(command, **kwargs):
            control = json.loads(Path(command[-1]).read_text(encoding='utf-8'))
            Path(control['output']).write_text(json.dumps(report), encoding='utf-8')
            if not report['success']:
                raise RuntimeError('Probe exit1')

        builder.run = run
        self.assertFalse(builder.native_calculator_probe(out, 'kcalc.exe', diagnostic=True)['success'])
        self.assertIn('2+3 expected5 actual6', builder.log.read_text(encoding='utf-8'))
        with self.assertRaisesRegex(ValueError, 'NATIVE_FUNCTIONAL_ERROR'):
            builder.native_calculator_probe(out, 'kcalc.exe')
        report.update(
            success=True,
            failures=[],
            checks=list(CALCULATOR_NATIVE_CHECKS),
            normal_close=True,
            application_exit_code=0,
            application_requested_visible=True,
        )
        self.assertTrue(builder.native_calculator_probe(out, 'kcalc.exe')['success'])
        report['executable_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'non liee au build'):
            builder.native_calculator_probe(out, 'kcalc.exe')

    def cmake_metadata_fixture(self, names):
        root = Path(self.temp.name) / 'cmake-api'
        reply = root / '.cmake/api/v1/reply'
        reply.mkdir(parents=True, exist_ok=True)
        (reply / 'index-current.json').write_text(
            json.dumps({'objects': [{'kind': 'codemodel', 'version': {'major': 2}, 'jsonFile': 'codemodel-v2.json'}]}),
            encoding='utf-8',
        )
        (reply / 'codemodel-v2.json').write_text(
            json.dumps(
                {'configurations': [{'name': 'Release', 'targets': [{'jsonFile': n + '.json'} for n in names]}]}
            ),
            encoding='utf-8',
        )
        for n in names:
            info = {
                'name': n,
                'type': 'EXECUTABLE',
                'artifacts': [{'path': 'Release/' + n + '.exe'}],
                'sources': [{'path': ('tests/main.cpp' if n.startswith('test') else 'src/main.cpp')}],
            }
            (reply / (n + '.json')).write_text(json.dumps(info), encoding='utf-8')
        return root, reply

    def test_cmake_file_api_preserves_human_target_and_prefers_explicit_app(self):
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parent.parent / 'windows_worker'), *sys.path]):
            from generic_builder import cmake_binary
        root, _ = self.cmake_metadata_fixture(['kcalc', 'test_calculator'])
        self.assertEqual(cmake_binary(root, self.temp.name, 'kcalc'), 'kcalc')
        root, _ = self.cmake_metadata_fixture(['app', 'kcalc', 'test_calculator'])
        self.assertEqual(cmake_binary(root, self.temp.name, 'kcalc'), 'app')

    def test_cmake_file_api_rejects_ambiguous_targets_and_traversal(self):
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parent.parent / 'windows_worker'), *sys.path]):
            from generic_builder import cmake_binary
        root, reply = self.cmake_metadata_fixture(['one', 'two'])
        with self.assertRaisesRegex(ValueError, 'Plusieurs cibles'):
            cmake_binary(root, self.temp.name, 'other')
        (reply / 'codemodel-v2.json').write_text(
            json.dumps({'configurations': [{'name': 'Release', 'targets': [{'jsonFile': '../escape.json'}]}]}),
            encoding='utf-8',
        )
        with self.assertRaisesRegex(ValueError, 'Chemin de metadonnees'):
            cmake_binary(root, self.temp.name, 'other')

    def test_claim_only_announced_profile_and_preserve_ssh(self):
        self.store.create('alice', 's', 'csharp', 'one', profile='csharp-dotnet', files=sources('csharp-dotnet'))
        p = self.store.create('alice', 's', 'rust', 'two', profile='rust-cargo', files=sources('rust-cargo'))
        self.assertEqual(self.claim(['rust-cargo'])['project'], p['id'])

    def test_windows_paths_case_collisions_and_limits(self):
        for bad in (
            '../a',
            'C:/a',
            'a\\b',
            '/root',
            'NUL.cs',
            'src/CON.txt',
            'src/a.',
            'src/./a',
            'obj/a',
            'a//b',
            '.git/config',
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_sources('cpp-cmake', dict(sources('cpp-cmake'), **{bad: 'text'}))
        for files in ({'A.cs': 'a', 'a.cs': 'b'}, {'a': '\x00'}, {'a': 'x' * (2 * 1024 * 1024 + 1)}):
            with self.assertRaises(ValueError):
                validate_sources('cpp-cmake', files, complete=False)

    def test_new_files_deletions_revision_fencing_and_cancel(self):
        p = self.store.create('alice', 's', 'cpp', 'one', profile='cpp-cmake', files=sources('cpp-cmake'))
        with self.assertRaises(ValueError):
            self.store.update('alice', p['id'], 1, {'src/main.cpp': 'text'})
        self.store.cancel('alice', p['id'])
        self.store.update('alice', p['id'], 1, {'src/old.cpp': 'text', 'src/new.cpp': 'new'})
        with self.assertRaises(ValueError):
            self.store.update('alice', p['id'], 1, {'src/old.cpp': None})
        self.store.update('alice', p['id'], 2, {'src/old.cpp': None})
        self.assertNotIn('src/old.cpp', self.store.files('alice', p['id']))
        self.assertIn('src/new.cpp', self.store.files('alice', p['id']))

    def deliver(self, job, report, change=None):
        entries = {
            'app/' + job['executable']: pe_fixture(gui=True),
            'build-report.json': json.dumps(report),
            'project.json': json.dumps({k: job[k] for k in ('project', 'profile', 'revision', 'source_sha256')}),
        }
        if job['profile'] == 'csharp-dotnet':
            entries['app/' + job['executable'][:-4] + '.dll'] = b'synthetic managed fixture'
        entries.update({'sources/' + k: v for k, v in job['files'].items()})
        if change:
            entries.update(change)
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as z:
            for name, content in entries.items():
                z.writestr(name, content)
        data = data.getvalue()
        self.store.upload(self.worker, job['id'], job['lease'], [data], hashlib.sha256(data).hexdigest())
        self.store.finish(self.worker, job['id'], job['lease'], True, report)

    def test_generic_archive_checks_exact_sources_profile_gui_and_tests(self):
        for profile in GENERIC:
            with self.subTest(profile=profile):
                p = self.store.create('alice', 's', profile, profile, profile=profile, files=sources(profile))
                job = self.claim([profile])
                report = {
                    'profile': profile,
                    'revision': 1,
                    'source_sha256': job['source_sha256'],
                    'native_pe_verified': True,
                    'compiler_account': 'KChatCompiler',
                    'tests': 'passed',
                }
                report['native_runtime'] = {
                    'success': True,
                    'native_window': True,
                    'window_title': 'Synthetic unit fixture',
                    'executable': job['executable'],
                    'executable_sha256': hashlib.sha256(pe_fixture(gui=True)).hexdigest(),
                    'managed_application_sha256': hashlib.sha256(b'synthetic managed fixture').hexdigest(),
                }
                for change in (
                    {'app/app.exe': pe_fixture(gui=False)},
                    {'sources/' + next(iter(job['files'])): 'altered'},
                    {'sources/extra.txt': 'extra'},
                    {'../escape': 'bad'},
                ):
                    with self.assertRaises(ValueError):
                        self.deliver(job, report, change)
                with self.assertRaises(ValueError):
                    self.deliver(job, dict(report, tests='not run'))
                with self.assertRaisesRegex(ValueError, 'fenêtre native'):
                    self.deliver(job, dict(report, native_runtime={}))
                with self.assertRaisesRegex(ValueError, 'titre'):
                    self.deliver(
                        job,
                        dict(report, native_runtime=dict(report['native_runtime'], window_title='CiceroUIWndFrame')),
                    )
                if profile == 'csharp-dotnet':
                    wrong = dict(report['native_runtime'], managed_application_sha256='0' * 64)
                    with self.assertRaisesRegex(ValueError, 'autre application .NET'):
                        self.deliver(job, dict(report, native_runtime=wrong))
                self.deliver(job, report)
                self.assertEqual(self.store.status('alice', p['id'])['build']['state'], 'succeeded')
                with self.assertRaises(LookupError):
                    self.store.download('bob', p['id'], job['id'])

    def test_automatic_language_route_including_ssh_explicit_language(self):
        for text, profile in [
            ('Crée un clone Windows C++ /REA', 'cpp-cmake'),
            ('Refais ce client SSH Windows en Rust REA', 'rust-cargo'),
            ('Crée une application Windows C# sans web /rea', 'csharp-dotnet'),
            ('Crée un client SSH Windows', 'wezterm-ssh'),
        ]:
            self.assertTrue(chat.windows_intent(text))
            self.assertEqual(profile_for(text), profile)
        self.assertFalse(chat.windows_intent('Pourquoi C++ Windows échoue ?'))
        self.assertFalse(chat.windows_intent('Crée une application web Windows'))
        self.assertTrue(chat.windows_intent("J'aimerais une application Windows en C#"))
        self.assertTrue(chat.windows_intent('Validation /REA : reconstruis ce binaire Windows en C# WPF.'))
        self.assertTrue(chat.windows_intent('Réécris cette application Windows en Rust.'))
        self.assertFalse(chat.windows_intent("J'aimerais comprendre comment créer une application Windows"))
        self.assertEqual(chat.parse('/native cpp')['action'], 'cpp')
        private = self.store.create('bob', 's', 'private', 'private', profile='cpp-cmake')
        self.assertNotIn(private['id'], chat.context(self.temp.name, 'alice', 's', 'Crée une appli Windows REA'))

    def test_rea_contract_never_routes_windows_to_linux(self):
        import rea_mode

        value = rea_mode.context('Clone Windows C++ /rea')
        self.assertIn('cpp-cmake', value)
        self.assertIn('csharp-dotnet', value)
        self.assertNotIn('Les autres petites applications Windows passent par', value)

    def test_binary_clone_without_rea_keyword_gets_exact_operation_context(self):
        import rea_mode

        target = {'id': 'owned-calc', 'mime': rea_mode.BINARY_MIME}
        text = "fais un clone de cette application elle dois s'appeler kcalc et marcher sous windows"
        value = rea_mode.context(text, [target])
        self.assertIn('tool=binary_overview', value)
        self.assertIn('owned-calc', value)
        self.assertIn('kchat_native_project', value)
        self.assertEqual(rea_mode.context(text, []), '')
        self.assertEqual(rea_mode.context('Garde seulement ce fichier', [target]), '')

    def test_missing_rea_operation_is_rejected_before_runtime_with_exact_example(self):
        import ast

        tree = ast.parse((Path(__file__).resolve().parent.parent / 'sandbox_service.py').read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run_rea')
        namespace = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'run_rea', 'exec'), namespace)
        with self.assertRaisesRegex(ValueError, '"tool":"binary_overview"'):
            namespace['run_rea']({'id': 'alice'}, 'private', {'action': 'call', 'file': 'owned-calc'})

    def test_generic_gui_qa_requires_matching_artifact_and_complete_checks(self):
        p = self.store.create('alice', 's', 'cpp', 'qa', profile='cpp-cmake', files=sources('cpp-cmake'))
        p['build'].update(state='succeeded', artifact_sha256='a' * 64)
        qa = dict.fromkeys(('success', 'native_window', 'button_invoked', 'counter_updated'), True)
        qa['artifact_sha256'] = 'a' * 64
        p['build']['report']['independent_native_gui_qa'] = qa
        self.assertIn('bouton du compteur vérifié', chat.render(p))
        qa['artifact_sha256'] = 'b' * 64
        self.assertNotIn('bouton du compteur vérifié', chat.render(p))
        qa['artifact_sha256'] = 'a' * 64
        qa['counter_updated'] = False
        self.assertNotIn('bouton du compteur vérifié', chat.render(p))

    def test_context_bounds_large_persistent_reports(self):
        p = self.store.create(
            'alice', 's', 'Windows C++ ' + 'x' * 15000, 'context', profile='cpp-cmake', files=sources('cpp-cmake')
        )
        with self.store.db() as db:
            db.execute(
                'UPDATE builds SET diagnostic=?,report=? WHERE id=?',
                ('error' * 4000, json.dumps({'commands': 'z' * 60000}), p['build']['id']),
            )
        value = chat.context(self.temp.name, 'alice', 's', 'reprends')
        self.assertLess(len(value), 14000)
        self.assertIn('COMPLETS', value)

    def test_create_can_populate_only_a_pristine_draft_idempotently(self):
        p = self.store.create('alice', 's', 'requirements', 'draft', profile='cpp-cmake')
        populated = self.store.create('alice', 's', 'retry', 'draft', profile='cpp-cmake', files=sources('cpp-cmake'))
        self.assertEqual(populated['id'], p['id'])
        self.assertEqual(populated['revision'], 2)
        self.assertEqual(populated['build']['state'], 'queued')
        self.assertEqual(populated['request'], 'requirements')
        retry = self.store.create(
            'alice', 's', 'retry', 'draft', profile='cpp-cmake', files={'CMakeLists.txt': 'changed'}
        )
        self.assertEqual(retry['revision'], 2)
        self.assertEqual(self.store.files('alice', p['id']), sources('cpp-cmake'))

    def test_tool_missing_project_resolves_only_unique_current_conversation(self):
        p = self.store.create('alice', 's', 'requirements', 'draft', profile='cpp-cmake')
        account = types.SimpleNamespace(DATA=self.temp.name, identity=lambda _: {'id': 'alice', 'session': 's'})
        jobs = types.SimpleNamespace(guard=lambda *a: None)
        with patch.dict(sys.modules, {'account_tools': account, 'agent_jobs': jobs}), patch.object(chat, 'note_turn'):
            result = chat.tool({'action': 'update', 'expected_revision': 1, 'files': sources('cpp-cmake')}, 'native')
            self.assertEqual(result['id'], p['id'])
            self.assertEqual(result['revision'], 2)
            self.store.create('alice', 's', 'second', 'second', profile='cpp-cmake')
            with self.assertRaisesRegex(ValueError, 'project requis'):
                chat.tool({'action': 'status'}, 'native')

    def test_serialized_source_object_is_decoded_once_at_tool_boundary(self):
        p = self.store.create('alice', 's', 'requirements', 'encoded', profile='cpp-cmake')
        account = types.SimpleNamespace(DATA=self.temp.name, identity=lambda _: {'id': 'alice', 'session': 's'})
        files = {'main.cpp': 'const char* newline="\\n";'}
        with (
            patch.dict(
                sys.modules, {'account_tools': account, 'agent_jobs': types.SimpleNamespace(guard=lambda *a: None)}
            ),
            patch.object(chat, 'note_turn'),
        ):
            result = chat.tool({'action': 'update', 'expected_revision': 1, 'files': json.dumps(files)}, 'native')
            self.assertEqual(result['revision'], 2)
            self.assertEqual(self.store.files('alice', p['id'])['main.cpp'], files['main.cpp'])
            with self.assertRaises(ValueError):
                chat.tool(
                    {'action': 'update', 'expected_revision': 2, 'files': json.dumps({'../escape.cpp': 'bad'})},
                    'native',
                )

    def test_csharp_subprojects_are_discovered_without_flattening_sources(self):
        files = {
            'App/App.csproj': '<Project/>',
            'App/MainWindow.xaml': '<Window/>',
            'Tests/Tests.csproj': '<Project/>',
            'Tests/TestRunner.cs': 'tests',
        }
        self.assertEqual(
            dotnet_projects(validate_sources('csharp-dotnet', files)), ('App/App.csproj', 'Tests/Tests.csproj')
        )
        with self.assertRaises(ValueError):
            validate_sources('csharp-dotnet', dict(files, **{'App.csproj': '<Project/>'}))

    def test_csharp_library_projects_do_not_become_gui_or_test_entrypoints(self):
        files = {
            'App/kcalc.csproj': '<Project><PropertyGroup><OutputType>WinExe</OutputType><UseWPF>true</UseWPF></PropertyGroup></Project>',
            'Core/Core.csproj': '<Project><PropertyGroup><OutputType>Library</OutputType></PropertyGroup></Project>',
            'Tests/Fixtures.csproj': '<Project><PropertyGroup><OutputType>Library</OutputType></PropertyGroup></Project>',
            'Tests/Tests.csproj': '<Project><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup></Project>',
        }
        self.assertEqual(dotnet_projects(files), ('App/kcalc.csproj', 'Tests/Tests.csproj'))

    def test_files_tool_returns_current_revision_with_sources(self):
        p = self.store.create('alice', 's', 'requirements', 'draft', profile='cpp-cmake')
        self.store.update('alice', p['id'], 1, sources('cpp-cmake'))
        account = types.SimpleNamespace(DATA=self.temp.name, identity=lambda _: {'id': 'alice', 'session': 's'})
        with (
            patch.dict(
                sys.modules, {'account_tools': account, 'agent_jobs': types.SimpleNamespace(guard=lambda *a: None)}
            ),
            patch.object(chat, 'note_turn'),
        ):
            result = chat.tool({'action': 'files'}, 'native')
        self.assertEqual(result['revision'], 2)
        self.assertEqual(result['project'], p['id'])

    def test_worker_initialization_error_is_delivered_instead_of_waiting_for_lease_expiry(self):
        from windows_worker import worker

        job = {'id': 'a' * 32, 'profile': 'wezterm-ssh'}
        with patch.object(worker, 'Builder', side_effect=RuntimeError('Compiler setup missing')):
            result = worker.perform('.', job, None)
        self.assertFalse(result['success'])
        self.assertEqual(result['job'], job)
        self.assertIn('Compiler setup missing', result['diagnostic'])

    def draft_receipt(self, files=None):
        p = self.store.create('alice', 'original', 'Native Windows C++', 'draft', profile='cpp-cmake')
        p = self.store.update('alice', p['id'], 1, files or sources('cpp-cmake'))
        self.store.record_turn('alice', 'continuation', 42, p['id'], 'update', p['revision'])
        return p

    def test_web_reconciliation_launches_forgotten_build_once_and_renders_real_id(self):
        p = self.draft_receipt()
        self.store.record_turn(
            'alice', 'continuation', 42, p['id'], 'status', 1
        )  # A slower parallel read cannot undo the observed write.
        final = chat.reconcile(
            self.temp.name, 'alice', 'continuation', 42, 'Reprends ce projet Windows C++ puis compile.'
        )
        current = self.store.status('alice', p['id'])
        bid = current['build']['id']
        self.assertEqual(current['build']['state'], 'queued')
        self.assertEqual(current['build']['revision'], 2)
        self.assertIn(bid, final)
        chat.reconcile(self.temp.name, 'alice', 'continuation', 42, 'Reprends ce projet Windows C++ puis compile.')
        self.assertEqual(self.store.status('alice', p['id'])['build']['id'], bid)

    def test_reconciliation_respects_no_build_and_cancellation(self):
        p = self.draft_receipt()
        chat.reconcile(
            self.temp.name, 'alice', 'continuation', 42, 'Prépare uniquement les sources Windows, sans compiler.'
        )
        self.assertIsNone(self.store.status('alice', p['id'])['build'])
        self.store.record_turn('alice', 'continuation', 42, p['id'], 'cancel')
        self.store.record_turn('alice', 'continuation', 42, p['id'], 'status')
        chat.reconcile(self.temp.name, 'alice', 'continuation', 42, 'Reprends ce projet Windows C++ puis compile.')
        self.assertIsNone(self.store.status('alice', p['id'])['build'])

    def test_reconciliation_fences_unseen_revision_and_account(self):
        p = self.draft_receipt()
        self.assertIsNone(chat.reconcile(self.temp.name, 'bob', 'continuation', 42, 'Compile ce projet Windows.'))
        self.store.update('alice', p['id'], 2, {'README.md': 'concurrent edit'})
        chat.reconcile(self.temp.name, 'alice', 'continuation', 42, 'Reprends ce projet Windows C++ puis compile.')
        self.assertIsNone(self.store.status('alice', p['id'])['build'])
        with self.assertRaises(ValueError):
            self.store.build('alice', p['id'], expected_revision=2)

    def test_reconciliation_records_partial_source_failure_for_automatic_repair(self):
        p = self.draft_receipt({'README.md': 'partial source'})
        final = chat.reconcile(self.temp.name, 'alice', 'continuation', 42, 'Crée une application Windows C++.')
        self.assertIn('Prévalidation', final)
        current = self.store.status('alice', p['id'])
        self.assertEqual(current['build']['state'], 'failed')
        self.assertEqual(current['auto_repair']['state'], 'building')

    def test_read_only_request_does_not_replace_unrelated_answer_or_retry_failed_revision(self):
        p = self.draft_receipt()
        self.store.build('alice', p['id'])
        job = self.claim(['cpp-cmake'])
        self.store.finish(self.worker, job['id'], job['lease'], False, {}, 'actual compiler error')
        self.store.record_turn('alice', 'continuation', 43, p['id'], 'status')
        self.assertIsNone(
            chat.reconcile(self.temp.name, 'alice', 'continuation', 43, 'Explique la structure du projet.')
        )
        final = chat.reconcile(
            self.temp.name, 'alice', 'continuation', 43, 'Reprends ce projet Windows C++ puis compile.'
        )
        self.assertIn('actual compiler error', final)
        self.assertEqual(self.store.status('alice', p['id'])['build']['state'], 'failed')

    def test_public_diagnostic_preserves_compiler_error_without_absolute_worker_paths(self):
        from public_text import public_final_text

        p = self.store.create(
            'alice', 's', 'Windows C++', 'diagnostic', profile='cpp-cmake', files=sources('cpp-cmake')
        )
        p['build'].update(
            state='failed',
            diagnostic='C:\\KChatWorker\\work\\projects\\'
            + 'a' * 32
            + '\\builds\\'
            + 'b' * 32
            + '\\sources\\Tests\\TestRunner.cs(5,2): error CS0592: STAThread is only valid on a method.',
        )
        final = public_final_text(chat.render(p))
        self.assertIn('CS0592', final)
        self.assertIn('TestRunner.cs', final)
        self.assertNotIn('C:\\KChatWorker', final)


if __name__ == '__main__':
    unittest.main()
