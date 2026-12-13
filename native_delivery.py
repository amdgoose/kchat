"""Deliver validated Windows archives to the owner's library and chat attachments."""

import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import unicodedata

from native_windows import MAX_ARTIFACT, Store

log = logging.getLogger('kchat.native_delivery')


def origin():
    return os.environ.get('KCHAT_ORIGIN', 'https://kchat.toure.pro').rstrip('/')


def retract_failed(data, owner, project, build):
    """Withdraw only this rejected native delivery; retain its historical build ZIP."""
    storage = Store(data)
    with storage.db() as native:
        storage.owned(native, owner, project)
        rejected = native.execute(
            'SELECT b.state,v.artifact_sha256 FROM builds b JOIN native_validation_failures v ON v.build=b.id AND v.owner=? WHERE b.id=? AND b.project=?',
            (owner, build, project),
        ).fetchone()
        if not rejected or rejected['state'] != 'failed':
            raise ValueError('Retrait réservé à un livrable invalidé par une recette indépendante.')
    c = sqlite3.connect(Path(data) / 'accounts.sqlite3', timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    removed = None
    try:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_file_deliveries'").fetchone():
            c.commit()
            return None
        row = c.execute(
            'SELECT d.*,f.owner file_owner FROM native_file_deliveries d JOIN files f ON f.id=d.file WHERE d.owner=? AND d.project=? AND d.build=? AND d.sha256=?',
            (owner, project, build, rejected['artifact_sha256']),
        ).fetchone()
        if not row:
            c.commit()
            return None
        if row['file_owner'] != owner or not re.fullmatch('[a-f0-9]{48}', row['file']):
            raise ValueError('Livraison privée incohérente.')
        removed = dict(row)
        for message in c.execute(
            'SELECT m.id,m.content,m.files FROM messages m JOIN sessions s ON s.id=m.session WHERE s.owner=? AND m.role=?',
            (owner, 'assistant'),
        ).fetchall():
            files = json.loads(message['files'])
            kept = [f for f in files if f.get('id') != row['file']]
            if len(kept) != len(files):
                text = (
                    '**Livrable retiré après un contrôle indépendant échoué ; le cycle de correction conserve ses limites.**\n\n'
                    + message['content']
                )
                c.execute(
                    'UPDATE messages SET content=?,files=? WHERE id=?',
                    (text, json.dumps(kept, ensure_ascii=False), message['id']),
                )
        c.execute('DELETE FROM native_file_deliveries WHERE build=? AND owner=?', (build, owner))
        c.execute('DELETE FROM library WHERE owner=? AND file=?', (owner, row['file']))
        c.execute('DELETE FROM files WHERE id=? AND owner=?', (row['file'], owner))
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()
    if removed:
        for suffix in ('', '.txt'):
            (Path(data) / 'files' / (removed['file'] + suffix)).unlink(missing_ok=True)
    return removed


def quota(connection, owner, size):
    import account_tools

    if account_tools.occupied(connection, owner) + size > account_tools.LIMIT:
        raise ValueError('La bibliothèque est pleine. Le ZIP reste disponible dans le projet natif.')


def publish(data, owner, project, build=None, *, notify=False, check_quota=quota):
    """Idempotent, owner-fenced copy; library deletion never deletes the build ZIP."""
    storage = Store(data)
    with storage.db() as c:
        p = storage.owned(c, owner, project)
        if build is None:
            row = c.execute('SELECT * FROM builds WHERE project=? ORDER BY created DESC LIMIT 1', (project,)).fetchone()
        else:
            row = c.execute('SELECT * FROM builds WHERE project=? AND id=?', (project, build)).fetchone()
        if not row or row['state'] != 'succeeded':
            raise LookupError('Aucun livrable validé pour ce build.')
        b = dict(row)
    source = storage.download(owner, project, b['id'])
    size = source.stat().st_size
    if size != b['artifact_size'] or not 0 < size <= MAX_ARTIFACT:
        raise ValueError('Taille du livrable invalide.')
    directory = Path(data) / 'files'
    directory.mkdir(exist_ok=True, mode=0o700)
    c = sqlite3.connect(Path(data) / 'accounts.sqlite3', timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    created = []
    try:
        c.execute('''CREATE TABLE IF NOT EXISTS native_file_deliveries(
            build TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            project TEXT NOT NULL, file TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
            node TEXT NOT NULL REFERENCES library(id) ON DELETE CASCADE,
            sha256 TEXT NOT NULL, created REAL NOT NULL)''')
        c.execute('BEGIN IMMEDIATE')
        # A verifier can reject a build while publication waits for this lock.
        with storage.db() as native:
            current = native.execute(
                'SELECT state,artifact_sha256 FROM builds WHERE id=? AND project=?', (b['id'], project)
            ).fetchone()
        if not current or current['state'] != 'succeeded' or current['artifact_sha256'] != b['artifact_sha256']:
            raise LookupError('Le livrable a été invalidé avant sa publication.')
        if (
            not c.execute('SELECT 1 FROM users WHERE id=?', (owner,)).fetchone()
            or c.execute('SELECT 1 FROM admin_deletions WHERE owner=?', (owner,)).fetchone()
            or c.execute('SELECT 1 FROM kchat_disabled_accounts WHERE owner=?', (owner,)).fetchone()
        ):
            raise LookupError('Compte indisponible.')
        existing = c.execute(
            '''SELECT f.id,f.name,f.mime,f.size,d.node FROM native_file_deliveries d
            JOIN files f ON f.id=d.file AND f.owner=d.owner
            JOIN library l ON l.id=d.node AND l.owner=d.owner AND l.file=d.file
            WHERE d.build=? AND d.owner=? AND d.project=? AND d.sha256=?''',
            (b['id'], owner, project, b['artifact_sha256']),
        ).fetchone()
        if existing and (directory / existing['id']).is_file():
            c.commit()
            return dict(existing)
        # A deleted library file may be re-delivered explicitly; stale metadata is harmless.
        c.execute('DELETE FROM native_file_deliveries WHERE build=? AND owner=?', (b['id'], owner))
        check_quota(c, owner, size)
        fid, nid = secrets.token_hex(24), secrets.token_hex(16)
        target = directory / fid
        created.append(target)
        digest = hashlib.sha256()
        copied = 0
        with source.open('rb') as src, target.open('xb') as dst:
            for block in iter(lambda: src.read(1024 * 1024), b''):
                copied += len(block)
                if copied > size:
                    raise ValueError('Livrable modifié pendant la copie.')
                digest.update(block)
                dst.write(block)
        target.chmod(0o600)
        if copied != size or digest.hexdigest() != b['artifact_sha256']:
            raise ValueError('Empreinte du livrable invalide.')
        safe_title = re.sub(r'[^\w .-]', '-', p['title'], flags=re.UNICODE).strip(' .-')[:95] or 'Application'
        requirement = storage.status(owner, project).get('requirements', {})
        name = (requirement.get('application_name') or safe_title) + '-Windows-x64-r' + str(b['revision']) + '.zip'
        executable = json.loads(b['report']).get('executable', 'app.exe')
        description = (
            'Application Windows native : '
            + p['title']
            + '\nRévision '
            + str(b['revision'])
            + '\nProjet '
            + project
            + '\nBuild '
            + b['id']
            + '\nSHA-256 '
            + b['artifact_sha256']
            + '\nExtraire tout le ZIP puis lancer app/'
            + executable
            + '. Les sources sont incluses.\n'
        )
        sidecar = directory / (fid + '.txt')
        created.append(sidecar)
        sidecar.write_text(description, encoding='utf-8')
        sidecar.chmod(0o600)
        folder = c.execute(
            "SELECT id FROM library WHERE owner=? AND parent IS NULL AND kind='folder' AND name='Applications Windows' LIMIT 1",
            (owner,),
        ).fetchone()
        parent = folder['id'] if folder else secrets.token_hex(16)
        now = time.time()
        if not folder:
            c.execute(
                'INSERT INTO library VALUES (?,?,?,?,?,?,?,?)',
                (parent, owner, None, 'folder', 'Applications Windows', None, 'ready', now),
            )
        c.execute('INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, owner, name, 'application/zip', size, now))
        c.execute(
            'INSERT INTO library VALUES (?,?,?,?,?,?,?,?)', (nid, owner, parent, 'file', name, fid, 'application', now)
        )
        c.execute(
            'INSERT INTO native_file_deliveries VALUES (?,?,?,?,?,?,?)',
            (b['id'], owner, project, fid, nid, b['artifact_sha256'], now),
        )
        attachment = {'id': fid, 'name': name, 'mime': 'application/zip', 'size': size}
        if c.execute('SELECT 1 FROM sessions WHERE id=? AND owner=?', (p['session'], owner)).fetchone():
            c.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)', (fid, owner, p['session'], now))
            if notify:
                content = (
                    'Ton application Windows est disponible dans **Bibliothèque → Applications Windows**.\n\n'
                    '[Télécharger ' + name + '](' + origin() + '/api/files/' + fid + ').\n\n'
                    'Extrais tout le ZIP puis lance **app/'
                    + executable
                    + '**. Conserve les DLL à côté. Les sources sont incluses.'
                )
                c.execute(
                    "INSERT INTO messages(session,role,content,files,created) VALUES (?,'assistant',?,?,?)",
                    (p['session'], content, json.dumps([attachment]), now),
                )
                c.execute('UPDATE sessions SET updated=? WHERE id=?', (now, p['session']))
        c.commit()
        return dict(attachment, node=nid)
    except BaseException:
        c.rollback()
        for path in created:
            path.unlink(missing_ok=True)
        raise
    finally:
        c.close()


def finished(data, build):
    """Delivery failure must never invalidate a successfully completed build."""
    try:
        with Store(data).db() as c:
            row = c.execute(
                "SELECT p.owner,p.id FROM builds b JOIN projects p ON p.id=b.project WHERE b.id=? AND b.state='succeeded'",
                (build,),
            ).fetchone()
        if row:
            return publish(data, row['owner'], row['id'], build, notify=True)
    except Exception:
        log.exception('Native build is ready; library delivery will retry on status')


def download_command(data, owner, session, text):
    value = ''.join(c for c in unicodedata.normalize('NFKD', text.lower()) if not unicodedata.combining(c))
    if not re.search(r'\b(?:telecharg\w*|download\w*)\b', value) or not re.search(
        r'\b(?:application|appli|app|lien|zip|build|client)\b', value
    ):
        return None
    if re.search(r'\b(?:cree\w*|compile\w*|modifie\w*|corrige\w*|email|whatsapp|envoie\w*)\b', value):
        return None
    projects = [p for p in Store(data).list(owner) if p['session'] == session]
    explicit = re.findall(r'\b[a-f0-9]{32}\b', value)
    candidates = [
        p
        for p in projects
        if (not explicit or p['id'] in explicit)
        and p['build']
        and p['build']['state'] == 'succeeded'
        and p['build']['revision'] == p['revision']
    ]
    if len(candidates) == 1:
        return {'action': 'status', 'project': candidates[0]['id']}
    return None


def chat_files(data, owner, session, turn, command=None):
    store = Store(data)
    if command and command['action'] not in ('files', 'cancel'):
        projects = store.list(owner)
        if command.get('project'):
            projects = [store.status(owner, command['project'])]
        elif command['action'] != 'list':
            projects = projects[:1]
    elif command:
        return []
    else:
        projects = [store.status(owner, r['project']) for r in store.turn_projects(owner, session, turn)]
    result = []
    for p in projects[:8]:
        b = p['build']
        if b and b['state'] == 'succeeded' and b['revision'] == p['revision']:
            try:
                item = publish(data, owner, p['id'], b['id'])
            except (ValueError, OSError):
                log.exception('Native archive remains available through its project download')
                continue
            result.append({k: item[k] for k in ('id', 'name', 'mime', 'size')})
    return result
