"""Bounded native source recipes. Generated build scripts never run as the broker."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import zipfile

from worker import Builder, ID, verify_pe_stream
from native_recipes import RUST, validate_sources, dotnet_projects, CALCULATOR_NATIVE_CHECKS
from safe_files import read_project, append_project, write_new_source


def cargo_binary(metadata, source, requested=''):
    """Select the root package's declared binary, retaining the human output name."""
    import re

    manifest = str((Path(source) / 'Cargo.toml').resolve()).casefold()
    packages = [
        p
        for p in metadata.get('packages', [])
        if str(Path(p.get('manifest_path', '')).resolve()).casefold() == manifest
    ]
    if len(packages) != 1:
        raise ValueError('error: Cargo doit declarer un paquet a la racine du projet.')
    names = [t.get('name') for t in packages[0].get('targets', []) if 'bin' in t.get('kind', [])]
    if not names or any(not isinstance(n, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', n) for n in names):
        raise ValueError('error: Cible binaire Cargo absente ou invalide.')
    if 'app' in names:
        return 'app'
    if requested and requested in names:
        return requested
    if len(names) == 1:
        return names[0]
    raise ValueError('error: Plusieurs binaires Cargo : nomme le graphique app ou avec le nom humain demande.')


def cmake_binary(build, project, requested=''):
    """Read CMake's File API, never execute generated metadata as the broker."""
    import re

    reply = Path(build) / '.cmake/api/v1/reply'

    def read(path):
        with read_project(path, project) as stream:
            data = stream.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            raise ValueError('error: Metadonnees CMake trop volumineuses.')
        return json.loads(data.decode('utf-8'))

    def child(name):
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.json', name):
            raise ValueError('error: Chemin de metadonnees CMake invalide.')
        return read(reply / name)

    indexes = sorted(reply.glob('index-*.json'))
    if not indexes:
        raise ValueError('error: Index File API CMake absent.')
    index = read(indexes[-1])
    objects = [
        o for o in index.get('objects', []) if o.get('kind') == 'codemodel' and o.get('version', {}).get('major') == 2
    ]
    if len(objects) != 1:
        raise ValueError('error: Codemodel CMake ambigu ou absent.')
    configurations = child(objects[0].get('jsonFile')).get('configurations', [])
    configurations = [c for c in configurations if c.get('name', '').casefold() == 'release']
    if len(configurations) != 1:
        raise ValueError('error: Configuration CMake Release absente.')
    targets = configurations[0].get('targets', [])
    if len(targets) > 200:
        raise ValueError('error: Trop de cibles CMake.')
    candidates = []
    for target in targets:
        info = child(target.get('jsonFile'))
        if info.get('type') != 'EXECUTABLE':
            continue
        name = info.get('name', '')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', name):
            raise ValueError('error: Nom de cible CMake invalide.')
        candidates.append((name, info))
    for preference in ('app', requested):
        selected = [name for name, _ in candidates if preference and name.casefold() == preference.casefold()]
        if len(selected) == 1:
            return selected[0]
    artifacts = [
        name
        for name, info in candidates
        if requested
        and any(
            Path(a.get('path', '')).name.casefold() == (requested + '.exe').casefold()
            for a in info.get('artifacts', [])
        )
    ]
    if len(artifacts) == 1:
        return artifacts[0]
    gui = [
        name
        for name, info in candidates
        if not re.search(r'(?i)(^test(?:_|$)|tests?$)', name)
        and not any(re.search(r'(?i)(?:^|[/\\])tests?[/\\]', s.get('path', '')) for s in info.get('sources', []))
    ]
    if len(gui) == 1:
        return gui[0]
    raise ValueError('error: Plusieurs cibles CMake possibles ; utilise app ou le nom humain pour le graphique.')


class GenericBuilder(Builder):
    def __init__(self, root, job, client):
        validate_sources(job.get('profile'), job.get('files'))
        if (
            job.get('upstream') is not None
            or not ID.fullmatch(job.get('project', ''))
            or not ID.fullmatch(job.get('id', ''))
        ):
            raise ValueError('Projet ou recette Windows invalide.')
        digest = hashlib.sha256(json.dumps(job['files'], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if digest != job.get('source_sha256'):
            raise ValueError('Révision corrompue.')
        self.job = job
        self.client = client
        self.project = Path(root).resolve() / 'projects' / job['project']
        self.run_dir = self.project / 'builds' / job['id']
        if not self.run_dir.resolve().is_relative_to(self.project):
            raise ValueError('Dossier de build redirigé hors du projet.')
        self.run_dir.mkdir(parents=True, exist_ok=True)
        # Each revision has immutable source inputs; caches survive each build.
        self.source = self.run_dir / 'sources'
        if not self.source.resolve().is_relative_to(self.project):
            raise ValueError('Dossier source redirigé hors du projet.')
        self.source.mkdir(exist_ok=True)
        # These broker-owned entries live outside compiler-writable directories.
        logs = Path(__file__).resolve().parent / 'logs'
        self.log = logs / ('build-' + job['id'] + '.log')
        self.control = logs / ('command-' + job['id'] + '.json')
        self.log.touch(exist_ok=True)
        self.control.write_text('{}', encoding='utf-8')
        self.phase = 'Préparation des sources Windows'
        self.deadline = time.monotonic() + min(5400, max(60, job['budget_seconds']))
        self.lost = threading.Event()
        self.stop = threading.Event()
        self.last_heartbeat = time.monotonic()
        self.commands = []
        self.env = os.environ.copy()
        cache = Path('C:/KChatBuildCache') / job['project']
        if not cache.resolve().is_relative_to(cache):
            raise ValueError('Cache redirigé hors du projet.')
        cache.mkdir(parents=True, exist_ok=True)
        for name in ('temp', 'cargo', 'dotnet', 'nuget', 'home'):
            (cache / name).mkdir(exist_ok=True)
        self.env.update(
            CARGO_HOME=str(cache / 'cargo'),
            CARGO_TARGET_DIR=str(cache / 'target'),
            CARGO_TERM_COLOR='never',
            DOTNET_ROOT='C:\\KChatDotNet',
            DOTNET_CLI_HOME=str(cache / 'dotnet'),
            DOTNET_SKIP_FIRST_TIME_EXPERIENCE='1',
            DOTNET_CLI_TELEMETRY_OPTOUT='1',
            NUGET_PACKAGES=str(cache / 'nuget'),
            USERPROFILE=str(cache / 'home'),
            TEMP=str(cache / 'temp'),
            TMP=str(cache / 'temp'),
            HOME=str(cache / 'home'),
        )
        self.env['CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS'] = '-C target-feature=+crt-static'
        self.env.update(
            USERNAME='KChatCompiler',
            APPDATA=str(cache / 'home'),
            LOCALAPPDATA=str(cache / 'home'),
            HOMEDRIVE='C:',
            HOMEPATH=str(cache / 'home')[2:],
        )
        self.env['PATH'] = 'C:\\KChatDotNet;' + self.env.get('PATH', '')
        # No broker credential path or environment secrets are passed to code.
        if os.name == 'nt':
            subprocess.run(
                ['icacls.exe', str(self.project), '/grant', 'KChatCompiler:(OI)(CI)M'],
                check=True,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            for path, rights in ((self.log, '(R,W)'), (self.control, 'R')):
                subprocess.run(
                    ['icacls.exe', str(path), '/grant', 'KChatCompiler:' + rights],
                    check=True,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
        for name, content in job['files'].items():
            destination = self.source / name
            if not destination.parent.resolve().is_relative_to(self.project):
                raise ValueError('Parent source redirigé hors du projet.')
            destination.parent.mkdir(parents=True, exist_ok=True)
            write_new_source(destination, self.project, content)

    def start_process(self, command, cwd, output):
        from isolated_process import Process

        return Process(command, cwd, self.env, self.log, self.control)

    def open_log(self):
        return append_project(self.log, self.log.parent)

    def tail(self):
        if not self.log.exists():
            return ''
        with read_project(self.log, self.log.parent) as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 24000))
            return stream.read().decode('utf-8', errors='replace')

    def publish_executable(self, out, executable):
        # CMake may already use the human application name. Never overwrite a
        # second executable when a project ambiguously produces both names.
        code = (
            'from pathlib import Path\n'
            'source=Path(' + repr(str(out / 'app.exe')) + ')\n'
            'target=Path(' + repr(str(out / executable)) + ')\n'
            'if target.exists():\n'
            ' if source.exists(): raise RuntimeError("Sorties graphiques ambigues : app.exe et ' + executable + '")\n'
            'else: source.rename(target)\n'
        )
        self.run([os.sys.executable, '-I', '-c', code], timeout=30)

    def summarize_errors(self, error):
        """Keep compiler errors after repeated warning walls, with bounded context."""
        import re

        with read_project(self.log, self.log.parent) as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 2 * 1024 * 1024))
            lines = stream.read().decode('utf-8', errors='replace').splitlines()
        chunks = []
        seen = set()
        size = 0
        for index, line in enumerate(lines):
            if not re.search(
                r'\berror(?:\[E\d+\]|\s+(?:CS|C|LNK|MSB|NETSDK|NU)\d+\s*:|\s*:)|NATIVE_(?:STARTUP|FUNCTIONAL)_ERROR',
                line,
                re.I,
            ):
                continue
            key = line.strip()
            if key in seen:
                continue
            seen.add(key)
            contextual = 'error[E' in line or (line.lstrip().startswith('error:') and 'could not compile' not in line)
            chunk = '\n'.join(lines[index : index + 10]) if contextual else line
            chunk = chunk[:1600]
            if size + len(chunk) > 9000:
                break
            chunks.append(chunk)
            size += len(chunk)
        text = '\nCOMPILER_ERROR_SUMMARY: ' + str(error)[:500] + '\n' + '\n\n'.join(chunks) + '\n'
        with self.open_log() as output:
            output.write(text.encode('utf-8'))

    def native_calculator_probe(self, out, executable, *, diagnostic=False):
        """Protected GUI oracle; also collect facts when generated tests failed."""
        self.phase = (
            'Diagnostic indépendant de la calculatrice native'
            if diagnostic
            else 'Recette indépendante de la calculatrice native'
        )
        with read_project(out / executable, self.project) as stream:
            verify_pe_stream(stream, gui=True)
        control = self.run_dir / ('diagnostic-calculator-input.json' if diagnostic else 'calculator-input.json')
        output = self.run_dir / ('diagnostic-calculator-proof.json' if diagnostic else 'functional-proof.json')
        job = {
            'project': self.job['project'],
            'build': self.job['id'],
            'name': self.job.get('application_name') or Path(executable).stem,
            'executable': str(out / executable),
            'output': str(output),
            'proof_nonce': self.job['id'],
        }
        write_new_source(control, self.project, json.dumps(job))
        failure = None
        try:
            self.run(
                [
                    'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe',
                    '-NoProfile',
                    '-NonInteractive',
                    '-ExecutionPolicy',
                    'Bypass',
                    '-File',
                    str(Path(__file__).with_name('calculator_native_probe.ps1')),
                    '-InputFile',
                    str(control),
                ],
                timeout=90,
            )
        except Exception as error:
            failure = error
        with read_project(output, self.project) as proof:
            result = json.loads(proof.read().decode('utf-8-sig'))
        with read_project(out / executable, self.project) as image:
            digest = hashlib.sha256(image.read()).hexdigest()
        if (
            result.get('executable_sha256') != digest
            or result.get('build') != self.job['id']
            or result.get('proof_nonce') != self.job['id']
        ):
            raise ValueError('Preuve de recette native non liee au build.')
        summary = {
            k: result.get(k)
            for k in (
                'profile',
                'success',
                'scenarios',
                'failures',
                'executable_sha256',
                'normal_close',
                'application_exit_code',
            )
        }
        with self.open_log() as log:
            log.write(
                (
                    '\nNATIVE_FUNCTIONAL_DIAGNOSTICS: ' + json.dumps(summary, ensure_ascii=False) + '\n'
                    'La recette est independante des tests generes. Corriger leurs erreurs de preparation si elles contredisent la demande humaine ou cette recette, sans affaiblir les resultats mathematiques.\n'
                ).encode('utf-8')
            )
        complete = (
            result.get('profile') == 'calculator-native-v2'
            and result.get('success') is True
            and not result.get('failures')
            and set(result.get('checks', [])) == set(CALCULATOR_NATIVE_CHECKS)
            and result.get('application_requested_visible') is True
            and result.get('normal_close') is True
            and result.get('application_exit_code') == 0
        )
        if not diagnostic and (failure or not complete):
            raise ValueError('NATIVE_FUNCTIONAL_ERROR: recette native independante echouee.')
        return result

    def build(self):
        thread = threading.Thread(target=self.heartbeat, daemon=True)
        thread.start()
        try:
            self.phase = 'Vérification de l’isolation du compilateur'
            # Fail closed if a generated build can access the broker's token or password.
            probe = (
                'from pathlib import Path; import getpass; '
                'assert getpass.getuser().lower()=="kchatcompiler"; '
                'paths=[Path("C:/KChatWorker/worker.token"),Path("C:/KChatWorker/compiler-account.json")]; '
                'exec("for p in paths:\\n try: p.read_bytes()\\n except PermissionError: continue\\n raise RuntimeError(\\"Broker secret accessible\\")")'
            )
            self.run([os.sys.executable, '-I', '-c', probe], timeout=45)
            profile = self.job['profile']
            versions = {}
            out = self.run_dir / 'publish'
            executable = self.job.get('executable', 'app.exe')
            if profile == 'cpp-cmake':
                versions['compiler'] = self.run(['cmake', '--version'], timeout=30, capture=True).splitlines()[0]
                self.phase = 'Configuration et compilation C++ MSVC x64'
                build = self.run_dir / 'cmake'
                query = build / '.cmake/api/v1/query/codemodel-v2'
                query.parent.mkdir(parents=True, exist_ok=True)
                write_new_source(query, self.project, '')
                self.run(
                    [
                        'cmake',
                        '-S',
                        str(self.source),
                        '-B',
                        str(build),
                        '-G',
                        'Visual Studio 17 2022',
                        '-A',
                        'x64',
                        '-DCMAKE_RUNTIME_OUTPUT_DIRECTORY_RELEASE=' + str(out),
                        '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded$<$<CONFIG:Debug>:Debug>',
                    ],
                    timeout=600,
                )
                target = cmake_binary(build, self.project, self.job.get('application_name', ''))
                versions['cmake_gui_target'] = target
                self.run(
                    ['cmake', '--build', str(build), '--config', 'Release', '--target', target, '--parallel', '8'],
                    timeout=3600,
                )
                self.phase = 'Tests C++ sous Windows'
                # Release defines NDEBUG: assert-based tests would silently do
                # nothing. Build/run the test configuration separately.
                self.run(['cmake', '--build', str(build), '--config', 'Debug', '--parallel', '8'], timeout=1800)
                self.run(
                    ['ctest', '--test-dir', str(build), '-C', 'Debug', '--output-on-failure', '--no-tests=error'],
                    timeout=900,
                )
            elif profile == 'rust-cargo':
                cargo = ['rustup', 'run', RUST, 'cargo']
                versions['compiler'] = self.run(['rustup', 'run', RUST, 'rustc', '--version'], timeout=30, capture=True)
                self.phase = 'Dépendances Cargo Windows'
                if 'Cargo.lock' not in self.job['files']:
                    self.run(cargo + ['generate-lockfile'], cwd=self.source, timeout=600)
                metadata = self.run(
                    cargo + ['metadata', '--locked', '--no-deps', '--format-version', '1'],
                    cwd=self.source,
                    timeout=120,
                    capture=True,
                )
                # Cargo can prefix its JSON with manifest warnings on stderr.
                position = next((i for i, line in enumerate(metadata.splitlines()) if line.startswith('{')), None)
                if position is None:
                    raise ValueError('error: Metadonnees Cargo JSON absentes.')
                value = json.JSONDecoder().raw_decode('\n'.join(metadata.splitlines()[position:]))[0]
                binary = cargo_binary(value, self.source, self.job.get('application_name', ''))
                self.phase = 'Tests Rust MSVC sous Windows'
                # Cargo's default selection includes unit, binary, integration
                # and documentation tests. --bins/--lib silently skip tests/.
                self.run(
                    cargo + ['test', '--locked', '--release', '--target', 'x86_64-pc-windows-msvc'],
                    cwd=self.source,
                    timeout=1800,
                )
                # Cargo succeeds with zero tests; require an actual passing test.
                if not __import__('re').search(r'test result: ok\. [1-9][0-9]* passed', self.tail()):
                    raise ValueError('Au moins un test Rust réussi est requis.')
                self.phase = 'Compilation Rust Windows native'
                self.run(
                    cargo + ['build', '--locked', '--release', '--bin', binary, '--target', 'x86_64-pc-windows-msvc'],
                    cwd=self.source,
                    timeout=3600,
                )
                out.mkdir(exist_ok=True)
                self.run(
                    [
                        os.sys.executable,
                        '-I',
                        '-c',
                        'import shutil;shutil.copyfile('
                        + repr(
                            str(
                                Path(self.env['CARGO_TARGET_DIR'])
                                / ('x86_64-pc-windows-msvc/release/' + binary + '.exe')
                            )
                        )
                        + ','
                        + repr(str(out / 'app.exe'))
                        + ')',
                    ],
                    timeout=30,
                )
                versions['cargo_binary_target'] = binary
            else:
                dotnet = 'C:\\KChatDotNet\\dotnet.exe'
                app_project, test_project = dotnet_projects(self.job['files'])
                self.phase = 'Vérification des déclarations Win32 contre le SDK Windows'
                self.run(
                    [
                        os.sys.executable,
                        '-I',
                        str(Path(__file__).with_name('sdk_probe.py')),
                        'csharp',
                        str(self.source),
                    ],
                    timeout=45,
                )
                versions['compiler'] = self.run([dotnet, '--version'], timeout=30, capture=True)
                self.phase = 'Tests C# sous Windows'
                self.run([dotnet, 'run', '--project', test_project, '-c', 'Release'], cwd=self.source, timeout=1200)
                self.phase = 'Publication C# graphique autonome Windows x64'
                self.run(
                    [
                        dotnet,
                        'publish',
                        app_project,
                        '-c',
                        'Release',
                        '-r',
                        'win-x64',
                        '--self-contained',
                        'true',
                        '-p:UseAppHost=true',
                        '-p:PlatformTarget=x64',
                        '-o',
                        str(out),
                    ],
                    cwd=self.source,
                    timeout=3600,
                )
            if profile in ('cpp-cmake', 'rust-cargo') and executable != 'app.exe':
                self.publish_executable(out, executable)
            self.phase = 'Contrôle du binaire graphique Windows et des sources'
            with read_project(out / executable, self.project) as binary:
                verify_pe_stream(binary, gui=True)
            self.phase = 'Ouverture de l’application native Windows'
            runtime_file = self.run_dir / 'runtime-proof.json'
            self.run(
                [
                    'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe',
                    '-NoProfile',
                    '-NonInteractive',
                    '-ExecutionPolicy',
                    'Bypass',
                    '-File',
                    str(Path(__file__).with_name('runtime_probe.ps1')),
                    '-Directory',
                    str(out),
                    '-Executable',
                    executable,
                    '-Output',
                    str(runtime_file),
                ]
                + (['-ExpectedName', self.job['application_name']] if self.job.get('application_name') else []),
                timeout=45,
            )
            with read_project(runtime_file, self.project) as proof:
                runtime = json.loads(proof.read().decode('utf-8-sig'))
            functional = None
            if self.job.get('acceptance_profile'):
                if self.job['acceptance_profile'] == 'calculator-native-v2':
                    self.phase = 'Recette indépendante native : calculs, boutons et clavier'
                    functional = self.native_calculator_probe(out, executable)
                elif self.job['acceptance_profile'] != 'calculator-basic-v1':
                    raise ValueError('Recette fonctionnelle inconnue.')
            if self.job.get('acceptance_profile') == 'calculator-basic-v1':
                self.phase = 'Recette indépendante : boutons de la calculatrice Windows'
                functional_file = self.run_dir / 'functional-proof.json'
                self.run(
                    [
                        'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe',
                        '-NoProfile',
                        '-NonInteractive',
                        '-ExecutionPolicy',
                        'Bypass',
                        '-File',
                        str(Path(__file__).with_name('calculator_probe.ps1')),
                        '-Directory',
                        str(out),
                        '-Executable',
                        executable,
                        '-Output',
                        str(functional_file),
                    ],
                    timeout=90,
                )
                with read_project(functional_file, self.project) as proof:
                    functional = json.loads(proof.read().decode('utf-8-sig'))
                if not functional.get('success'):
                    raise ValueError('Recette fonctionnelle échouée.')
            for name, content in self.job['files'].items():
                with read_project(self.source / name, self.project) as stream:
                    if stream.read() != content.encode('utf-8'):
                        raise ValueError('Le build a modifié un fichier source : ' + name)
            report = {
                'profile': profile,
                'revision': self.job['revision'],
                'source_sha256': self.job['source_sha256'],
                'native_pe_verified': True,
                'tests': 'passed',
                'compiler_account': 'KChatCompiler',
                'executable': executable,
                'native_runtime': runtime,
                'visual_windows_execution': 'native startup checked; no visual inspection',
                'functional_coverage': 'project tests and native startup only',
                'toolchain': versions,
                'commands': self.commands,
            }
            if functional:
                report['functional_qa'] = functional
                report['functional_coverage'] = (
                    'project tests, native startup and protected independent calculator GUI checks'
                )
            archive = self.log.with_name('artifact-' + self.job['id'] + '.zip')
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
                for path in sorted(out.rglob('*')):
                    if path.is_file() and path.suffix.lower() != '.pdb' and path.name != 'runtime-launch.log':
                        if path.is_symlink():
                            raise ValueError('Lien symbolique dans les livrables.')
                        with (
                            read_project(path, self.project) as stream,
                            output.open('app/' + path.relative_to(out).as_posix(), 'w') as target,
                        ):
                            shutil.copyfileobj(stream, target)
                for name, content in self.job['files'].items():
                    output.writestr('sources/' + name, content.encode('utf-8'))
                # A resolved Cargo lock is a build output if absent from the submitted revision.
                if profile == 'rust-cargo' and 'Cargo.lock' not in self.job['files']:
                    with read_project(self.source / 'Cargo.lock', self.project) as stream:
                        output.writestr('resolved/Cargo.lock', stream.read())
                output.writestr('build-report.json', json.dumps(report, ensure_ascii=False))
                output.writestr(
                    'project.json',
                    json.dumps({k: self.job[k] for k in ('project', 'revision', 'profile', 'source_sha256')}),
                )
                output.writestr(
                    'LIRE-MOI.txt',
                    'Extraire tout le ZIP avant utilisation.\nLancer app/'
                    + executable
                    + ' (conserver toutes les DLL à côté).\nLes sources sont dans sources/.\n',
                )
            return archive, report
        except Exception as error:
            try:
                self.summarize_errors(error)
            except (OSError, ValueError):
                pass
            if (
                self.job.get('acceptance_profile') == 'calculator-native-v2'
                and not self.lost.is_set()
                and not (self.run_dir / 'functional-proof.json').exists()
            ):
                try:
                    self.native_calculator_probe(
                        self.run_dir / 'publish', self.job.get('executable', 'app.exe'), diagnostic=True
                    )
                except Exception:
                    pass  # Never replace the original compile/test failure.
            if self.job['profile'] == 'rust-cargo' and not self.lost.is_set():
                try:
                    self.run(
                        [
                            os.sys.executable,
                            '-I',
                            str(Path(__file__).with_name('sdk_probe.py')),
                            'rust',
                            str(self.source),
                            self.env['CARGO_HOME'],
                            str(self.log),
                        ],
                        timeout=30,
                    )
                except Exception:
                    pass  # Preserve the original compiler failure.
            raise
        finally:
            self.stop.set()
            thread.join(timeout=45)
