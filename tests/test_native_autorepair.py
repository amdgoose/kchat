"""Controller tests use fake model runs and synthetic source trees, not Windows."""

import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

import native_autorepair as repair
from native_windows import Store
from native_recipes import executable_name, requested_name


class AutomaticRepairTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.store = Store(self.data)
        self.store.provision('vm', ['owner'], 'x' * 48)
        self.worker = self.store.authenticate('x' * 48)
        with self.db() as c:
            c.executescript('''CREATE TABLE users(id TEXT PRIMARY KEY);INSERT INTO users VALUES ('owner');
                CREATE TABLE sessions(id TEXT PRIMARY KEY,owner TEXT,updated REAL);INSERT INTO sessions VALUES ('chat','owner',0);
                CREATE TABLE messages(id INTEGER PRIMARY KEY,session TEXT,role TEXT,content TEXT,files TEXT,created REAL);
                CREATE TABLE admin_deletions(owner TEXT PRIMARY KEY);
                CREATE TABLE agent_runs(id TEXT PRIMARY KEY,owner TEXT,kind TEXT,parent_session TEXT,request_key TEXT,goal TEXT,state TEXT,created REAL);
            ''')
        self.account = types.SimpleNamespace(DATA=self.data, db=self.db)
        self.agent = types.SimpleNamespace(
            ACTIVE=('starting', 'running', 'cancel_requested', 'stopping'),
            live={},
            record=self.record,
            get_run=self.get_run,
            execute=self.execute,
        )
        self.modules = patch.dict(sys.modules, {'account_tools': self.account, 'agent_jobs': self.agent})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.execution = patch.object(repair, 'execute_repair', self.execute)
        self.execution.start()
        self.addCleanup(self.execution.stop)
        self.p = self.store.create(
            'owner',
            'chat',
            'Native C++ requirements',
            'request',
            profile='cpp-cmake',
            files={'CMakeLists.txt': 'project(app)'},
        )
        job = self.claim()
        self.store.finish(self.worker, job['id'], job['lease'], False, {}, 'error C2065: bad identifier')
        self.change = True

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.data / 'accounts.sqlite3')
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def claim(self):
        return self.store.claim(self.worker, {'platform': 'windows', 'profiles': ['cpp-cmake']})

    def record(self, c, owner, kind, sid, goal, key):
        rid = secrets.token_hex(16)
        c.execute(
            'INSERT INTO agent_runs VALUES (?,?,?,?,?,?,?,?)',
            (rid, owner, kind, sid, key, goal, 'starting', time.time()),
        )
        return rid, 'native-' + rid

    def get_run(self, rid):
        with self.db() as c:
            return dict(c.execute('SELECT * FROM agent_runs WHERE id=?', (rid,)).fetchone())

    async def execute(self, rid):
        if self.change:
            p = self.store.status('owner', self.p['id'])
            user = {'id': 'owner', '_agent_run': {'id': rid, 'kind': 'native_repair'}}
            args = {
                'action': 'update',
                'project': p['id'],
                'expected_revision': p['revision'],
                'files': {'CMakeLists.txt': 'project(app)\n# correction ' + str(p['revision'])},
            }
            repair.guard(user, args)
            updated = self.store.update('owner', p['id'], p['revision'], args['files'])
            repair.updated(user, p['id'], updated['revision'])
        with self.db() as c:
            c.execute("UPDATE agent_runs SET state='completed' WHERE id=?", (rid,))

    async def cycle(self):
        await repair.drive(self.data, self.p['id'])
        await repair.drive(self.data, self.p['id'])
        await asyncio.sleep(0)
        await repair.drive(self.data, self.p['id'])

    def flow(self):
        with self.store.db() as c:
            return dict(c.execute('SELECT * FROM native_flows WHERE project=?', (self.p['id'],)).fetchone())

    async def test_source_fix_and_new_build_happen_without_a_chat_resume(self):
        await self.cycle()
        p = self.store.status('owner', self.p['id'])
        self.assertEqual(p['revision'], 2)
        self.assertEqual(p['build']['state'], 'queued')
        self.assertEqual(self.flow()['rounds'], 1)
        self.assertEqual(p['requirements']['human_request'], 'Native C++ requirements')

    async def test_empty_draft_generates_sources_and_queues_without_foreground_tools(self):
        self.p = self.store.create(
            'owner', 'chat', 'Create native Windows C++', 'initial-generation', profile='cpp-cmake'
        )
        initial = self.store.build('owner', self.p['id'], generate_missing=True)
        self.assertEqual(initial['build']['phase'], 'Génération initiale des sources')
        await self.cycle()
        result = self.store.status('owner', self.p['id'])
        self.assertEqual(result['revision'], 2)
        self.assertEqual(result['build']['state'], 'queued')
        self.assertEqual(result['auto_repair']['rounds'], 1)
        self.assertEqual(self.claim()['id'], result['build']['id'])

    async def test_verified_seed_may_build_unchanged_only_before_first_real_build(self):
        from native_calculator import starter

        self.p = self.store.create(
            'owner',
            'chat',
            'Clone Windows calculator',
            'seed',
            profile='csharp-dotnet',
            files=starter(),
            enqueue=False,
            source_seed={'kind': 'calculator-wpf-v1'},
        )
        prepared = self.store.prepare_seed('owner', self.p['id'])
        self.assertEqual(prepared['build']['phase'], 'Adaptation du socle natif')
        self.change = False
        await self.cycle()
        result = self.store.status('owner', self.p['id'])
        self.assertEqual(result['revision'], 1)
        self.assertEqual(result['build']['state'], 'queued')
        job = self.store.claim(self.worker, {'platform': 'windows', 'profiles': ['csharp-dotnet']})
        self.store.finish(self.worker, job['id'], job['lease'], False, {}, 'error CS0001: synthetic failure')
        await self.cycle()
        self.assertEqual(self.flow()['state'], 'stopped')
        self.assertIn('aucune modification', self.flow()['reason'])

    async def test_limit_and_deadline_survive_store_restart(self):
        with self.store.db() as c:
            c.execute('UPDATE native_flows SET max_rounds=3 WHERE project=?', (self.p['id'],))
        deadline = self.flow()['deadline']
        limit = self.flow()['max_rounds']
        for _ in range(limit):
            await self.cycle()
            job = self.claim()
            self.assertIsNotNone(job)
            self.store.finish(self.worker, job['id'], job['lease'], False, {}, 'error C2065: still broken')
            self.store = Store(self.data)
            self.assertEqual(self.flow()['deadline'], deadline)
        await repair.drive(self.data, self.p['id'])
        self.assertEqual(self.flow()['state'], 'stopped')
        self.assertEqual(self.flow()['rounds'], limit)
        self.assertIsNone(self.claim())

    async def test_no_source_change_stops_instead_of_recompiling(self):
        self.change = False
        await self.cycle()
        self.assertEqual(self.flow()['state'], 'stopped')
        self.assertIn('aucune modification', self.flow()['reason'])
        self.assertIsNone(self.claim())

    async def test_cancel_fences_model_writes_and_cannot_target_another_project(self):
        self.change = False
        await repair.drive(self.data, self.p['id'])
        await repair.drive(self.data, self.p['id'])
        flow = self.flow()
        user = {'id': 'owner', '_agent_run': {'id': flow['run'], 'kind': 'native_repair'}}
        with self.assertRaises(ValueError):
            repair.guard(user, {'action': 'update', 'project': 'a' * 32})
        with self.assertRaises(ValueError):
            repair.guard(user, {'action': 'build', 'project': self.p['id']})
        self.store.cancel('owner', self.p['id'])
        with self.assertRaisesRegex(ValueError, 'annulée'):
            repair.guard(user, {'action': 'files', 'project': self.p['id']})
        await asyncio.sleep(0)

    async def test_wall_clock_deadline_stops_queued_work(self):
        with self.store.db() as c:
            c.execute('UPDATE native_flows SET deadline=? WHERE project=?', (time.time() - 1, self.p['id']))
        await repair.drive(self.data, self.p['id'])
        self.assertEqual(self.flow()['state'], 'stopped')
        self.assertIn('deux heures', self.flow()['reason'])

    async def test_human_changes_are_preserved(self):
        self.change = False
        await repair.drive(self.data, self.p['id'])
        await repair.drive(self.data, self.p['id'])
        await asyncio.sleep(0)
        self.store.update('owner', self.p['id'], 1, {'human.cpp': '// human change'})
        await repair.drive(self.data, self.p['id'])
        self.assertEqual(self.flow()['state'], 'stopped')
        self.assertEqual(self.store.files('owner', self.p['id'])['human.cpp'], '// human change')

    def test_human_name_is_retained_separately_from_the_models_description(self):
        p = self.store.create(
            'owner',
            'chat',
            'model description omitted the name',
            'name',
            profile='csharp-dotnet',
            human_request="elle dois s'appeler kcalc et marcher sous windows",
        )
        self.assertEqual(p['requirements']['application_name'], 'kcalc')
        files = {
            'kcalc.csproj': '<Project><PropertyGroup><AssemblyName>kcalc</AssemblyName></PropertyGroup></Project>',
            'Tests/Tests.csproj': '<Project/>',
        }
        self.assertEqual(executable_name('csharp-dotnet', files, 'kcalc'), 'kcalc.exe')
        with self.assertRaises(ValueError):
            executable_name('csharp-dotnet', files, 'other')
        self.assertEqual(requested_name("s’appelle kcalc"), 'kcalc')

    def test_structured_patch_does_not_double_decode_source_escapes(self):
        source = 'var newline = "\\n";'
        decoded = repair.decode_patch(
            {'summary': 'fix', 'files': [{'path': 'Main.cs', 'lines': ['using System;', source]}]}
        )
        self.assertEqual(decoded['Main.cs'], 'using System;\n' + source + '\n')
        with self.assertRaises(ValueError):
            repair.decode_patch({'files': '{"Main.cs":"code"}'})
        self.assertEqual(
            repair.decode_patch({'files': [{'path': 'Main.cs', 'lines': ['two\nlines']}]})['Main.cs'], 'two\nlines\n'
        )
        with self.assertRaises(ValueError):
            repair.decode_patch({'files': [{'path': 'Main.cs', 'lines': ['valid', 42]}]})
        self.assertEqual(repair.decode_patch({'files': [], 'edits': []}, {}, allow_empty=True), {})
        with self.assertRaises(ValueError):
            repair.decode_patch({'files': [], 'edits': []}, {})

    def test_targeted_edits_are_exact_sequential_and_preserve_literal_escapes(self):
        source = {'Main.cs': 'using System;\nvar x="\\n";\nConsole.WriteLine(x);\n'}
        result = repair.decode_patch(
            {
                'files': [],
                'edits': [
                    {
                        'path': 'Main.cs',
                        'find': 'using System;',
                        'replace': 'using System;\nusing System.Globalization;',
                    },
                    {'path': 'Main.cs', 'find': 'Console.WriteLine(x);', 'replace': 'Console.WriteLine(x.Length);'},
                ],
            },
            source,
        )
        self.assertIn('var x="\\n";', result['Main.cs'])
        self.assertIn('using System.Globalization;', result['Main.cs'])
        self.assertIn('Console.WriteLine(x.Length);', result['Main.cs'])
        self.assertNotIn('Globalization', source['Main.cs'])
        for edit in (
            {'path': 'Main.cs', 'find': 'absent', 'replace': 'x'},
            {'path': 'Missing.cs', 'find': 'x', 'replace': 'y'},
            {'path': 'Main.cs', 'find': '', 'replace': 'bad'},
        ):
            with self.assertRaises(ValueError):
                repair.decode_patch({'edits': [edit]}, source)
        with self.assertRaises(ValueError):
            repair.decode_patch({'edits': [{'path': 'Main.cs', 'find': 'a', 'replace': 'b'}]}, {'Main.cs': 'aa'})

    def test_line_array_edits_preserve_source_escapes_without_decoding_a_second_layer(self):
        source = {'Main.cs': 'void Main() {\n  var s = "\\n";\n}\n'}
        patch = {
            'edits': [
                {
                    'path': 'Main.cs',
                    'find_lines': ['void Main() {', '  var s = "\\n";'],
                    'replace_lines': ['void Main() {', '  var s = "\\r\\n";'],
                }
            ]
        }
        result = repair.decode_patch(patch, source)
        self.assertEqual(result['Main.cs'], 'void Main() {\n  var s = "\\r\\n";\n}\n')
        for extra in ({'find': 'ambiguous'}, {'find_lines': 'not an array'}, {'replace_lines': [42]}):
            with self.assertRaises(ValueError):
                repair.decode_patch({'edits': [{**patch['edits'][0], **extra}]}, source)

    def test_invalid_edit_explains_context_without_applying_partial_changes(self):
        original = {'CMakeLists.txt': 'project(app)\n'}
        with self.assertRaisesRegex(ValueError, 'Occurrences=0.*find=') as result:
            repair.decode_patch(
                {
                    'edits': [
                        {'path': 'CMakeLists.txt', 'find': 'project(app)', 'replace': 'project(test)'},
                        {'path': 'CMakeLists.txt', 'find': 'project(app)', 'replace': 'changed'},
                    ]
                },
                original,
            )
        self.assertIn('séquentielles', str(result.exception))
        self.assertEqual(original['CMakeLists.txt'], 'project(app)\n')

    def test_html_transport_decoding_requires_a_unique_exact_source_match(self):
        original = {'main.cpp': 'auto x = L"Width";\n'}
        result = repair.decode_patch(
            {'edits': [{'path': 'main.cpp', 'find': 'L&quot;Width&quot;', 'replace': 'L&quot;Height&quot;'}]}, original
        )
        self.assertEqual(result['main.cpp'], 'auto x = L"Height";\n')
        # Literal entities in source stay literal when the original find matches.
        literal = {'main.cpp': 'auto html="&quot;";'}
        result = repair.decode_patch({'edits': [{'path': 'main.cpp', 'find': '&quot;', 'replace': '&lt;'}]}, literal)
        self.assertEqual(result['main.cpp'], 'auto html="&lt;";')
        with self.assertRaises(ValueError):
            repair.decode_patch(
                {'edits': [{'path': 'main.cpp', 'find': '&quot;Width&quot;', 'replace': 'x'}]},
                {'main.cpp': '"Width";"Width";'},
            )

    def test_model_reads_literal_sources_without_json_or_html_double_escaping(self):
        source = 'auto x = L"Width";\nconst char* newline="\\n";\n'
        message = repair.source_message('fix', {'contract': 'C++'}, 2, {'main.cpp': source}, [])
        self.assertIn(source, message)
        self.assertNotIn('&quot;', message)

    def test_json_object_generation_is_validated_before_any_source_mutation(self):
        value = {'summary': 'generate', 'files': [{'path': 'main.cpp', 'lines': ['int main() {}']}], 'edits': []}
        self.assertEqual(repair.decode_response(value, {}), {'main.cpp': 'int main() {}\n'})
        self.assertEqual(
            repair.decode_response({k: v for k, v in value.items() if k != 'edits'}, {}),
            {'main.cpp': 'int main() {}\n'},
        )
        self.assertEqual(
            repair.decode_response(
                {'summary': 'fix', 'edits': [{'path': 'a.cpp', 'find': 'bad()', 'replace': 'good()'}]},
                {'a.cpp': 'bad()'},
            ),
            {'a.cpp': 'good()'},
        )
        with self.assertRaisesRegex(ValueError, 'Reçu : clés='):
            repair.decode_response({'summary': 'No changes'}, {})
        for invalid in ({'files': value['files'], 'edits': []}, {**value, 'summary': 42}, {**value, 'extra': 'x'}):
            with self.assertRaises(ValueError):
                repair.decode_response(invalid, {})


