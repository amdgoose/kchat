"""Account-scoped startup checks; browsers receive only public files and no network."""

import json, os, secrets, subprocess, threading
from pathlib import Path
import httpx
import account_tools as account

_CHECKS = threading.BoundedSemaphore(2)


def request(native, path, click=None):
    key = account.DATA / 'tools-bridge.key'
    if not key.is_file():
        return {'available': False, 'error': 'Contrôle navigateur indisponible.', 'functional_tested': False}
    try:
        response = httpx.post(
            'http://127.0.0.1:9121/sites/check',
            headers={'X-KChat-Tools': key.read_text().strip()},
            json={'native': native, 'args': {'path': path, 'click': click or []}},
            timeout=30,
            trust_env=False,
        )
        response.raise_for_status()
        return response.json()
    except (OSError, ValueError, httpx.HTTPError):
        return {
            'available': False,
            'error': 'Le contrôle navigateur n’a pas pu terminer. Fonctionnement non vérifié.',
            'functional_tested': False,
        }


def check(args, native, *, image):
    import site_workflow

    u = account.identity(native)
    args = {**args, 'path': site_workflow.relative_path(u, args.get('path', 'index.html'))}
    result = _check(args, native, image=image)
    result.update(
        path=args['path'],
        source={
            'tool': 'kchat_workspace',
            'arguments': {'action': 'import', 'file': 'site:' + args['path'], 'path': '/workspace/' + args['path']},
        },
        instruction='Le chemin ci-dessus est relatif à ton site, sans le nom du compte. Pour cliquer, utilise exactement buttons[].selector ; ne devine pas des ids. source.arguments importe la vraie version publiée pour lire puis patcher le fichier. Ensuite kchat_workspace action=export path=/workspace/CHEMIN fournit le vrai attachment_id à utiliser comme file_id dans publish ; un chemin n’est pas un file_id. Ne retape pas tout le HTML et ne télécharge pas ce site avec requests ou web_extract pour récupérer son code.',
    )
    site_workflow.record(native, args.get('path', 'index.html'), result)
    return result


def _check(args, native, *, image):
    user = account.identity(native)
    path = account.site_path(args.get('path', 'index.html'))
    clicks = args.get('click') or []
    if (
        not isinstance(clicks, list)
        or len(clicks) > 4
        or any(not isinstance(value, str) or not 1 <= len(value) <= 120 for value in clicks)
    ):
        raise ValueError('Fournis au maximum quatre sélecteurs de boutons à essayer.')
    with account.db() as db:
        slug = db.execute('SELECT slug FROM account_sites WHERE owner=?', (user['id'],)).fetchone()
        owned = db.execute('SELECT 1 FROM site_files WHERE owner=? AND path=?', (user['id'], path)).fetchone()
    if not slug or not owned:
        raise ValueError('Page publiée introuvable dans ce compte.')
    root = (account.SITES / slug[0]).resolve()
    target = root / path
    if not target.resolve().is_relative_to(root) or not target.is_file():
        raise ValueError('Page publiée introuvable.')
    if target.suffix.lower() != '.html':
        raise ValueError('Le contrôle navigateur attend une page HTML.')
    if not _CHECKS.acquire(blocking=False):
        return {
            'available': False,
            'error': 'Deux contrôles navigateur sont déjà en cours.',
            'functional_tested': False,
        }
    name = 'kchat-site-check-' + secrets.token_hex(8)
    try:
        url = 'https://khassoum.toure.pro/sites/' + slug[0] + '/' + path
        headers = subprocess.run(
            [
                'curl',
                '--noproxy',
                '*',
                '-fsSI',
                '--max-time',
                '3',
                '--resolve',
                'khassoum.toure.pro:443:127.0.0.1',
                url,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        csp = next(
            (
                line.split(':', 1)[1].strip()
                for line in headers.stdout.splitlines()
                if line.lower().startswith('content-security-policy:')
            ),
            None,
        )
        if not csp:
            raise ValueError('La politique de la page publiée est indisponible ; contrôle non effectué.')
        job = {'slug': slug[0], 'path': path, 'csp': csp, 'click': clicks}
        command = [
            'docker',
            'run',
            '--rm',
            '--name',
            name,
            '--network',
            'none',
            '--cap-drop',
            'ALL',
            '--security-opt',
            'no-new-privileges',
            '--read-only',
            '--user',
            f'{os.getuid()}:{os.getgid()}',
            '--env',
            'HOME=/tmp/home',
            '--env',
            'TMPDIR=/tmp',
            '--env',
            'XDG_CACHE_HOME=/tmp/cache',
            '--tmpfs',
            '/tmp:rw,nosuid,nodev,size=256m',
            '--shm-size',
            '128m',
            '--memory',
            '768m',
            '--cpus',
            '1',
            '--pids-limit',
            '256',
            '-v',
            str(Path(__file__).with_name('site_runtime_worker.py')) + ':/probe.py:ro',
            '-v',
            str(root) + ':/site:ro',
            '--entrypoint',
            '/usr/local/bin/python',
            image,
            '/probe.py',
            json.dumps(job),
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=23, check=True)
        return {**json.loads(result.stdout), 'url': url}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {
            'available': False,
            'error': 'Contrôle navigateur interrompu : ' + str(error)[:350],
            'functional_tested': False,
        }
    finally:
        try:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=5)
        finally:
            _CHECKS.release()
