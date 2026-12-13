"""Operator-only REA image updates from official stable npm/GitHub releases."""

import base64
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time
import urllib.request

BASE_IMAGE = 'kchat-private-tools:rea-v2'
BASE_VERSION = '6.5.0'
VERSION = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+$')
IMAGE = re.compile(r'^kchat-private-tools:rea-(?:v[0-9]+|update-[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{12})$')
GITHUB = 'https://api.github.com/repos/morluto/rea/releases/'
REGISTRY = 'https://registry.npmjs.org/rea-agents'


def version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError('Version stable REA invalide.')
    return tuple(map(int, value.split('.')))


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(6) + '.tmp')
    try:
        with open(tmp, 'x', encoding='utf-8') as stream:
            os.chmod(tmp, 0o600)
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        tmp.unlink(missing_ok=True)


def descriptor(data):
    path = Path(data) / 'rea-runtime.json'
    if not path.exists():
        return {'image': BASE_IMAGE, 'version': BASE_VERSION}
    value = json.loads(path.read_text())
    if not isinstance(value, dict) or not IMAGE.fullmatch(str(value.get('image', ''))):
        raise ValueError('Image REA active invalide.')
    version(value.get('version'))
    return value


def allowed(data, user):
    if user.get('_agent_run'):
        return False
    try:
        policy = json.loads((Path(data) / 'server-access.json').read_text())
        owners = policy.get('rea_update_owners', [])
        return isinstance(owners, list) and user['id'] in owners
    except (OSError, ValueError, TypeError, KeyError):
        return False