class CompilerFeedbackTests(unittest.TestCase):
    def test_original_human_and_worker_contract_outrank_generated_chat_notes(self):
        goal = repair.repair_goal(self.project('cpp-cmake'), {}, {'diagnostic': 'Tests: 22, Failed: 1'})
        self.assertIn('DEMANDE HUMAINE ORIGINALE et le CONTRAT DU WORKER font autorite', goal)
        self.assertIn('NON AUTORITAIRES', goal)
        self.assertIn('Vérifie aussi la préparation des tests', goal)

    def test_sdk_reference_is_selected_without_application_sources(self):
        for profile, expected in [
            ('rust-cargo', 'full_bind_event_handler'),
            ('csharp-dotnet', 'CharSet.Unicode'),
            ('cpp-cmake', 'OUTPUT_NAME'),
        ]:
            message = repair.source_message('create', {'profile': profile, 'contract': 'native'}, 1, {}, [])
            self.assertIn(expected, message)
            if profile == 'csharp-dotnet':
                self.assertIn('GetDlgItem existe SANS suffixe W', message)
            self.assertNotIn('fn main(', message)
            self.assertNotIn('static void Main(', message)
            self.assertNotIn('area_from_inputs', message)
            self.assertNotIn('csurface', message)
        self.assertIn('REFERENCE SDK', repair.source_message('create', {'profile': 'cpp-cmake'}, 1, {}, []))
        explicit = repair.source_message(
            'create', {'profile': 'rust-cargo', 'request': 'Use windows-sys 0.59.0'}, 1, {}, []
        )
        self.assertIn('GetDlgItem existe SANS suffixe W', explicit)
        self.assertNotIn('REFERENCE FRAMEWORK', explicit)
        manual = repair.source_message(
            'create',
            {
                'profile': 'rust-cargo',
                'request': 'native-windows-gui, builders manuels, aucune dependance native-windows-derive',
            },
            1,
            {},
            [],
        )
        self.assertIn('BUILDERS MANUELS', manual)

    def project(self, profile='csharp-dotnet'):
        return {
            'id': 'project',
            'revision': 3,
            'profile': profile,
            'request': 'Native area measurement',
            'requirements': {
                'human_request': 'Create native csurface with 13 business assertions',
                'application_name': 'csurface',
            },
        }

    def test_incompatible_selfcontained_test_reference_gets_logic_link_guidance(self):
        goal = repair.repair_goal(
            self.project(), {}, {'diagnostic': 'error NETSDK1151: ProjectReference to self-contained executable'}
        )
        self.assertIn('Compile Include', goal)
        self.assertIn('Garde tous les tests et les valeurs attendues', goal)
        self.assertIn('Create native csurface with 13 business assertions', goal)
        self.assertNotIn(
            'CONFIGURATION DES TESTS', repair.repair_goal(self.project('rust-cargo'), {}, {'diagnostic': 'NETSDK1151'})
        )

    def test_method_pointer_diagnostic_requires_rooted_delegate_instead_of_cast(self):
        goal = repair.repair_goal(
            self.project(), {}, {'diagnostic': "error CS0030: Cannot convert method WndProc to nint"}
        )
        self.assertIn('Marshal.GetFunctionPointerForDelegate', goal)
        self.assertIn('static readonly', goal)
        self.assertIn('NOM REQUIS : csurface', goal)
        unrelated = repair.repair_goal(self.project(), {}, {'diagnostic': 'CS0030: numeric conversion elsewhere'})
        self.assertNotIn('CALLBACK WIN32', unrelated)


if __name__ == '__main__':
    unittest.main()
