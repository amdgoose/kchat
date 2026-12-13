"""Owner-scoped projects, feedback, personal controls and revocable result links."""

from datetime import datetime, timezone
import html
import json
import logging
import secrets
import time

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, ConfigDict, Field

import agent_jobs
import personal_tools


class ShareAccessFilter(logging.Filter):
    def filter(self, record):
        arguments = record.args
        return not (
            isinstance(arguments, tuple)
            and len(arguments) > 2
            and isinstance(arguments[2], str)
            and arguments[2].startswith('/s/')
        )


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Project(Strict):
    name: str = Field(min_length=1, max_length=100)
    instructions: str = Field(default='', max_length=6000)
    documents: list[str] = Field(default_factory=list, max_length=100)


class Assignment(Strict):
    project: str | None = None


class Feedback(Strict):
    vote: int = Field(ge=-1, le=1)
    reason: str = Field(default='', max_length=50)
    comment: str = Field(default='', max_length=1000)


class Memory(Strict):
    name: str = Field(min_length=1, max_length=100)
    text: str = Field(default='', max_length=1600)
    action: str


class TaskAction(Strict):
    action: str


class Share(Strict):
    days: int = Field(default=7, ge=1, le=30)
    files: list[str] = Field(default_factory=list, max_length=30)


def owned_project(connection, pid, owner):
    row = connection.execute('SELECT * FROM projects WHERE id=? AND owner=?', (pid, owner)).fetchone()
    if not row:
        raise HTTPException(404, 'Projet introuvable.')
    return dict(row)


def message_for_owner(app, mid, owner):
    with app.db() as connection:
        row = connection.execute(
            "SELECT m.* FROM messages m JOIN sessions s ON s.id=m.session WHERE m.id=? AND s.owner=? AND m.role='assistant'",
            (mid, owner),
        ).fetchone()
    if not row:
        raise HTTPException(404, 'Réponse introuvable.')
    return dict(row)


def project_context(app, sid, owner, documents):
    with app.db() as connection:
        row = connection.execute(
            'SELECT p.* FROM projects p JOIN project_sessions ps ON ps.project=p.id WHERE ps.session=? AND p.owner=?',
            (sid, owner),
        ).fetchone()
    if not row:
        return '', documents
    project = dict(row)
    selected = list(dict.fromkeys([*documents, *json.loads(project['documents'])]))
    # Deleted documents can no longer supply context. Explicit selections still
    # go through the existing ownership validation and must fail if invalid.
    with app.db() as connection:
        available = {r[0] for r in connection.execute('SELECT id FROM library WHERE owner=?', (owner,))}
    selected = [key for key in selected if key in documents or key in available]
    text = '\n\nPROJET CHOISI PAR L’UTILISATEUR\n' + project['name']
    text += (
        '\nConsignes du projet, subordonnées à la demande présente et aux règles du service\n' + project['instructions']
    )
    return text, selected


def enrich_messages(app, rows):
    result = []
    with app.db() as connection:
        for row in rows:
            value = dict(row)
            feedback = connection.execute(
                'SELECT vote,reason,comment FROM answer_feedback WHERE message=?', (value['id'],)
            ).fetchone()
            metrics = connection.execute('SELECT data FROM answer_metrics WHERE message=?', (value['id'],)).fetchone()
            value['feedback'] = dict(feedback) if feedback else None
            value['metrics'] = json.loads(metrics[0]) if metrics else {}
            result.append(value)
    return result


