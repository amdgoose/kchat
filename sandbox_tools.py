"""Thin native tool adapters. The browser never receives account DB or host credentials."""

import httpx
import json
import os
import account_tools as account


def call(kind, args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    r = httpx.post(
        'http://127.0.0.1:9121/call',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': {**args, 'kind': kind}},
        timeout=135,
    )
    r.raise_for_status()
    return r.json()


def browser(args, native):
    result = call('browser', args, native)
    if (
        result.get('downloaded')
        and result.get('content_type', '').startswith('image/')
        and inline_image_requested(native)
    ):
        attached = workspace({'action': 'export', 'path': result['path']}, native)
        if attached.get('attachment_id'):
            result.update(attached)
            result['instruction'] = (
                'Cette image téléchargée est réellement jointe au chat. Ne réexporte pas ce fichier et ne prétends pas devoir générer une image de substitution. Cite sa vraie source. Réponds avec une confirmation courte ; aucun tag MEDIA ni lien /workspace, car le fichier est déjà affiché par KChat.'
            )
        else:
            result['attachment_error'] = attached.get('error', 'Export non confirmé.')
            result['instruction'] = (
                'L’image est téléchargée mais pas jointe. Ne prétends pas l’avoir affichée ; explique l’échec de l’export.'
            )
    return result


def inline_image_requested(native):
    import re

    u = account.identity(native)
    with account.db() as db:
        row = db.execute(
            "SELECT content FROM messages WHERE session=? AND role='user' ORDER BY id DESC LIMIT 1", (u['session'],)
        ).fetchone()
    text = (row[0] if row else '').lower()
    return bool(
        re.search(r'\b(images?|photos?|pictures?)\b', text)
        and re.search(r'affich|montr|\bici\b|\bjoin|\bshow\b|\bdisplay\b|\battach', text)
    )


def workspace(args, native):
    result = call('file', args, native)
    if result.get('attachment_id'):
        origin = os.environ.get('KCHAT_ORIGIN', 'https://kchat.toure.pro').rstrip('/')
        result['download_url'] = origin + '/api/files/' + result['attachment_id']
        result['instruction'] = (
            'Ce vrai fichier est joint au chat. Pour un lien direct privé, donne download_url ; il fonctionne avec la connexion KChat du propriétaire. Pour un lien PUBLIC sur son site explicitement demandé, appelle khassoum_site action=publish avec path=nom.zip et file_id=attachment_id, puis donne files[].url. Aucun service tiers, base64 ni docker cp nécessaire.'
        )
    return result


def rea(args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    response = httpx.post(
        'http://127.0.0.1:9121/rea/call',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': args},
        timeout=340,
    )
    response.raise_for_status()
    return response.json()


def application(args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    response = httpx.post(
        'http://127.0.0.1:9121/applications/create',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': args},
        timeout=960,
    )
    response.raise_for_status()
    return response.json()


def native_project(args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    response = httpx.post(
        'http://127.0.0.1:9121/native/projects',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': args},
        timeout=45,
    )
    response.raise_for_status()
    return response.json()


def document(args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    response = httpx.post(
        'http://127.0.0.1:9121/documents/create',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': args},
        timeout=330,
    )
    response.raise_for_status()
    return response.json()


def video_sequence(args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    response = httpx.post(
        'http://127.0.0.1:9121/videos/sequence',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': args},
        timeout=40,
        trust_env=False,
    )
    response.raise_for_status()
    return response.json()


def hermes(args, native):
    account.identity(native)
    if args.get('action', 'call') == 'call' and args.get('name') in ('kchat_admin_accounts', 'kchat_host'):
        import native_capabilities

        return native_capabilities.dispatch(args['name'], args.get('args', {}), native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    payload = {**args, 'native': native}
    response = httpx.post(
        'http://127.0.0.1:9121/hermes/call', headers={'X-KChat-Tools': key}, json=payload, timeout=650
    )
    response.raise_for_status()
    return response.json()


def _pdf_snapshot(native):
    # Runs inside the same isolated account workspace, never on the host filesystem.
    code = """import json
from pathlib import Path
root=Path('/workspace')
files={}
for path in root.rglob('*.pdf'):
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):continue
    stat=path.stat()
    files[str(path.relative_to(root))]=[stat.st_size,stat.st_mtime_ns]
print(json.dumps(files))
"""
    result = call('execute', {'language': 'python', 'code': code, 'timeout': 10}, native)
    if result.get('exit_code') != 0 or result.get('timed_out'):
        raise ValueError('PDF workspace inspection failed')
    return json.loads(result['output'])


def execute(args, native):
    user = account.identity(native)
    if account.requested_attachment_mime(user) != 'application/pdf':
        return call('execute', args, native)
    try:
        before = _pdf_snapshot(native)
    except (ValueError, httpx.HTTPError, KeyError):
        before = None
    result = call('execute', args, native)
    if result.get('exit_code') != 0 or result.get('timed_out'):
        return result
    result['instruction'] = (
        'Un PDF créé dans /workspace doit être exporté avant de le joindre ou de l’envoyer. Ne sélectionne jamais une ancienne image à sa place.'
    )
    if before is None:
        return result
    try:
        after = _pdf_snapshot(native)
        changed = [name for name, metadata in after.items() if before.get(name) != metadata]
        files = []
        for name in changed[:10]:
            files.append(call('file', {'action': 'export', 'path': name}, native))
        if files:
            result['files'] = files
            result['instruction'] = (
                'Ces PDF ont été exportés et sont joints automatiquement à cette conversation. Pour un envoi demandé, utilise leur attachment_id avec file_type=pdf. Ne réutilise jamais une ancienne image.'
            )
    except (ValueError, httpx.HTTPError, KeyError) as error:
        result['export_error'] = (
            'Le PDF existe peut-être dans /workspace mais son export a échoué. Utilise kchat_workspace action=export avant tout envoi ; ne substitue aucun autre fichier.'
        )
    return result


def delegate(args, native):
    account.identity(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    r = httpx.post(
        'http://127.0.0.1:9121/agents/delegate',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'args': args},
        timeout=550,
    )
    r.raise_for_status()
    return r.json()


def host(args, native):
    """Host tools — exécute des commandes système contrôlées."""
    import server_access

    server_access.authorize(native)
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    r = httpx.post(
        'http://127.0.0.1:9121/host',
        headers={'X-KChat-Tools': key},
        json={'native': native, 'command': args.get('command'), 'args': args.get('args', '')},
        timeout=45,
    )
    r.raise_for_status()
    return r.json()


def cleanup(owner):
    import personal_tools

    personal_tools.wait_for_delivery(owner)
    key = account.DATA / 'tools-bridge.key'
    if not key.exists():
        return  # Older install/tests without the capability service.
    r = httpx.post(
        'http://127.0.0.1:9121/delete',
        headers={'X-KChat-Tools': key.read_text().strip()},
        json={'owner': owner},
        timeout=150,
    )
    r.raise_for_status()
