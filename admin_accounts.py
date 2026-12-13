"""Private bridge for the authenticated Hermes accounts dashboard."""

import asyncio
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import time
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
import image_references


class Confirmation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str


def native_family(a, seeds):
    """Compression rotates session IDs: collect ancestors and descendants, never other accounts."""
    path = a.HOME / 'state.db'
    if not path.exists():
        return set(seeds)
    with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as c:
        links = dict(c.execute('SELECT id,parent_session_id FROM sessions'))
    family = set(seeds)
    while True:
        expanded = (
            family | {p for n, p in links.items() if n in family and p} | {n for n, p in links.items() if p in family}
        )
        if expanded == family:
            break
        family = expanded
    with a.db() as c:
        others = {r[0] for r in c.execute('SELECT native FROM sessions UNION SELECT native FROM agent_runs')} - set(
            seeds
        )
    if family & others:
        raise HTTPException(409, 'Une conversation est liée à un autre compte : suppression suspendue.')
    return family


def remove_references(natives):
    if not image_references.REFERENCE_DB.exists():
        return
    with sqlite3.connect(image_references.REFERENCE_DB, timeout=30) as c:
        # This store also contains references from other interfaces. Remove only owned keys.
        for native in natives:
            c.execute('DELETE FROM images WHERE session=?', (native,))
            target = image_references.REFERENCE_DIR / (hashlib.sha256(native.encode()).hexdigest() + '.img')
            target.unlink(missing_ok=True)


def remove_native_artifacts(a, natives, run_ids):
    """Erase owned durable worker statuses and native transcript/dump files."""
    journals = {a.HOME / 'runs_idempotency.db'}
    if a.HOME.parent.name == 'profiles':
        journals.add(a.HOME.parent.parent / 'runs_idempotency.db')
    for path in journals:
        if not path.exists():
            continue
        with sqlite3.connect(path, timeout=30) as c:
            for rid in run_ids:
                if rid:
                    c.execute('DELETE FROM run_idempotency WHERE run_id=?', (rid,))
    root = (a.HOME / 'sessions').resolve()
    for native in natives:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,200}', native):
            raise HTTPException(409, 'Identifiant de conversation natif invalide.')
        paths = [root / (native + suffix) for suffix in ('.json', '.jsonl')]
        paths.extend(root.glob('request_dump_' + native + '_*.json'))
        for path in paths:
            if path.is_symlink() or path.resolve().parent != root:
                raise HTTPException(409, 'Chemin de conversation invalide.')
            path.unlink(missing_ok=True)