def register(app):
    logging.getLogger('uvicorn.access').addFilter(ShareAccessFilter())
    with app.db() as connection:
        connection.executescript('''
        CREATE TABLE IF NOT EXISTS answer_metrics(message INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS answer_feedback(message INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
            vote INTEGER NOT NULL,reason TEXT NOT NULL,comment TEXT NOT NULL,updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,instructions TEXT NOT NULL,documents TEXT NOT NULL,created REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS projects_owner ON projects(owner);
        CREATE TABLE IF NOT EXISTS project_sessions(session TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
            project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS result_shares(id TEXT PRIMARY KEY,token_hash TEXT UNIQUE NOT NULL,
            owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,message INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            content TEXT NOT NULL,files TEXT NOT NULL,created REAL NOT NULL,expires REAL NOT NULL,revoked INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS result_shares_owner ON result_shares(owner);
        ''')

    @app.app.get('/api/projects')
    def projects(request: Request):
        owner = app.user(request)['id']
        with app.db() as connection:
            rows = connection.execute(
                'SELECT p.*,count(ps.session) AS conversations FROM projects p LEFT JOIN project_sessions ps ON ps.project=p.id WHERE p.owner=? GROUP BY p.id ORDER BY p.created DESC',
                (owner,),
            ).fetchall()
        return [{**dict(row), 'documents': json.loads(row['documents'])} for row in rows]

    def save_project(payload, owner, pid=None):
        name = payload.name.strip()
        if not name:
            raise HTTPException(422, 'Donne un nom au projet.')
        with app.db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            app.features.descendants(connection, payload.documents, owner)
            if pid:
                owned_project(connection, pid, owner)
                connection.execute(
                    'UPDATE projects SET name=?,instructions=?,documents=? WHERE id=?',
                    (name, payload.instructions, json.dumps(payload.documents), pid),
                )
            else:
                if connection.execute('SELECT count(*) FROM projects WHERE owner=?', (owner,)).fetchone()[0] >= 100:
                    raise HTTPException(422, 'Maximum 100 projets par compte.')
                pid = secrets.token_hex(16)
                connection.execute(
                    'INSERT INTO projects VALUES (?,?,?,?,?,?)',
                    (pid, owner, name, payload.instructions, json.dumps(payload.documents), time.time()),
                )
        return {'id': pid}

    @app.app.post('/api/projects')
    def create_project(payload: Project, request: Request):
        return save_project(payload, app.user(request)['id'])

    @app.app.post('/api/projects/{pid}')
    def update_project(pid: str, payload: Project, request: Request):
        return save_project(payload, app.user(request)['id'], pid)

    @app.app.post('/api/projects/{pid}/delete')
    def delete_project(pid: str, request: Request):
        owner = app.user(request)['id']
        with app.db() as connection:
            owned_project(connection, pid, owner)
            connection.execute('DELETE FROM projects WHERE id=?', (pid,))
        return {'ok': True}

    @app.app.get('/api/projects/{pid}')
    def read_project(pid: str, request: Request):
        owner = app.user(request)['id']
        with app.db() as connection:
            project = owned_project(connection, pid, owner)
            sessions = [
                dict(row)
                for row in connection.execute(
                    'SELECT s.id,s.title,s.updated FROM sessions s JOIN project_sessions ps ON ps.session=s.id WHERE ps.project=? AND s.owner=? ORDER BY s.updated DESC',
                    (pid, owner),
                )
            ]
            outputs = connection.execute(
                "SELECT m.files FROM messages m JOIN sessions s ON s.id=m.session JOIN project_sessions ps ON ps.session=s.id WHERE ps.project=? AND s.owner=? AND m.role='assistant' ORDER BY m.id DESC",
                (pid, owner),
            ).fetchall()
            available = {row[0] for row in connection.execute('SELECT id FROM files WHERE owner=?', (owner,))}
        artifacts = {}
        for row in outputs:
            for file in json.loads(row['files'] or '[]'):
                if file['id'] in available:
                    artifacts.setdefault(file['id'], file)
        return {
            **project,
            'documents': json.loads(project['documents']),
            'sessions': sessions,
            'files': list(artifacts.values()),
        }

    @app.app.get('/api/sessions/{sid}/project')
    def session_project(sid: str, request: Request):
        owner = app.user(request)['id']
        app.owned_session(sid, owner)
        with app.db() as connection:
            row = connection.execute('SELECT project FROM project_sessions WHERE session=?', (sid,)).fetchone()
        return {'project': row[0] if row else None}

    @app.app.post('/api/sessions/{sid}/project')
    def assign_project(sid: str, payload: Assignment, request: Request):
        owner = app.user(request)['id']
        app.owned_session(sid, owner)
        if sid in app.running:
            raise HTTPException(409, 'Attends la fin de la réponse pour changer de projet.')
        with app.db() as connection:
            if payload.project:
                owned_project(connection, payload.project, owner)
                connection.execute('INSERT OR REPLACE INTO project_sessions VALUES (?,?)', (sid, payload.project))
            else:
                connection.execute('DELETE FROM project_sessions WHERE session=?', (sid,))
        return {'project': payload.project}

    @app.app.post('/api/messages/{mid}/feedback')
    def feedback(mid: int, payload: Feedback, request: Request):
        owner = app.user(request)['id']
        message_for_owner(app, mid, owner)
        if payload.reason not in ('', 'incorrect', 'slow', 'misunderstood', 'file', 'other'):
            raise HTTPException(422, 'Motif inconnu.')
        with app.db() as connection:
            if payload.vote == 0:
                connection.execute('DELETE FROM answer_feedback WHERE message=?', (mid,))
            else:
                connection.execute(
                    'INSERT OR REPLACE INTO answer_feedback VALUES (?,?,?,?,?)',
                    (mid, payload.vote, payload.reason, payload.comment, time.time()),
                )
        return payload.model_dump()

    @app.app.get('/api/personal')
    def personal(request: Request):
        u = app.user(request)
        with app.db() as connection:
            notes = [
                dict(row)
                for row in connection.execute(
                    'SELECT name,text FROM personal_notes WHERE owner=? ORDER BY updated DESC', (u['id'],)
                )
            ]
            reminders = [
                personal_tools.present(row)
                for row in connection.execute(
                    'SELECT * FROM personal_reminders WHERE owner=? ORDER BY created DESC LIMIT 100', (u['id'],)
                )
            ]
            jobs = [
                agent_jobs.show_job(row)
                for row in connection.execute(
                    'SELECT * FROM agent_jobs WHERE owner=? ORDER BY created DESC LIMIT 100', (u['id'],)
                )
            ]
        return {'notes': notes, 'reminders': reminders, 'tasks': jobs}

    @app.app.get('/api/library/{nid}/reading')
    def read_extracted_document(nid: str, request: Request, offset: int = 0):
        owner = app.user(request)['id']
        if not 0 <= offset <= 10000:
            raise HTTPException(422, 'Position de lecture invalide.')
        with app.db() as connection:
            node = app.features.node(connection, nid, owner)
            rows = connection.execute(
                'SELECT ordinal,text FROM chunks WHERE document=? ORDER BY ordinal LIMIT 5 OFFSET ?', (nid, offset)
            ).fetchall()
            total = connection.execute('SELECT count(*) FROM chunks WHERE document=?', (nid,)).fetchone()[0]
            extraction = connection.execute(
                'SELECT details FROM library_extraction WHERE document=?', (nid,)
            ).fetchone()
        return {
            'name': node['name'],
            'chunks': [dict(row) for row in rows],
            'offset': offset,
            'total': total,
            'extraction': json.loads(extraction[0]) if extraction else {},
        }

    @app.app.post('/api/personal/memory')
    def memory(payload: Memory, request: Request):
        if payload.action not in ('save', 'forget'):
            raise HTTPException(422, 'Action inconnue.')
        try:
            return personal_tools.memory_for_owner(app.user(request)['id'], payload.model_dump())
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.app.post('/api/personal/{kind}/{tid}')
    def task_action(kind: str, tid: str, payload: TaskAction, request: Request):
        u = app.user(request)
        if payload.action not in ('pause', 'resume', 'cancel'):
            raise HTTPException(422, 'Action inconnue.')
        args = {'id': tid, 'action': payload.action}
        try:
            if kind == 'reminders':
                return personal_tools.reminders_for_owner(u, args)
            if kind == 'tasks':
                return agent_jobs.schedule_for_owner(u, args)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        raise HTTPException(404, 'Type de tâche inconnu.')

    @app.app.get('/api/personal/tasks/{tid}/runs')
    def task_runs(tid: str, request: Request):
        try:
            return agent_jobs.schedule_for_owner(app.user(request), {'id': tid, 'action': 'runs'})
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.app.post('/api/messages/{mid}/share')
    def create_share(mid: int, payload: Share, request: Request):
        owner = app.user(request)['id']
        message = message_for_owner(app, mid, owner)
        allowed = {file['id'] for file in json.loads(message['files'] or '[]')}
        if not set(payload.files).issubset(allowed):
            raise HTTPException(422, 'Choisis seulement les pièces jointes de cette réponse.')
        for fid in payload.files:
            app.owned_file(fid, owner)
        app.rate('share:' + owner, 100, 3600)
        token = secrets.token_urlsafe(32)
        sid = secrets.token_hex(16)
        with app.db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            count = connection.execute(
                'SELECT count(*) FROM result_shares WHERE owner=? AND revoked=0 AND expires>?', (owner, time.time())
            ).fetchone()[0]
            if count >= 100:
                raise HTTPException(422, 'Maximum 100 liens actifs. Révoque un ancien lien pour en créer un nouveau.')
            connection.execute(
                'INSERT INTO result_shares VALUES (?,?,?,?,?,?,?,?,0)',
                (
                    sid,
                    app.digest(token),
                    owner,
                    mid,
                    message['content'],
                    json.dumps(list(dict.fromkeys(payload.files))),
                    time.time(),
                    time.time() + payload.days * 86400,
                ),
            )
        return {'id': sid, 'url': app.ORIGIN + '/s/' + token}

    @app.app.get('/api/shares')
    def shares(request: Request):
        owner = app.user(request)['id']
        with app.db() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    'SELECT id,message,created,expires,revoked,substr(content,1,100) AS preview FROM result_shares WHERE owner=? ORDER BY (revoked=0 AND expires>?) DESC,created DESC LIMIT 200',
                    (owner, time.time()),
                )
            ]

    @app.app.post('/api/shares/{sid}/revoke')
    def revoke(sid: str, request: Request):
        owner = app.user(request)['id']
        with app.db() as connection:
            if not connection.execute('SELECT 1 FROM result_shares WHERE id=? AND owner=?', (sid, owner)).fetchone():
                raise HTTPException(404, 'Partage introuvable.')
            connection.execute('UPDATE result_shares SET revoked=1 WHERE id=?', (sid,))
        return {'ok': True}

    def public_share(token):
        if len(token) != 43:
            raise HTTPException(404, 'Lien indisponible.')
        with app.db() as connection:
            row = connection.execute(
                'SELECT * FROM result_shares WHERE token_hash=? AND revoked=0 AND expires>?',
                (app.digest(token), time.time()),
            ).fetchone()
        if not row:
            raise HTTPException(404, 'Ce lien est expiré ou a été révoqué.')
        return dict(row)

    public_headers = {
        'Cache-Control': 'no-store',
        'Referrer-Policy': 'no-referrer',
        'X-Robots-Tag': 'noindex, nofollow, noarchive',
        'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; base-uri 'none'; frame-ancestors 'none'",
    }

    @app.app.get('/s/{token}')
    def read_share(token: str):
        share = public_share(token)
        links = []
        for fid in json.loads(share['files']):
            try:
                file = app.owned_file(fid, share['owner'])
            except HTTPException:
                continue
            links.append('<li><a href="/s/' + token + '/files/' + fid + '">' + html.escape(file['name']) + '</a></li>')
        expiry = datetime.fromtimestamp(share['expires'], timezone.utc).strftime('%d/%m/%Y %H:%M UTC')
        document = (
            '<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Résultat partagé · KChat</title><link rel="stylesheet" href="/static/product.css"><link rel="stylesheet" href="/static/markdown.css"><script defer src="/static/vendor/markdown-it.min.js"></script><script defer src="/static/shared-result.js"></script><main class="shared-result"><a href="/">KCHAT</a><h1>Résultat partagé</h1><p>Disponible jusqu’au '
            + expiry
            + '</p><article id="shared-content"><pre>'
            + html.escape(share['content'])
            + '</pre></article><button id="share-copy" type="button">Copier la réponse</button><ul>'
            + ''.join(links)
            + '</ul></main></html>'
        )
        return HTMLResponse(document, headers=public_headers)

    @app.app.get('/s/{token}/files/{fid}')
    def shared_file(token: str, fid: str):
        share = public_share(token)
        if fid not in json.loads(share['files']):
            raise HTTPException(404, 'Fichier indisponible.')
        file = app.owned_file(fid, share['owner'])
        return FileResponse(
            app.DATA / 'files' / fid,
            filename=file['name'],
            media_type='application/octet-stream',
            content_disposition_type='attachment',
            headers=public_headers,
        )