def fetch_json(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'KChat-REA-Updater/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=25) as response:
        raw = response.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError('Métadonnées officielles trop volumineuses.')
    return json.loads(raw)


def releases():
    npm = fetch_json(REGISTRY + '/latest')
    published = npm.get('version')
    version(published)
    repository = npm.get('repository', {})
    repository = repository.get('url', '') if isinstance(repository, dict) else repository
    if repository not in ('git+https://github.com/morluto/rea.git', 'https://github.com/morluto/rea.git'):
        raise ValueError('Le paquet npm ne référence pas le dépôt REA officiel.')
    latest = fetch_json(GITHUB + 'latest')
    tag = latest.get('tag_name', '')
    announced = tag.removeprefix('rea-agents-')
    version(announced)
    if tag != 'rea-agents-' + announced or latest.get('draft') or latest.get('prerelease'):
        raise ValueError('La publication GitHub n’est pas une version stable officielle.')
    # A publication lag must not make an unreleased source tree executable.
    release = latest if published == announced else fetch_json(GITHUB + 'tags/rea-agents-' + published)
    if release.get('tag_name') != 'rea-agents-' + published or release.get('draft') or release.get('prerelease'):
        raise ValueError('Le paquet publié ne correspond pas à une release stable GitHub.')
    dist = npm.get('dist', {})
    integrity = dist.get('integrity', '')
    expected = REGISTRY + '/-/rea-agents-' + published + '.tgz'
    if dist.get('tarball') != expected or not re.fullmatch(r'sha512-[A-Za-z0-9+/]{86}==', integrity):
        raise ValueError('Archive officielle ou empreinte SHA-512 absente/invalide.')
    return {
        'published': published,
        'announced': announced,
        'integrity': integrity,
        'tarball': expected,
        'release_url': 'https://github.com/morluto/rea/releases/tag/rea-agents-' + announced,
    }


def archive(metadata, path):
    digest = hashlib.sha512()
    total = 0
    request = urllib.request.Request(metadata['tarball'], headers={'User-Agent': 'KChat-REA-Updater/1.0'})
    with urllib.request.urlopen(request, timeout=45) as source, open(path, 'xb') as target:
        if source.geturl() != metadata['tarball']:
            raise ValueError('Redirection inattendue de l’archive officielle.')
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            total += len(block)
            if total > 80 * 1024 * 1024:
                raise ValueError('Archive REA supérieure à 80 Mo.')
            digest.update(block)
            target.write(block)
    actual = 'sha512-' + base64.b64encode(digest.digest()).decode()
    if actual != metadata['integrity']:
        raise ValueError('L’empreinte SHA-512 de l’archive REA ne correspond pas à npm.')


class Updater:
    def __init__(self, data, source):
        self.data = Path(data)
        self.source = Path(source)
        self.root = self.data / 'rea-updates'
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def write_job(self, job, **fields):
        job.update(fields, updated=time.time())
        atomic(self.root / (job['id'] + '.json'), job)
        return job

    def lock(self):
        stream = open(self.root / 'update.lock', 'a+')
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stream.close()
            return None
        return stream

    def status(self, jid=None):
        if jid is None:
            latest = self.root / 'latest.json'
            if not latest.exists():
                return {
                    'state': 'completed',
                    'outcome': 'idle',
                    'installed': descriptor(self.data)['version'],
                    'message': 'Aucune mise à jour REA en cours.',
                }
            jid = json.loads(latest.read_text())['id']
        if not isinstance(jid, str) or not re.fullmatch('[a-f0-9]{32}', jid):
            raise ValueError('Travail de mise à jour invalide.')
        job = json.loads((self.root / (jid + '.json')).read_text())
        if job['state'] in ('queued', 'running'):
            lock = self.lock()
            if lock:
                try:
                    active = descriptor(self.data)
                    if active.get('job') == jid:
                        self.write_job(
                            job,
                            state='completed',
                            outcome='updated',
                            installed=active['version'],
                            previous_version=active.get('previous', {}).get('version', job.get('installed')),
                            phase='Mise à jour activée',
                        )
                    else:
                        self.write_job(
                            job,
                            state='failed',
                            outcome='interrupted',
                            message='La vérification a été interrompue ; la dernière image activée reste en place.',
                        )
                finally:
                    lock.close()
        return {key: value for key, value in job.items() if key not in ('owner',)}

    def start(self, owner, check_only=False):
        lock = self.lock()
        if not lock:
            return self.status()
        job = {
            'id': secrets.token_hex(16),
            'owner': owner,
            'state': 'queued',
            'phase': 'Vérification des versions officielles…',
            'created': time.time(),
            'check_only': check_only,
        }
        try:
            self.write_job(job)
            atomic(self.root / 'latest.json', {'id': job['id']})
            threading.Thread(target=self.run, args=(job, lock), daemon=True, name='rea-update-' + job['id'][:8]).start()
        except BaseException:
            lock.close()
            raise
        return {key: value for key, value in job.items() if key != 'owner'}

    def command(self, args, log, timeout=600):
        result = subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=False)
        if result.returncode:
            raise RuntimeError(
                'Une commande de construction ou de validation a échoué. L’ancienne image est conservée.'
            )

    def candidate(self, job, metadata, current):
        build = self.root / job['id']
        build.mkdir(mode=0o700)
        self.write_job(job, phase='Téléchargement et vérification SHA-512 du paquet REA…')
        archive(metadata, build / 'rea-package.tgz')
        image = (
            'kchat-private-tools:rea-update-'
            + metadata['published']
            + '-'
            + hashlib.sha256(metadata['integrity'].encode()).hexdigest()[:12]
        )
        # Resolve the base tag once. The candidate cannot drift underneath the build.
        raw = subprocess.check_output(
            ['docker', 'image', 'inspect', current['image'], '--format', '{{.Id}}'], text=True, timeout=20
        ).strip()
        if not re.fullmatch(r'sha256:[a-f0-9]{64}', raw):
            raise ValueError('Image de base REA invalide.')
        base = 'kchat-private-tools:rea-base-' + raw.split(':')[1]
        subprocess.run(['docker', 'tag', raw, base], check=True, capture_output=True, timeout=20)
        import shutil

        for name in ('rea_runtime.py', 'smoke_rea_runtime.py'):
            shutil.copyfile(self.source / 'sandbox' / name, build / name)
        (build / 'Dockerfile').write_text(
            'FROM '
            + base
            + '\nUSER root\nCOPY rea-package.tgz /tmp/rea-package.tgz\nRUN HTTP_PROXY= HTTPS_PROXY= npm_config_proxy= npm_config_https_proxy= npm_config_engine_strict=true npm install --ignore-scripts --prefix /opt/rea --registry https://registry.npmjs.org /tmp/rea-package.tgz && rm /tmp/rea-package.tgz\nCOPY rea_runtime.py /opt/rea_runtime.py\nLABEL pro.toure.kchat.rea.version="'
            + metadata['published']
            + '"\n'
        )
        self.write_job(job, phase='Construction de la nouvelle image REA…')
        with open(build / 'validation.log', 'w') as log:
            self.command(['docker', 'build', '--tag', image, str(build)], log, 600)
            self.write_job(job, phase='Tests MCP, Ghidra, JavaScript et Rust dans un conteneur isolé…')
            name = 'kchat-rea-update-test-' + job['id']
            try:
                self.command(
                    [
                        'docker',
                        'run',
                        '--rm',
                        '--name',
                        name,
                        '--network',
                        'none',
                        '--user',
                        str(os.getuid()) + ':' + str(os.getgid()),
                        '--cap-drop',
                        'ALL',
                        '--security-opt',
                        'no-new-privileges',
                        '--read-only',
                        '--pids-limit',
                        '256',
                        '--memory',
                        '6g',
                        '--cpus',
                        '2',
                        '--tmpfs',
                        '/tmp:rw,nosuid,nodev,size=512m,mode=1777',
                        '--tmpfs',
                        '/workspace:rw,exec,nosuid,nodev,size=1536m,mode=1777',
                        '--mount',
                        'type=bind,source=' + str(build / 'smoke_rea_runtime.py') + ',target=/verify.py,readonly',
                        '--entrypoint',
                        'python',
                        image,
                        '/verify.py',
                    ],
                    log,
                    420,
                )
            finally:
                subprocess.run(['docker', 'rm', '-f', name], stdout=log, stderr=subprocess.STDOUT, timeout=25)
            actual = subprocess.check_output(
                [
                    'docker',
                    'run',
                    '--rm',
                    '--network',
                    'none',
                    '--read-only',
                    '--user',
                    str(os.getuid()) + ':' + str(os.getgid()),
                    '--entrypoint',
                    'node',
                    image,
                    '-p',
                    "require('/opt/rea/node_modules/rea-agents/package.json').version",
                ],
                text=True,
                timeout=30,
            ).strip()
            if actual != metadata['published']:
                raise ValueError('La version dans l’image ne correspond pas au paquet vérifié.')
        return image

    def activate(self, job, metadata, current, image):
        if version(metadata['published']) <= version(current['version']):
            raise ValueError('Une mise à jour ne peut pas rétrograder REA.')
        if descriptor(self.data) != current:
            raise ValueError('L’image active a changé pendant la validation ; activation annulée.')
        backup = self.root / job['id'] / 'previous-runtime.json'
        atomic(backup, current)
        active = {
            'image': image,
            'version': metadata['published'],
            'integrity': metadata['integrity'],
            'previous': current,
            'job': job['id'],
            'activated': time.time(),
        }
        atomic(self.data / 'rea-runtime.json', active)
        return active

    def run(self, job, lock):
        try:
            self.write_job(job, state='running')
            current = descriptor(self.data)
            metadata = releases()
            self.write_job(
                job,
                installed=current['version'],
                published=metadata['published'],
                announced=metadata['announced'],
                release_url=metadata['release_url'],
            )
            newer = version(metadata['published']) > version(current['version'])
            if job['check_only'] or not newer:
                outcome = (
                    'available'
                    if newer
                    else (
                        'awaiting_package'
                        if version(metadata['announced']) > version(current['version'])
                        else 'up_to_date'
                    )
                )
                self.write_job(job, state='completed', outcome=outcome, phase='Vérification terminée')
                return
            image = self.candidate(job, metadata, current)
            self.write_job(job, phase='Activation de l’image validée…')
            self.activate(job, metadata, current, image)
            self.write_job(
                job,
                state='completed',
                outcome='updated',
                installed=metadata['published'],
                previous_version=current['version'],
                phase='Mise à jour activée',
            )
        except Exception as error:
            active = descriptor(self.data)
            if active.get('job') == job['id']:
                self.write_job(
                    job,
                    state='completed',
                    outcome='updated',
                    installed=active['version'],
                    previous_version=active.get('previous', {}).get('version', job.get('installed')),
                    phase='Mise à jour activée',
                )
            else:
                self.write_job(
                    job, state='failed', outcome='failed', message=str(error)[:800], phase='Mise à jour non appliquée'
                )
        finally:
            lock.close()
