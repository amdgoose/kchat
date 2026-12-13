"""KChat Windows worker. Python stdlib; run under a dedicated Windows user.

Outbound HTTPS polling, fixed WezTerm recipe, persistent checkout/Cargo cache,
lease fencing, bounded command execution, and retryable result delivery.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import secrets
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from native_recipes import PROFILES, GENERIC, RUST, validate_sources

UPSTREAM = {
    'repository': 'https://github.com/wezterm/wezterm.git',
    'tag': '20240203-110809-5046fc22',
    'commit': '5046fc225992db6ba2ef8812743fadfdfe4b184a',
}
RUST_TOOLCHAIN = '1.75.0-x86_64-pc-windows-msvc'
PROFILE = 'wezterm-ssh'
ID = re.compile(r'^[a-f0-9]{32}$')
OVERLAY = {'kchat.lua', 'sessions.json', 'README-client.md'}


class LeaseLost(RuntimeError):
    pass


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_pe(path, gui=False):
    with Path(path).open('rb') as stream:
        verify_pe_stream(stream, gui)


def verify_pe_stream(stream, gui=False):
    header = stream.read(64)
    if len(header) != 64 or header[:2] != b'MZ':
        raise ValueError('Exécutable PE Windows manquant.')
    offset = struct.unpack_from('<I', header, 60)[0]
    if offset > 1024 * 1024:
        raise ValueError('En-tête PE invalide.')
    stream.seek(offset)
    pe = stream.read(96)
    if len(pe) < 96 or pe[:4] != b'PE\0\0' or struct.unpack_from('<H', pe, 4)[0] != 0x8664:
        raise ValueError('Binaire Windows x64 invalide.')
    if gui and struct.unpack_from('<H', pe, 92)[0] != 2:
        raise ValueError('Le binaire doit utiliser le sous-système graphique Windows.')


def write_profile(directory, files):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        if name not in OVERLAY:
            raise ValueError('Fichier de profil non autorisé.')
        # Preserve revision bytes on Windows; implicit CRLF conversion changes
        # the source hash and must never invalidate an otherwise correct build.
        (directory / name).write_text(content, encoding='utf-8', newline='\n')


class Client:
    def __init__(self, config):
        self.base = config['server'].rstrip('/')
        parsed = urllib.parse.urlsplit(self.base)
        if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
            raise ValueError('server doit être une origine HTTPS, sans identifiants ni chemin.')
        if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')):
            raise ValueError('HTTPS obligatoire (HTTP permis seulement pour les tests localhost).')
        self.token = Path(config['token_file']).read_text(encoding='utf-8').strip()
        if len(self.token) < 40:
            raise ValueError('Jeton worker invalide.')

    def post(self, path, payload):
        request = urllib.request.Request(
            self.base + '/api/native-worker/' + path,
            data=json.dumps(payload).encode(),
            headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403, 409):
                raise LeaseLost('Autorisation ou bail refusé (' + str(error.code) + ').') from None
            raise

    def upload(self, job, archive):
        with archive.open('rb') as stream:
            request = urllib.request.Request(
                self.base + '/api/native-worker/artifacts/' + job['id'],
                data=stream,
                method='PUT',
                headers={
                    'Authorization': 'Bearer ' + self.token,
                    'X-KChat-Lease': job['lease'],
                    'X-Content-SHA256': sha256(archive),
                    'Content-Type': 'application/zip',
                    'Content-Length': str(archive.stat().st_size),
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if error.code in (401, 403, 409):
                    raise LeaseLost('Livraison refusée : bail expiré ou annulé.') from None
                raise


def kill_tree(process):
    if process.poll() is not None:
        return
    if getattr(process, 'job', None):
        process.kill()
    elif os.name == 'nt':
        subprocess.run(
            ['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:  # Unit tests run on either OS; production refuses non-Windows.
        process.kill()
    if process.poll() is None:
        process.kill()
    process.wait(timeout=20)


class Builder:
    def __init__(self, root, job, client):
        if job.get('profile') != PROFILE or job.get('upstream') != UPSTREAM:
            raise ValueError('Recette ou origine non autorisée par ce worker.')
        if not ID.fullmatch(job.get('project', '')) or not ID.fullmatch(job.get('id', '')):
            raise ValueError('Identifiant de projet invalide.')
        if set(job.get('files', {})) != OVERLAY or any(not isinstance(v, str) for v in job['files'].values()):
            raise ValueError('Fichiers de profil invalides.')
        digest = hashlib.sha256(json.dumps(job['files'], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if digest != job['source_sha256']:
            raise ValueError('Révision corrompue.')
        self.job = job
        self.client = client
        self.project = Path(root).resolve() / 'projects' / job['project']
        self.project.mkdir(parents=True, exist_ok=True)
        self.source = self.project / 'upstream'
        self.run_dir = self.project / 'builds' / job['id']
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.log = self.run_dir / 'build.log'
        self.phase = 'Préparation Windows'
        self.deadline = time.monotonic() + min(5400, max(60, job['budget_seconds']))
        self.lost = threading.Event()
        self.stop = threading.Event()
        self.last_heartbeat = time.monotonic()
        self.commands = []
        self.env = os.environ.copy()
        # The pinned upstream build.rs copies DLLs into <repo>/target/<profile>.
        # Keep Cargo there too; moving it elsewhere breaks a clean Windows build.
        self.env['CARGO_TARGET_DIR'] = str(self.source / 'target')
        self.env['CARGO_TERM_COLOR'] = 'never'

    def tail(self):
        if not self.log.exists():
            return ''
        with self.log.open('rb') as stream:
            stream.seek(max(0, self.log.stat().st_size - 24000))
            return stream.read().decode('utf-8', errors='replace')

    def heartbeat(self):
        while not self.stop.is_set():
            try:
                self.client.post(
                    'heartbeat',
                    {
                        'build': self.job['id'],
                        'lease': self.job['lease'],
                        'phase': self.phase,
                        'diagnostic': self.tail(),
                    },
                )
                self.last_heartbeat = time.monotonic()
            except LeaseLost:
                self.lost.set()
                return
            except (OSError, ValueError):
                if time.monotonic() - self.last_heartbeat > 90:
                    self.lost.set()
                    return
            self.stop.wait(15)

    def run(self, command, cwd=None, timeout=1200, capture=False):
        if self.lost.is_set():
            raise LeaseLost('Bail Windows perdu ; sources conservées.')
        remaining = min(timeout, self.deadline - time.monotonic())
        if remaining <= 0:
            raise TimeoutError('Budget du build Windows atteint ; reprise possible.')
        self.commands.append(command)
        with self.open_log() as output:
            output.write(('\n$ ' + subprocess.list2cmdline(command) + '\n').encode())
            output.flush()
            offset = output.tell()
            process = self.start_process(command, cwd or self.project, output)
            started = time.monotonic()
            try:
                while process.poll() is None:
                    if self.lost.is_set():
                        raise LeaseLost('Build annulé ou worker remplacé.')
                    if time.monotonic() - started >= remaining:
                        raise TimeoutError('Délai de commande atteint : ' + command[0])
                    self.stop.wait(0.3)
            finally:
                kill_tree(process)
            if process.returncode:
                raise RuntimeError(
                    'Commande échouée (' + str(process.returncode) + ') : ' + subprocess.list2cmdline(command)
                )
        if capture:
            with self.log.open('rb') as source:
                source.seek(offset)
                return source.read().decode('utf-8', errors='replace').strip()

    def start_process(self, command, cwd, output):
        return subprocess.Popen(
            command,
            cwd=cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )

    def open_log(self):
        return self.log.open('ab')

    def build(self):
        thread = threading.Thread(target=self.heartbeat, daemon=True)
        thread.start()
        try:
            self.phase = 'Vérification Rust MSVC et outils Windows'
            for program in ('git', 'rustup', 'cargo', 'cmake', 'perl', 'cl', 'rc'):
                if not shutil.which(program):
                    raise RuntimeError('Outil absent : ' + program + '. Démarrer dans Developer PowerShell x64.')
            self.run(['rustup', 'run', RUST_TOOLCHAIN, 'rustc', '--version'], timeout=30)
            self.phase = 'Récupération des sources WezTerm épinglées'
            if not (self.source / '.git').exists():
                if self.source.exists():
                    raise RuntimeError('Dossier upstream existant sans dépôt Git ; conservé pour inspection.')
                staging = self.project / ('checkout-' + secrets.token_hex(6))
                self.run(
                    ['git', 'clone', '--depth', '1', '--branch', UPSTREAM['tag'], UPSTREAM['repository'], str(staging)],
                    timeout=900,
                )
                # A killed clone never becomes the canonical persistent checkout.
                staging.rename(self.source)
            actual = self.run(['git', 'rev-parse', 'HEAD'], cwd=self.source, capture=True, timeout=30)
            if actual != UPSTREAM['commit']:
                raise RuntimeError('Le checkout ne correspond pas au commit WezTerm autorisé.')
            dirty = self.run(
                ['git', 'status', '--porcelain', '--untracked-files=no'], cwd=self.source, capture=True, timeout=30
            )
            if dirty:
                raise RuntimeError('Sources amont modifiées localement ; ne pas écraser ces changements.')
            self.run(
                ['git', '-c', 'protocol.file.allow=never', 'submodule', 'update', '--init', '--recursive'],
                cwd=self.source,
                timeout=1200,
            )
            cargo = ['rustup', 'run', RUST_TOOLCHAIN, 'cargo']
            self.phase = 'Tests des composants de terminal'
            self.run(
                cargo + ['test', '--locked', '-p', 'termwiz', '-p', 'wezterm-term', '--lib'],
                cwd=self.source,
                timeout=1800,
            )
            self.phase = 'Compilation Windows native de WezTerm'
            self.run(
                cargo
                + ['build', '--locked', '--release', '-p', 'wezterm', '-p', 'wezterm-gui', '-p', 'wezterm-mux-server'],
                cwd=self.source,
                timeout=3600,
            )
            self.phase = 'Vérification PE et configuration SSH'
            release = self.source / 'target' / 'release'
            for name in ('wezterm.exe', 'wezterm-gui.exe', 'wezterm-mux-server.exe'):
                verify_pe(release / name, gui=name == 'wezterm-gui.exe')
            # Load Lua with the actual upstream binary, without opening a GUI.
            overlay = self.run_dir / 'profile'
            write_profile(overlay, self.job['files'])
            self.run(
                [str(release / 'wezterm.exe'), '--config-file', str(overlay / 'kchat.lua'), 'show-keys'],
                cwd=overlay,
                timeout=60,
            )
            self.run([str(release / 'wezterm.exe'), '--version'], timeout=30)
            report = {
                'upstream_commit': UPSTREAM['commit'],
                'revision': self.job['revision'],
                'source_sha256': self.job['source_sha256'],
                'native_pe_verified': True,
                'terminal_unit_tests': 'passed',
                'configuration_load': 'passed',
                'visual_windows_execution': 'not performed',
                'ssh_connections': 'not tested',
                'rust_toolchain': RUST_TOOLCHAIN,
                'commands': self.commands,
            }
            self.phase = 'Archivage du client natif'
            archive = self.package(release, overlay, report)
            return archive, report
        finally:
            self.stop.set()
            thread.join(timeout=45)

    def package(self, release, overlay, report):
        archive = self.run_dir / 'KChat-SSH-Windows-x64.zip'
        # Mirror the required upstream Windows runtime assets; don't ship PDBs/build cache.
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
            for name in ('wezterm.exe', 'wezterm-gui.exe', 'wezterm-mux-server.exe'):
                output.write(release / name, name)
            for folder in ('conhost', 'angle'):
                for asset in sorted((self.source / 'assets' / 'windows' / folder).glob('*')):
                    if asset.is_file():
                        output.write(asset, asset.name)
            mesa = self.source / 'assets' / 'windows' / 'mesa' / 'opengl32.dll'
            if mesa.is_file():
                output.write(mesa, 'mesa/opengl32.dll')
            for name in OVERLAY:
                output.write(overlay / name, name)
            output.write(self.source / 'LICENSE.md', 'LICENSE-WezTerm.md')
            for license_file in (self.source / 'assets' / 'fonts').rglob('*'):
                if license_file.is_file() and any(
                    x in license_file.name.lower() for x in ('license', 'ofl', 'copying')
                ):
                    output.write(
                        license_file,
                        'licenses/fonts/' + license_file.relative_to(self.source / 'assets' / 'fonts').as_posix(),
                    )
            output.writestr(
                'project.json',
                json.dumps(
                    {
                        'profile': PROFILE,
                        'upstream': UPSTREAM,
                        'revision': self.job['revision'],
                        'source_sha256': self.job['source_sha256'],
                    },
                    indent=2,
                ),
            )
            output.writestr('build-report.json', json.dumps(report, indent=2))
            output.writestr(
                'Start-KChat-SSH.vbs',
                'Set fs = CreateObject("Scripting.FileSystemObject")\r\n'
                'Set sh = CreateObject("WScript.Shell")\r\n'
                'd = fs.GetParentFolderName(WScript.ScriptFullName)\r\n'
                'sh.CurrentDirectory = d\r\n'
                'sh.Run Chr(34) & d & "\\wezterm-gui.exe" & Chr(34) & " --config-file " & Chr(34) & d & "\\kchat.lua" & Chr(34) & " start", 1, False\r\n',
            )
        return archive


def deliver(client, pending):
    """The outbox survives network errors and worker restarts; never rebuild to retry upload."""
    value = json.loads(pending.read_text(encoding='utf-8'))
    job = value['job']
    client.post('heartbeat', {'build': job['id'], 'lease': job['lease'], 'phase': 'Livraison du résultat'})
    if value['success']:
        client.upload(job, Path(value['archive']))
    client.post(
        'finish',
        {
            'build': job['id'],
            'lease': job['lease'],
            'success': value['success'],
            'report': value['report'],
            'diagnostic': value['diagnostic'],
        },
    )
    pending.unlink()


def perform(root, job, client):
    builder = None
    try:
        if job.get('profile') in GENERIC:
            from generic_builder import GenericBuilder

            builder = GenericBuilder(root, job, client)
        else:
            builder = Builder(root, job, client)
        archive, report = builder.build()
        return {'job': job, 'success': True, 'archive': str(archive), 'report': report, 'diagnostic': ''}
    except Exception as error:
        diagnostic = str(error)
        if builder is not None:
            try:
                diagnostic += '\n' + builder.tail()
            except (OSError, ValueError):
                diagnostic += '\nJournal Windows indisponible.'
        return {'job': job, 'success': False, 'report': {}, 'diagnostic': diagnostic}


def serve(config):
    if os.name != 'nt':
        raise RuntimeError('Ce worker doit être exécuté sous Windows x64.')
    root = Path(config['root']).resolve()
    root.mkdir(parents=True, exist_ok=True)
    client = Client(config)
    # Cross-process exclusion also prevents duplicate local compilation after a restart.
    import msvcrt

    with (root / 'worker.lock').open('a+b') as lock:
        lock.seek(0)
        lock.write(b'1')
        lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        pending = root / 'pending-result.json'
        while True:
            try:
                if pending.exists():
                    try:
                        deliver(client, pending)
                    except LeaseLost:
                        pending.replace(root / ('orphaned-result-' + str(time.time_ns()) + '.json'))
                        print('Ancien bail expiré ; résultat conservé localement.', flush=True)
                    continue
                response = client.post('claim', {'platform': 'windows', 'profiles': list(PROFILES), 'version': 2})
                job = response.get('job')
                if not job:
                    time.sleep(10)
                    continue
                print('Build ' + job['id'] + ' — révision ' + str(job['revision']), flush=True)
                result = perform(root, job, client)
                temporary = pending.with_suffix('.tmp')
                temporary.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
                temporary.replace(pending)
            except KeyboardInterrupt:
                raise
            except (OSError, ValueError, RuntimeError) as error:
                print('Worker : ' + str(error), flush=True)
                time.sleep(15)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    serve(json.loads(Path(args.config).read_text(encoding='utf-8-sig')))


if __name__ == '__main__':
    sys.modules['worker'] = sys.modules[__name__]
    main()