def register(a):
    active = Counter()
    operations = set()
    with a.db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS admin_deletions(owner TEXT PRIMARY KEY, native_ids TEXT NOT NULL)')

    @a.app.middleware('http')
    async def track_requests(request, call_next):
        owner = None
        cookie = request.cookies.get(a.COOKIE)
        if cookie:
            with a.db() as c:
                row = c.execute(
                    'SELECT owner FROM logins WHERE token=? AND expires>?', (a.digest(cookie), time.time())
                ).fetchone()
                owner = row[0] if row else None
                blocked = owner and c.execute('SELECT 1 FROM admin_deletions WHERE owner=?', (owner,)).fetchone()
            if blocked:
                return JSONResponse({'detail': 'Ce compte est en cours de suppression.'}, 403)
        if owner:
            active[owner] += 1
        try:
            return await call_next(request)
        finally:
            if owner:
                active[owner] -= 1
                if not active[owner]:
                    del active[owner]

    def authorize(request):
        keypath = a.DATA / 'admin-bridge.key'
        expected = keypath.read_text().strip() if keypath.exists() else ''
        if (
            not expected
            or not request.client
            or request.client.host not in ('127.0.0.1', '::1')
            or not secrets.compare_digest(request.headers.get('x-kchat-admin-key', ''), expected)
        ):
            raise HTTPException(403, 'Accès administrateur requis.')

    def get_account(owner, email):
        with a.db() as c:
            row = c.execute('SELECT * FROM users WHERE id=?', (owner,)).fetchone()
        if not row:
            raise HTTPException(404, 'Compte introuvable.')
        if email != row['email']:
            raise HTTPException(422, 'Recopie exactement l’adresse email du compte.')
        return dict(row)

    @a.app.get('/internal/kchat-admin/accounts')
    def listing(request: Request):
        authorize(request)
        with a.db() as c:
            rows = [
                dict(r)
                for r in c.execute('''SELECT u.id,u.first,u.last,u.email,u.phone,u.whatsapp,u.created,
                (SELECT count(*) FROM sessions s WHERE s.owner=u.id) AS conversations,
                (SELECT coalesce(sum(size),0) FROM files f WHERE f.owner=u.id)+
                (SELECT coalesce(sum(size),0) FROM site_files f WHERE f.owner=u.id) AS bytes,
                EXISTS(SELECT 1 FROM admin_deletions d WHERE d.owner=u.id) AS deleting
                FROM users u ORDER BY u.created DESC''')
            ]
            for row in rows:
                row['status'] = 'deleting' if row.pop('deleting') else 'active'
            for p in c.execute('SELECT email,first,last,phone,whatsapp,expires FROM pending'):
                rows.append(
                    {
                        **dict(p),
                        'id': 'pending-' + a.digest(p['email']),
                        'created': None,
                        'conversations': 0,
                        'bytes': 0,
                        'status': 'pending' if p['expires'] > time.time() else 'expired',
                    }
                )
        return {'accounts': rows}

    @a.app.post('/internal/kchat-admin/accounts/{owner}/reset')
    async def reset(owner: str, payload: Confirmation, request: Request):
        authorize(request)
        u = get_account(owner, payload.email)
        if owner in operations:
            raise HTTPException(409, 'Une opération est déjà en cours.')
        with a.db() as c:
            if c.execute('SELECT 1 FROM admin_deletions WHERE owner=?', (owner,)).fetchone():
                raise HTTPException(409, 'Ce compte est en cours de suppression.')
        a.rate('admin-reset:' + owner, 3, 600)
        operations.add(owner)
        token = secrets.token_urlsafe(32)
        try:
            with a.db() as c:
                c.execute('DELETE FROM resets WHERE owner=?', (owner,))
                c.execute('INSERT INTO resets VALUES (?,?,?)', (a.digest(token), owner, time.time() + 600))
            try:
                await asyncio.to_thread(a.deliver, u['email'], token, 'reset')
            except Exception:
                with a.db() as c:
                    c.execute('DELETE FROM resets WHERE token=?', (a.digest(token),))
                raise HTTPException(503, 'L’email n’a pas pu être envoyé. Réessaie plus tard.')
            return {'message': 'Lien de réinitialisation envoyé par email, valable 10 minutes.'}
        finally:
            operations.discard(owner)

    @a.app.post('/internal/kchat-admin/accounts/{owner}/delete')
    async def delete(owner: str, payload: Confirmation, request: Request):
        authorize(request)
        if owner.startswith('pending-'):
            if owner != 'pending-' + a.digest(payload.email):
                raise HTTPException(422, 'Adresse incorrecte.')
            with a.db() as c:
                c.execute('DELETE FROM pending WHERE email=?', (payload.email,))
            return {'message': 'Inscription en attente supprimée.'}
        u = get_account(owner, payload.email)
        if owner in operations or active[owner] or any(v['owner'] == owner for v in a.running.values()):
            raise HTTPException(409, 'Ce compte est occupé. Attends la fin du chat ou de l’import puis réessaie.')
        operations.add(owner)
        try:
            # Block new admissions before stopping workers and collecting their files.
            with a.db() as c:
                c.execute('INSERT OR IGNORE INTO admin_deletions VALUES (?,?)', (owner, '[]'))
                for table in ('logins', 'resets', 'phone_codes'):
                    c.execute('DELETE FROM ' + table + ' WHERE owner=?', (owner,))
            import sandbox_tools

            try:
                await asyncio.to_thread(sandbox_tools.cleanup, owner)
            except Exception:
                raise HTTPException(
                    503,
                    'Une tâche termine son arrêt. Le compte est bloqué ; réessaie la suppression dans quelques instants.',
                )
            with a.db() as c:
                sessions = [dict(r) for r in c.execute('SELECT id,native FROM sessions WHERE owner=?', (owner,))]
                workers = [r[0] for r in c.execute('SELECT native FROM agent_runs WHERE owner=?', (owner,))]
                run_ids = [r[0] for r in c.execute('SELECT upstream_run FROM agent_runs WHERE owner=?', (owner,))]
                previous = c.execute('SELECT native_ids FROM admin_deletions WHERE owner=?', (owner,)).fetchone()
                files = [r[0] for r in c.execute('SELECT id FROM files WHERE owner=?', (owner,))]
                originals = [
                    r[0]
                    for r in c.execute(
                        'SELECT DISTINCT path FROM account_artifact_origins o WHERE owner=? AND NOT EXISTS (SELECT 1 FROM account_artifact_origins x WHERE x.path=o.path AND x.owner!=?)',
                        (owner, owner),
                    )
                ]
                site = c.execute('SELECT slug FROM account_sites WHERE owner=?', (owner,)).fetchone()
            natives = set(json.loads(previous[0])) | native_family(a, [s['native'] for s in sessions] + workers)
            # Validate every path before touching disk, including roots and symlinks.
            paths = []
            file_root = (a.DATA / 'files').resolve()
            site_path = None
            for fid in files:
                if not re.fullmatch('[a-f0-9]{48}', fid):
                    raise HTTPException(409, 'Identifiant de fichier invalide.')
                for suffix in ('', '.txt'):
                    path = file_root / (fid + suffix)
                    if path.is_symlink() or path.resolve().parent != file_root:
                        raise HTTPException(409, 'Chemin de fichier invalide.')
                    paths.append(path)
            if site:
                root = a.account_tools.SITES.resolve()
                site_path = root / site[0]
                if (
                    not re.fullmatch('[a-z0-9_]+', site[0])
                    or site_path.is_symlink()
                    or site_path.resolve().parent != root
                ):
                    raise HTTPException(409, 'Chemin de site invalide.')
            for original in originals:
                path = Path(original)
                if path.is_symlink() or not any(
                    path.resolve().is_relative_to(root.resolve()) for root in a.account_tools.MEDIA_ROOTS
                ):
                    raise HTTPException(409, 'Chemin de média invalide.')
                paths.append(path)
            with a.db() as c:
                c.execute('INSERT OR REPLACE INTO admin_deletions VALUES (?,?)', (owner, json.dumps(sorted(natives))))
                c.execute('DELETE FROM logins WHERE owner=?', (owner,))
                c.execute('DELETE FROM resets WHERE owner=?', (owner,))
                c.execute('DELETE FROM phone_codes WHERE owner=?', (owner,))
            # Journal keeps the identifiers on failure; retries finish the same deletion.
            async with httpx.AsyncClient(timeout=30) as client:
                for native in natives:
                    r = await client.delete(a.UPSTREAM + '/api/sessions/' + quote(native, safe=''), headers=a.headers())
                    if r.status_code not in (200, 204, 404):
                        raise HTTPException(
                            503, 'Suppression des conversations indisponible. Le compte est bloqué ; réessaie.'
                        )
            remove_references(natives)
            remove_native_artifacts(a, natives, run_ids)
            for path in paths:
                path.unlink(missing_ok=True)
            if site_path and site_path.exists():
                shutil.rmtree(site_path)
            with a.db() as c:
                c.execute('BEGIN IMMEDIATE')
                for s in sessions:
                    c.execute(
                        'DELETE FROM message_sources WHERE message IN (SELECT id FROM messages WHERE session=?)',
                        (s['id'],),
                    )
                    c.execute('DELETE FROM session_documents WHERE session=?', (s['id'],))
                    c.execute('DELETE FROM messages WHERE session=?', (s['id'],))
                c.execute(
                    'DELETE FROM library_extraction WHERE document IN (SELECT id FROM library WHERE owner=?)', (owner,)
                )
                c.execute(
                    'DELETE FROM library_fts WHERE rowid IN (SELECT ch.id FROM chunks ch JOIN library l ON l.id=ch.document WHERE l.owner=?)',
                    (owner,),
                )
                c.execute('DELETE FROM chunks WHERE document IN (SELECT id FROM library WHERE owner=?)', (owner,))
                c.execute('UPDATE library SET parent=NULL WHERE owner=?', (owner,))
                for table in (
                    'account_native_cron',
                    'account_runtime_states',
                    'document_jobs',
                    'agent_runs',
                    'agent_jobs',
                    'personal_notes',
                    'personal_reminders',
                    'personal_browser',
                    'personal_todos',
                    'account_artifacts',
                    'account_artifact_origins',
                    'account_deliveries',
                    'site_files',
                    'account_sites',
                    'library',
                    'sessions',
                    'files',
                    'logins',
                    'resets',
                    'preferences',
                    'phone_bindings',
                    'phone_codes',
                ):
                    c.execute('DELETE FROM ' + table + ' WHERE owner=?', (owner,))
                c.execute('DELETE FROM pending WHERE email=?', (u['email'],))
                # Rate-limit keys may contain the account ID or hashed email.
                c.execute(
                    'DELETE FROM limits WHERE instr(bucket,?)>0 OR instr(bucket,?)>0', (owner, a.digest(u['email']))
                )
                c.execute('DELETE FROM users WHERE id=?', (owner,))
                c.execute('DELETE FROM admin_deletions WHERE owner=?', (owner,))
            return {'message': 'Compte et données actives supprimés.'}
        finally:
            operations.discard(owner)
