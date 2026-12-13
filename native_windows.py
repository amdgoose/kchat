"""Durable native projects and a leased Windows build queue (stdlib only).

The Windows worker receives a fixed recipe, never a shell command from a model.
Projects and immutable revisions live outside the disposable Linux workspace.
"""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import sqlite3
import struct
import time
import zipfile
from native_recipes import GENERIC, PROFILES, CONTRACTS, validate_sources, requested_name, executable_name
from native_recipes import acceptance_profile, acceptance_contract

PROFILE = 'wezterm-ssh'
UPSTREAM = {
    'repository': 'https://github.com/wezterm/wezterm.git',
    'tag': '20240203-110809-5046fc22',
    'commit': '5046fc225992db6ba2ef8812743fadfdfe4b184a',
}
ID = re.compile(r'^[a-f0-9]{32}$')
ALLOWED_FILES = {'kchat.lua', 'sessions.json', 'README-client.md'}
LEASE_SECONDS = 120
MAX_ARTIFACT = 250 * 1024 * 1024
# Immutable build history is separate from the 500 MB personal delivery space.
# A self-contained .NET application is about 65 MB per successful revision.
OWNER_ARTIFACT_QUOTA = 1024 * 1024 * 1024
OWNER_SOURCE_QUOTA = 50 * 1024 * 1024


def source_failure(build):
    """Compiler diagnostics require a source change, unlike transport failures."""
    return bool(
        build
        and build['state'] == 'failed'
        and re.search(
            r'(?im)\berror\s*(?:\[E\d+\]|(?:CS|MC|MSB|C|LNK|NETSDK)\d+\b|NU1201\b|:)|\bNATIVE_(?:STARTUP|FUNCTIONAL)_ERROR\b',
            build.get('diagnostic', ''),
        )
    )


def fingerprint(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_files(files):
    if not isinstance(files, dict) or set(files) != ALLOWED_FILES:
        raise ValueError('Le profil SSH attend kchat.lua, sessions.json et README-client.md.')
    if any(not isinstance(v, str) for v in files.values()):
        raise ValueError('Les fichiers doivent contenir du texte UTF-8.')
    if sum(len(v.encode()) for v in files.values()) > 256 * 1024:
        raise ValueError('Révision limitée à 256 Ko.')
    sessions = json.loads(files['sessions.json'])
    if not isinstance(sessions, list) or len(sessions) > 200:
        raise ValueError('sessions.json doit être une liste de 200 sessions maximum.')
    names = set()
    for entry in sessions:
        if not isinstance(entry, dict) or set(entry) - {'name', 'host', 'port', 'username'}:
            raise ValueError('Une session contient seulement name, host, port et username, sans secret.')
        for key in ('name', 'host', 'username'):
            value = entry.get(key, '')
            if not isinstance(value, str) or len(value) > 253 or any(ord(c) < 32 for c in value):
                raise ValueError('Champ de session invalide.')
        if not entry.get('name') or not entry.get('host') or entry['name'] in names:
            raise ValueError('Nom et hôte requis ; noms uniques.')
        if not re.fullmatch(r'[A-Za-z0-9_.:-]+', entry['host']):
            raise ValueError('Hôte DNS ou adresse IP requis, sans commande ni option.')
        if type(entry.get('port', 22)) is not int or not 1 <= entry.get('port', 22) <= 65535:
            raise ValueError('Port SSH invalide.')
        names.add(entry['name'])
    return files


def initial_files():
    directory = Path(__file__).with_name('native_profiles') / PROFILE
    return validate_files({name: (directory / name).read_text(encoding='utf-8') for name in ALLOWED_FILES})


class Store:
    def __init__(self, data):
        self.root = Path(data) / 'native-windows'
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.root / 'artifacts').mkdir(exist_ok=True, mode=0o700)
        with self.db() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS projects(
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, session TEXT NOT NULL,
                    title TEXT NOT NULL, request TEXT NOT NULL, profile TEXT NOT NULL,
                    revision INTEGER NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    request_key TEXT NOT NULL, UNIQUE(owner,session,request_key));
                CREATE TABLE IF NOT EXISTS revisions(
                    project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    number INTEGER NOT NULL, files TEXT NOT NULL, sha256 TEXT NOT NULL,
                    created REAL NOT NULL, PRIMARY KEY(project,number));
                CREATE TABLE IF NOT EXISTS builds(
                    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL, state TEXT NOT NULL, phase TEXT NOT NULL,
                    created REAL NOT NULL, updated REAL NOT NULL, worker TEXT, lease TEXT,
                    expires REAL, attempts INTEGER NOT NULL DEFAULT 0, diagnostic TEXT NOT NULL DEFAULT '',
                    report TEXT NOT NULL DEFAULT '{}', artifact_sha256 TEXT, artifact_size INTEGER);
                CREATE INDEX IF NOT EXISTS builds_queue ON builds(state,created);
                CREATE TABLE IF NOT EXISTS workers(
                    id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, owners TEXT NOT NULL,
                    seen REAL NOT NULL DEFAULT 0, capabilities TEXT NOT NULL DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS native_turns(
                    owner TEXT NOT NULL, session TEXT NOT NULL, turn TEXT NOT NULL,
                    project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL, changed INTEGER NOT NULL, cancelled INTEGER NOT NULL,
                    updated REAL NOT NULL, PRIMARY KEY(owner,session,turn,project));
                CREATE TABLE IF NOT EXISTS native_requirements(
                    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    human_request TEXT NOT NULL, application_name TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS native_project_seeds(
                    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    metadata TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS native_project_archives(
                    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    archived REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS native_build_contracts(
                    build TEXT PRIMARY KEY REFERENCES builds(id) ON DELETE CASCADE,
                    executable TEXT NOT NULL, runtime_required INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS native_build_acceptance(
                    build TEXT PRIMARY KEY REFERENCES builds(id) ON DELETE CASCADE,
                    profile TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS native_validation_failures(
                    build TEXT PRIMARY KEY REFERENCES builds(id) ON DELETE CASCADE,
                    owner TEXT NOT NULL, artifact_sha256 TEXT NOT NULL,
                    report TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS native_flows(
                    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    generation TEXT NOT NULL, state TEXT NOT NULL, rounds INTEGER NOT NULL,
                    max_rounds INTEGER NOT NULL, deadline REAL NOT NULL, last_build TEXT NOT NULL,
                    run TEXT, baseline_sha TEXT, expected_revision INTEGER, reason TEXT NOT NULL DEFAULT '',
                    updated REAL NOT NULL);
            ''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.root / 'state.sqlite3', timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def provision(self, worker, owners, token):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', worker) or not owners or len(token) < 40:
            raise ValueError('Worker, compte(s) autorisé(s) et jeton fort requis.')
        with self.db() as db:
            db.execute(
                'INSERT INTO workers(id,token_hash,owners) VALUES (?,?,?) '
                'ON CONFLICT(id) DO UPDATE SET token_hash=excluded.token_hash,owners=excluded.owners',
                (worker, hashlib.sha256(token.encode()).hexdigest(), json.dumps(owners)),
            )

    def authenticate(self, token):
        if not isinstance(token, str) or len(token) < 40:
            raise PermissionError('Jeton worker invalide.')
        with self.db() as db:
            worker = db.execute(
                'SELECT * FROM workers WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),)
            ).fetchone()
        if not worker:
            raise PermissionError('Worker non autorisé.')
        return dict(worker)

    def owned(self, db, owner, project):
        row = db.execute('SELECT * FROM projects WHERE id=? AND owner=?', (project, owner)).fetchone()
        if not row:
            raise LookupError('Projet introuvable dans ce compte.')
        return dict(row)

    def create(
        self,
        owner,
        session,
        request,
        request_key,
        title='KChat SSH',
        profile=PROFILE,
        files=None,
        human_request=None,
        *,
        enqueue=True,
        source_seed=None,
    ):
        if (
            not isinstance(request_key, str)
            or not request_key
            or len(request_key) > 128
            or not isinstance(request, str)
            or len(request) > 16000
            or not isinstance(title, str)
        ):
            raise ValueError('Demande ou clé de reprise invalide.')
        if profile not in PROFILES:
            raise ValueError('Profil Windows inconnu.')
        files = (
            validate_files(files or initial_files())
            if profile == PROFILE
            else validate_sources(profile, files or {}, complete=files is not None)
        )
        now = time.time()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute(
                'SELECT id,profile,revision FROM projects WHERE owner=? AND session=? AND request_key=?',
                (owner, session, request_key),
            ).fetchone()
            if existing:
                if db.execute('SELECT 1 FROM native_project_archives WHERE project=?', (existing['id'],)).fetchone():
                    raise ValueError('Projet archive : desarchive-le avant toute modification.')
                # A model may discover the recipe through an empty draft, then
                # retry create with complete sources. Populate only that pristine
                # draft atomically; retries never overwrite a populated revision.
                empty = db.execute(
                    'SELECT files FROM revisions WHERE project=? AND number=?', (existing['id'], existing['revision'])
                ).fetchone()[0]
                if (
                    files
                    and profile in GENERIC
                    and existing['profile'] == profile
                    and existing['revision'] == 1
                    and json.loads(empty) == {}
                ):
                    used = db.execute(
                        'SELECT COALESCE(SUM(length(CAST(r.files AS BLOB))),0) FROM revisions r JOIN projects p ON p.id=r.project WHERE p.owner=?',
                        (owner,),
                    ).fetchone()[0]
                    if used + len(json.dumps(files, ensure_ascii=False).encode()) > OWNER_SOURCE_QUOTA:
                        raise ValueError('Quota de sources Windows de 50 Mio atteint.')
                    db.execute(
                        'INSERT INTO revisions VALUES (?,?,?,?,?)',
                        (existing['id'], 2, json.dumps(files, ensure_ascii=False), fingerprint(files), now),
                    )
                    db.execute('UPDATE projects SET revision=2,updated=? WHERE id=?', (now, existing['id']))
                    if source_seed:
                        db.execute(
                            'INSERT OR IGNORE INTO native_project_seeds VALUES (?,?)',
                            (existing['id'], json.dumps(source_seed)),
                        )
                    if enqueue:
                        self._enqueue(db, existing['id'], 2)
                return self._status(db, owner, existing['id'])
            if (
                db.execute(
                    'SELECT count(*) FROM projects p WHERE owner=? AND NOT EXISTS (SELECT 1 FROM native_project_archives a WHERE a.project=p.id)',
                    (owner,),
                ).fetchone()[0]
                >= 30
            ):
                raise ValueError('Limite de 30 projets natifs atteinte.')
            used = db.execute(
                'SELECT COALESCE(SUM(length(CAST(r.files AS BLOB))),0) FROM revisions r JOIN projects p ON p.id=r.project WHERE p.owner=?',
                (owner,),
            ).fetchone()[0]
            if used + len(json.dumps(files, ensure_ascii=False).encode()) > OWNER_SOURCE_QUOTA:
                raise ValueError('Quota de sources Windows de 50 Mio atteint.')
            pid = secrets.token_hex(16)
            db.execute(
                'INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?)',
                (pid, owner, session, title[:120], request, profile, 1, now, now, request_key),
            )
            # Revisions are immutable; retries return the same project.
            db.execute(
                'INSERT INTO revisions VALUES (?,?,?,?,?)',
                (pid, 1, json.dumps(files, ensure_ascii=False), fingerprint(files), now),
            )
            original = human_request if human_request is not None else request
            db.execute('INSERT INTO native_requirements VALUES (?,?,?)', (pid, original, requested_name(original)))
            if source_seed:
                db.execute('INSERT INTO native_project_seeds VALUES (?,?)', (pid, json.dumps(source_seed)))
            if files and enqueue:
                self._enqueue(db, pid, 1)
            return self._status(db, owner, pid)

    def prepare_seed(self, owner, project):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            p = self.owned(db, owner, project)
            if not db.execute('SELECT 1 FROM native_project_seeds WHERE project=?', (project,)).fetchone():
                raise ValueError('Socle initial absent.')
            if db.execute('SELECT 1 FROM builds WHERE project=?', (project,)).fetchone():
                return self._status(db, owner, project)
            now = time.time()
            bid = secrets.token_hex(16)
            diagnostic = 'Socle de calculatrice WPF fourni. Vérifie les exigences humaines ; adapte seulement les écarts. Si le socle les couvre déjà, retourne files=[] et edits=[]. Le contrôleur compilera et exécutera ensuite les tests et la recette Windows.'
            db.execute(
                "INSERT INTO builds(id,project,revision,state,phase,diagnostic,created,updated) VALUES (?,?,?,'failed','Adaptation du socle natif',?,?,?)",
                (bid, project, p['revision'], diagnostic, now, now),
            )
            self._arm_flow(db, project, bid, now)
            return self._status(db, owner, project)

    def _enqueue(self, db, project, revision):
        active = db.execute(
            "SELECT id FROM builds WHERE project=? AND state IN ('queued','leased')", (project,)
        ).fetchone()
        if active:
            raise ValueError('Un build est déjà en cours ; annule-le avant de modifier ou reprendre.')
        now = time.time()
        bid = secrets.token_hex(16)
        db.execute(
            'INSERT INTO builds(id,project,revision,state,phase,created,updated) VALUES (?,?,?,?,?,?,?)',
            (bid, project, revision, 'queued', 'En attente du worker Windows', now, now),
        )
        p = db.execute('SELECT profile,request FROM projects WHERE id=?', (project,)).fetchone()
        if p['profile'] in GENERIC:
            files = json.loads(
                db.execute('SELECT files FROM revisions WHERE project=? AND number=?', (project, revision)).fetchone()[
                    0
                ]
            )
            requirement = db.execute(
                'SELECT application_name FROM native_requirements WHERE project=?', (project,)
            ).fetchone()
            exe = executable_name(p['profile'], files, requirement[0] if requirement else '')
            db.execute('INSERT INTO native_build_contracts VALUES (?,?,1)', (bid, exe))
            acceptance = acceptance_profile(p['profile'], p['request'], requirement[0] if requirement else '')
            db.execute('INSERT INTO native_build_acceptance VALUES (?,?)', (bid, acceptance))
        self._arm_flow(db, project, bid, now)

    def _arm_flow(self, db, project, bid, now):
        flow = db.execute('SELECT * FROM native_flows WHERE project=?', (project,)).fetchone()
        if flow and flow['state'] in ('building', 'repairing') and flow['deadline'] > now:
            db.execute(
                "UPDATE native_flows SET state='building',last_build=?,run=NULL,reason='',updated=? WHERE project=?",
                (bid, now, project),
            )
        else:
            db.execute(
                "INSERT OR REPLACE INTO native_flows(project,generation,state,rounds,max_rounds,deadline,last_build,updated) VALUES (?,?,'building',0,5,?,?,?)",
                (project, secrets.token_hex(16), now + 7200, bid, now),
            )

    def _status(self, db, owner, project):
        result = self.owned(db, owner, project)
        result['archived'] = bool(
            db.execute('SELECT 1 FROM native_project_archives WHERE project=?', (project,)).fetchone()
        )
        result.pop('owner')
        result.pop('request_key')
        row = db.execute(
            'SELECT * FROM builds WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 1', (project,)
        ).fetchone()
        result['build'] = (
            {
                k: row[k]
                for k in (
                    'id',
                    'revision',
                    'state',
                    'phase',
                    'created',
                    'updated',
                    'attempts',
                    'diagnostic',
                    'artifact_sha256',
                    'artifact_size',
                )
            }
            if row
            else None
        )
        if row:
            result['build']['report'] = json.loads(row['report'])
        requirement = db.execute(
            'SELECT human_request,application_name FROM native_requirements WHERE project=?', (project,)
        ).fetchone()
        result['requirements'] = (
            dict(requirement) if requirement else {'human_request': result['request'], 'application_name': ''}
        )
        seed = db.execute('SELECT metadata FROM native_project_seeds WHERE project=?', (project,)).fetchone()
        result['source_seed'] = json.loads(seed[0]) if seed else None
        flow = db.execute(
            'SELECT state,rounds,max_rounds,deadline,reason FROM native_flows WHERE project=?', (project,)
        ).fetchone()
        result['auto_repair'] = dict(flow) if flow else None
        result['upstream'] = UPSTREAM if result['profile'] == PROFILE else None
        if result['profile'] in GENERIC:
            result['contract'] = CONTRACTS[result['profile']]
            result['acceptance_profile'] = acceptance_profile(
                result['profile'], result['request'], result['requirements']['application_name']
            )
            result['acceptance_contract'] = acceptance_contract(result['acceptance_profile'])
            result['instruction'] = (
                'Projet persistant. Génère les sources complètes selon request et contract, update avec expected_revision puis build. Relis status/files et diagnostic pour corriger ce même projet. Une compilation réussie ne prouve pas toutes les exigences ni une recette visuelle.'
            )
        return result

    def status(self, owner, project):
        with self.db() as db:
            return self._status(db, owner, project)

    def list(self, owner, *, include_archived=False):
        with self.db() as db:
            where = (
                ''
                if include_archived
                else ' AND NOT EXISTS (SELECT 1 FROM native_project_archives a WHERE a.project=p.id)'
            )
            ids = [
                r[0]
                for r in db.execute(
                    'SELECT p.id FROM projects p WHERE owner=?'
                    + where
                    + ' ORDER BY updated DESC LIMIT '
                    + ('200' if include_archived else '30'),
                    (owner,),
                )
            ]
            return [self._status(db, owner, pid) for pid in ids]

    def archive(self, owner, project, archived=True):
        if type(archived) is not bool:
            raise ValueError('archived doit etre un booleen.')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            self.owned(db, owner, project)
            exists = bool(db.execute('SELECT 1 FROM native_project_archives WHERE project=?', (project,)).fetchone())
            if exists == archived:
                return self._status(db, owner, project)
            if archived:
                if (
                    db.execute(
                        "SELECT 1 FROM builds WHERE project=? AND state IN ('queued','leased')", (project,)
                    ).fetchone()
                    or db.execute(
                        "SELECT 1 FROM native_flows WHERE project=? AND state IN ('building','repairing')", (project,)
                    ).fetchone()
                ):
                    raise ValueError('Un projet en cours doit etre arrete avant archivage.')
                db.execute('INSERT INTO native_project_archives VALUES (?,?)', (project, time.time()))
            else:
                count = db.execute(
                    'SELECT count(*) FROM projects p WHERE owner=? AND NOT EXISTS (SELECT 1 FROM native_project_archives a WHERE a.project=p.id)',
                    (owner,),
                ).fetchone()[0]
                if count >= 30:
                    raise ValueError(
                        'Limite de 30 projets natifs actifs atteinte : archive un autre projet avant restauration.'
                    )
                db.execute('DELETE FROM native_project_archives WHERE project=?', (project,))
            return self._status(db, owner, project)

    def files(self, owner, project):
        with self.db() as db:
            p = self.owned(db, owner, project)
            return json.loads(
                db.execute(
                    'SELECT files FROM revisions WHERE project=? AND number=?', (project, p['revision'])
                ).fetchone()[0]
            )

    def update(self, owner, project, expected_revision, replacements):
        if not isinstance(replacements, dict) or not replacements:
            raise ValueError(
                'files doit être un objet JSON non vide {"chemin": "contenu complet"}, pas une chaîne contenant du JSON.'
            )
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            p = self.owned(db, owner, project)
            if db.execute('SELECT 1 FROM native_project_archives WHERE project=?', (project,)).fetchone():
                raise ValueError('Projet archive : desarchive-le avant modification.')
            if p['revision'] != expected_revision:
                raise ValueError(
                    'Révision obsolète : révision actuelle '
                    + str(p['revision'])
                    + '. Relis files (qui retourne revision), puis update avec expected_revision à jour.'
                )
            if db.execute(
                "SELECT 1 FROM builds WHERE project=? AND state IN ('queued','leased')", (project,)
            ).fetchone():
                raise ValueError('Annule le build actif avant de modifier ce projet.')
            files = json.loads(
                db.execute(
                    'SELECT files FROM revisions WHERE project=? AND number=?', (project, p['revision'])
                ).fetchone()[0]
            )
            original_fingerprint = fingerprint(files)
            for name, content in replacements.items():
                if content is None:
                    files.pop(name, None)
                else:
                    files[name] = content
            if p['profile'] == PROFILE:
                validate_files(files)
            else:
                validate_sources(p['profile'], files, complete=False)
            if fingerprint(files) == original_fingerprint:
                return self._status(db, owner, project)
            revision = p['revision'] + 1
            if revision > 200:
                raise ValueError('Limite de 200 révisions par projet atteinte.')
            serialized = json.dumps(files, ensure_ascii=False)
            used = db.execute(
                'SELECT COALESCE(SUM(length(CAST(r.files AS BLOB))),0) FROM revisions r '
                'JOIN projects p ON p.id=r.project WHERE p.owner=?',
                (owner,),
            ).fetchone()[0]
            if used + len(serialized.encode()) > OWNER_SOURCE_QUOTA:
                raise ValueError('Quota de sources Windows de 50 Mio atteint.')
            db.execute(
                'INSERT INTO revisions VALUES (?,?,?,?,?)',
                (project, revision, serialized, fingerprint(files), time.time()),
            )
            db.execute('UPDATE projects SET revision=?,updated=? WHERE id=?', (revision, time.time(), project))
            return self._status(db, owner, project)

    def build(self, owner, project, expected_revision=None, *, generate_missing=False):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            p = self.owned(db, owner, project)
            if db.execute('SELECT 1 FROM native_project_archives WHERE project=?', (project,)).fetchone():
                raise ValueError('Projet archive : desarchive-le avant compilation.')
            if expected_revision is not None and p['revision'] != expected_revision:
                raise ValueError('Les sources ont changé depuis leur lecture ; relis files avant compilation.')
            previous = db.execute(
                'SELECT * FROM builds WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 1', (project,)
            ).fetchone()
            if previous and source_failure(dict(previous)):
                hashes = {
                    r['number']: r['sha256']
                    for r in db.execute(
                        'SELECT number,sha256 FROM revisions WHERE project=? AND number IN (?,?)',
                        (project, previous['revision'], p['revision']),
                    )
                }
                if hashes.get(previous['revision']) == hashes.get(p['revision']):
                    raise ValueError(
                        'Ces sources ont déjà échoué sur une erreur de compilation. Corrige-les avec update avant build ; /native resume '
                        + project
                        + ' demande cette correction à KChat.'
                    )
            if p['profile'] in GENERIC:
                files = json.loads(
                    db.execute(
                        'SELECT files FROM revisions WHERE project=? AND number=?', (project, p['revision'])
                    ).fetchone()[0]
                )
                try:
                    validate_sources(p['profile'], files)
                    requirement = db.execute(
                        'SELECT application_name FROM native_requirements WHERE project=?', (project,)
                    ).fetchone()
                    executable_name(p['profile'], files, requirement[0] if requirement else '')
                except ValueError as error:
                    if not files and not generate_missing:
                        raise
                    now = time.time()
                    bid = secrets.token_hex(16)
                    phase = 'Génération initiale des sources' if not files else 'Prévalidation des sources échouée'
                    diagnostic = (
                        'Sources initiales absentes : génère tous les fichiers de l’application et ses vrais tests métier selon la demande et le contrat. '
                        if not files
                        else ''
                    ) + str(error)
                    db.execute(
                        "INSERT INTO builds(id,project,revision,state,phase,diagnostic,created,updated) VALUES (?,?,?,'failed',?,?,?,?)",
                        (bid, project, p['revision'], phase, diagnostic, now, now),
                    )
                    self._arm_flow(db, project, bid, now)
                    return self._status(db, owner, project)
            self._enqueue(db, project, p['revision'])
            db.execute('UPDATE projects SET updated=? WHERE id=?', (time.time(), project))
            return self._status(db, owner, project)

    def record_turn(self, owner, session, turn, project, action, revision=None):
        if action not in ('create', 'update', 'build', 'resume', 'cancel', 'files', 'status'):
            raise ValueError('Action de projet invalide.')
        with self.db() as db:
            p = self.owned(db, owner, project)
            revision = p['revision'] if revision is None else revision
            changed = int(action not in ('files', 'status'))
            db.execute(
                'INSERT INTO native_turns VALUES (?,?,?,?,?,?,?,?) '
                'ON CONFLICT(owner,session,turn,project) DO UPDATE SET revision=max(native_turns.revision,excluded.revision), '
                'changed=max(native_turns.changed,excluded.changed), '
                'cancelled=CASE WHEN ? THEN native_turns.cancelled ELSE excluded.cancelled END,updated=excluded.updated',
                (
                    owner,
                    session,
                    str(turn),
                    project,
                    revision,
                    changed,
                    int(action == 'cancel'),
                    time.time(),
                    int(not changed),
                ),
            )

    def turn_projects(self, owner, session, turn):
        with self.db() as db:
            return [
                dict(r)
                for r in db.execute(
                    'SELECT * FROM native_turns WHERE owner=? AND session=? AND turn=? ORDER BY updated',
                    (owner, session, str(turn)),
                )
            ]

    def cancel(self, owner, project):
        with self.db() as db:
            self.owned(db, owner, project)
            db.execute(
                "UPDATE native_flows SET state='cancelled',reason='Annulé par l’utilisateur',updated=? WHERE project=?",
                (time.time(), project),
            )
            db.execute(
                "UPDATE builds SET state='cancelled',phase='Annulé',lease=NULL,updated=? "
                "WHERE project=? AND state IN ('queued','leased')",
                (time.time(), project),
            )
            return self._status(db, owner, project)

    def claim(self, worker, capabilities):
        now = time.time()
        profiles = capabilities.get('profiles', [])
        if (
            capabilities.get('platform') != 'windows'
            or not isinstance(profiles, list)
            or not profiles
            or any(p not in PROFILES for p in profiles)
        ):
            raise ValueError('Le worker doit annoncer Windows et des profils connus.')
        owners = json.loads(worker['owners'])
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute(
                'UPDATE workers SET seen=?,capabilities=? WHERE id=?',
                (now, json.dumps(capabilities)[:4000], worker['id']),
            )
            db.execute(
                "UPDATE builds SET state=CASE WHEN attempts<3 THEN 'queued' ELSE 'failed' END, "
                "phase='Worker interrompu ; reprise conservée',lease=NULL,updated=? "
                "WHERE state='leased' AND expires<?",
                (now, now),
            )
            # One lease per worker; a second polling process cannot run a second build.
            if db.execute("SELECT 1 FROM builds WHERE worker=? AND state='leased'", (worker['id'],)).fetchone():
                return None
            placeholders = ','.join('?' for _ in owners)
            row = db.execute(
                "SELECT b.*,p.owner,p.profile FROM builds b JOIN projects p ON p.id=b.project "
                "WHERE b.state='queued' AND p.owner IN ("
                + placeholders
                + ') AND p.profile IN ('
                + ','.join('?' for _ in profiles)
                + ') ORDER BY b.created LIMIT 1',
                owners + profiles,
            ).fetchone()
            if not row:
                return None
            lease = secrets.token_hex(32)
            db.execute(
                "UPDATE builds SET state='leased',phase='Préparation Windows',worker=?,lease=?,"
                'expires=?,updated=?,attempts=attempts+1 WHERE id=?',
                (worker['id'], lease, now + LEASE_SECONDS, now, row['id']),
            )
            revision = db.execute(
                'SELECT files,sha256 FROM revisions WHERE project=? AND number=?', (row['project'], row['revision'])
            ).fetchone()
            contract = db.execute('SELECT * FROM native_build_contracts WHERE build=?', (row['id'],)).fetchone()
            acceptance = db.execute(
                'SELECT profile FROM native_build_acceptance WHERE build=?', (row['id'],)
            ).fetchone()
            requirement = db.execute(
                'SELECT application_name FROM native_requirements WHERE project=?', (row['project'],)
            ).fetchone()
            return {
                'id': row['id'],
                'project': row['project'],
                'revision': row['revision'],
                'profile': row['profile'],
                'lease': lease,
                'files': json.loads(revision['files']),
                'source_sha256': revision['sha256'],
                'upstream': UPSTREAM if row['profile'] == PROFILE else None,
                'budget_seconds': 5400,
                'lease_seconds': LEASE_SECONDS,
                'executable': contract['executable'] if contract else 'app.exe',
                'application_name': requirement[0] if requirement else '',
                'acceptance_profile': acceptance[0] if acceptance else '',
                'runtime_required': bool(contract and contract['runtime_required']),
            }

    def _leased(self, db, worker, build, lease):
        row = db.execute(
            "SELECT b.*,p.owner,p.profile FROM builds b JOIN projects p ON p.id=b.project "
            "WHERE b.id=? AND b.worker=? AND b.lease=? AND b.state='leased' AND b.expires>?",
            (build, worker['id'], lease, time.time()),
        ).fetchone()
        if not row or row['owner'] not in json.loads(worker['owners']):
            raise PermissionError('Bail expiré, annulé ou remplacé ; arrêter le build local.')
        return row

    def heartbeat(self, worker, build, lease, phase='', diagnostic=''):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            self._leased(db, worker, build, lease)
            db.execute(
                'UPDATE builds SET expires=?,updated=?,phase=?,diagnostic=? WHERE id=?',
                (time.time() + LEASE_SECONDS, time.time(), phase[:250], diagnostic[-24000:], build),
            )

    def finish(self, worker, build, lease, success, report, diagnostic=''):
        report_text = json.dumps(report, ensure_ascii=False)
        if len(report_text.encode()) > 64000:
            raise ValueError('Rapport trop volumineux.')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = self._leased(db, worker, build, lease)
            artifact = self.artifact_path(build)
            if success:
                if not artifact.is_file():
                    raise ValueError('Archive Windows manquante ; aucune livraison validée.')
                if (row['profile'] == PROFILE and report.get('upstream_commit') != UPSTREAM['commit']) or report.get(
                    'revision'
                ) != row['revision']:
                    raise ValueError('Le rapport ne correspond pas à la source épinglée.')
                revision = db.execute(
                    'SELECT sha256 FROM revisions WHERE project=? AND number=?', (row['project'], row['revision'])
                ).fetchone()
                if report.get('source_sha256') != revision[0] or report.get('native_pe_verified') is not True:
                    raise ValueError('Preuves de compilation natives incomplètes.')
                if row['profile'] == PROFILE:
                    self.verify_archive(artifact, row, revision[0])
                else:
                    from native_archive import verify_generic

                    files = json.loads(
                        db.execute(
                            'SELECT files FROM revisions WHERE project=? AND number=?',
                            (row['project'], row['revision']),
                        ).fetchone()[0]
                    )
                    contract = db.execute(
                        'SELECT executable,runtime_required FROM native_build_contracts WHERE build=?', (build,)
                    ).fetchone()
                    expected = dict(row, **dict(contract)) if contract else dict(row)
                    requirement = db.execute(
                        'SELECT application_name FROM native_requirements WHERE project=?', (row['project'],)
                    ).fetchone()
                    expected['application_name'] = requirement[0] if requirement else ''
                    acceptance = db.execute(
                        'SELECT profile FROM native_build_acceptance WHERE build=?', (build,)
                    ).fetchone()
                    expected['acceptance_profile'] = acceptance[0] if acceptance else ''
                    verify_generic(artifact, expected, files, report)
            db.execute(
                'UPDATE builds SET state=?,phase=?,report=?,diagnostic=?,updated=?,lease=NULL WHERE id=?',
                (
                    'succeeded' if success else 'failed',
                    'Compilé ; recette interactive à effectuer' if success else 'Échec Windows',
                    report_text,
                    diagnostic[-24000:],
                    time.time(),
                    build,
                ),
            )

    def validation_failure(self, owner, project, build, artifact_sha256, report):
        """Owner-scoped negative QA feedback; cannot attest success or reset a flow."""
        if (
            not isinstance(artifact_sha256, str)
            or not re.fullmatch('[a-f0-9]{64}', artifact_sha256)
            or not isinstance(report, dict)
            or report.get('success') is not False
            or not isinstance(report.get('failures'), list)
            or not 1 <= len(report['failures']) <= 50
            or not all(isinstance(x, str) and 0 < len(x) <= 2048 for x in report['failures'])
            or len(json.dumps(report, ensure_ascii=False).encode()) > 32000
        ):
            raise ValueError('Rapport indépendant d’échec requis (50 erreurs, 32 Ko maximum).')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            p = self.owned(db, owner, project)
            b = db.execute('SELECT * FROM builds WHERE id=? AND project=?', (build, project)).fetchone()
            if not b:
                raise LookupError('Build introuvable.')
            if artifact_sha256 != b['artifact_sha256']:
                raise ValueError('Empreinte du livrable différente du rapport.')
            prior = db.execute(
                'SELECT owner,artifact_sha256 FROM native_validation_failures WHERE build=?', (build,)
            ).fetchone()
            if prior:
                if prior['owner'] != owner or prior['artifact_sha256'] != artifact_sha256:
                    raise ValueError('Rapport déjà attribué.')
                return self._status(db, owner, project)
            latest = db.execute(
                'SELECT id FROM builds WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 1', (project,)
            ).fetchone()
            flow = db.execute('SELECT * FROM native_flows WHERE project=?', (project,)).fetchone()
            if (
                p['profile'] not in GENERIC
                or b['state'] != 'succeeded'
                or b['revision'] != p['revision']
                or latest[0] != build
                or not flow
                or flow['last_build'] != build
                or flow['state'] not in ('building', 'succeeded')
            ):
                raise ValueError('Rapport limité au dernier livrable courant et à son cycle actif ou réussi.')
            runtime = json.loads(b['report']).get('native_runtime', {})
            if not runtime.get('executable_sha256') or report.get('executable_sha256') != runtime['executable_sha256']:
                raise ValueError('La recette porte sur un autre exécutable.')
            if p['profile'] == 'csharp-dotnet' and (
                not runtime.get('managed_application_sha256')
                or report.get('managed_application_sha256') != runtime['managed_application_sha256']
            ):
                raise ValueError('La recette porte sur une autre application .NET.')
            now = time.time()
            payload = json.dumps(report, ensure_ascii=False)
            db.execute(
                'INSERT INTO native_validation_failures VALUES (?,?,?,?,?)',
                (build, owner, artifact_sha256, payload, now),
            )
            diagnostic = (
                'NATIVE_FUNCTIONAL_ERROR: recette indépendante sur le ZIP '
                + artifact_sha256
                + '\n'
                + '\n'.join(report['failures'])
            )
            db.execute(
                "UPDATE builds SET state='failed',phase='Recette indépendante échouée',diagnostic=?,updated=? WHERE id=?",
                (diagnostic[:24000], now, build),
            )
            expired = flow['deadline'] <= now
            db.execute(
                "UPDATE native_flows SET state=?,run=NULL,reason=?,updated=? WHERE project=? AND generation=?",
                (
                    'stopped' if expired else 'building',
                    'Recette indépendante échouée après expiration du cycle.' if expired else '',
                    now,
                    project,
                    flow['generation'],
                ),
            )
            return self._status(db, owner, project)

    def capture_requirements(self, owner, project, human_request):
        with self.db() as db:
            self.owned(db, owner, project)
            # Only the human turn can establish the durable requested name.
            db.execute(
                'INSERT INTO native_requirements VALUES (?,?,?) ON CONFLICT(project) DO UPDATE SET human_request=excluded.human_request,application_name=excluded.application_name',
                (project, human_request, requested_name(human_request)),
            )

    def artifact_path(self, build):
        if not isinstance(build, str) or not ID.fullmatch(build):
            raise ValueError('Identifiant de build invalide.')
        return self.root / 'artifacts' / (build + '.zip')

    def upload(self, worker, build, lease, source, expected_sha256):
        with self.db() as db:
            self._leased(db, worker, build, lease)
        destination = self.artifact_path(build)
        temporary = destination.with_suffix('.' + secrets.token_hex(8) + '.part')
        size = 0
        digest = hashlib.sha256()
        try:
            with temporary.open('xb') as output:
                for chunk in source:
                    size += len(chunk)
                    if size > MAX_ARTIFACT:
                        raise ValueError('Archive limitée à 250 Mio.')
                    digest.update(chunk)
                    output.write(chunk)
            if size == 0 or not secrets.compare_digest(digest.hexdigest(), expected_sha256):
                raise ValueError('SHA-256 de livraison incorrect.')
            # Revalidate after streaming, fencing stale or cancelled workers.
            with self.db() as db:
                db.execute('BEGIN IMMEDIATE')
                current = self._leased(db, worker, build, lease)
                used = db.execute(
                    'SELECT COALESCE(SUM(b.artifact_size),0) FROM builds b '
                    'JOIN projects p ON p.id=b.project WHERE p.owner=? AND b.id<>?',
                    (current['owner'], build),
                ).fetchone()[0]
                if used + size > OWNER_ARTIFACT_QUOTA:
                    raise ValueError('Quota des archives de builds Windows de 1 Gio atteint.')
                temporary.replace(destination)
                db.execute(
                    'UPDATE builds SET artifact_sha256=?,artifact_size=? WHERE id=?', (digest.hexdigest(), size, build)
                )
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def verify_archive(path, build, source_sha256):
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                names = {i.filename for i in entries}
                if len(names) != len(entries) or len(entries) > 500:
                    raise ValueError('Archive ambiguë ou trop de fichiers.')
                if sum(i.file_size for i in entries) > 600 * 1024 * 1024:
                    raise ValueError('Archive décompressée trop volumineuse.')
                for name in names:
                    if '\\' in name or ':' in name or name.startswith('/') or '..' in PurePosixPath(name).parts:
                        raise ValueError('Chemin dangereux dans le ZIP Windows.')
                required = ALLOWED_FILES | {
                    'wezterm.exe',
                    'wezterm-gui.exe',
                    'project.json',
                    'build-report.json',
                    'Start-KChat-SSH.vbs',
                    'LICENSE-WezTerm.md',
                }
                if not required <= names:
                    raise ValueError('Livrables Windows incomplets.')
                for name in ('wezterm.exe', 'wezterm-gui.exe'):
                    with archive.open(name) as stream:
                        header = stream.read(64)
                        if len(header) != 64 or header[:2] != b'MZ':
                            raise ValueError('Faux exécutable Windows dans le ZIP.')
                        offset = struct.unpack_from('<I', header, 60)[0]
                        if offset > 1024 * 1024:
                            raise ValueError('En-tête PE invalide.')
                        stream.seek(offset)
                        pe = stream.read(96)
                    if len(pe) != 96 or pe[:4] != b'PE\0\0' or struct.unpack_from('<H', pe, 4)[0] != 0x8664:
                        raise ValueError('Binaire PE x64 invalide.')
                    if name == 'wezterm-gui.exe' and struct.unpack_from('<H', pe, 92)[0] != 2:
                        raise ValueError('Sous-système graphique Windows absent.')
                if archive.getinfo('project.json').file_size > 10000:
                    raise ValueError('Manifeste ZIP trop volumineux.')
                manifest = json.loads(archive.read('project.json'))
                if (
                    manifest.get('upstream') != UPSTREAM
                    or manifest.get('revision') != build['revision']
                    or manifest.get('source_sha256') != source_sha256
                ):
                    raise ValueError('Manifeste ZIP différent de la révision demandée.')
                if any(archive.getinfo(name).file_size > 256 * 1024 for name in ALLOWED_FILES):
                    raise ValueError('Sources du ZIP trop volumineuses.')
                files = {name: archive.read(name).decode('utf-8') for name in ALLOWED_FILES}
                if fingerprint(files) != source_sha256:
                    raise ValueError('Sources livrées différentes des sources demandées.')
        except (zipfile.BadZipFile, KeyError, UnicodeError) as error:
            raise ValueError('Archive Windows invalide : ' + str(error)) from None

    def download(self, owner, project, build):
        with self.db() as db:
            self.owned(db, owner, project)
            row = db.execute("SELECT state FROM builds WHERE id=? AND project=?", (build, project)).fetchone()
            if not row or row['state'] != 'succeeded':
                raise LookupError('Aucun livrable validé pour ce build.')
        return self.artifact_path(build)

    def delete_owner(self, owner):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            builds = [
                r[0]
                for r in db.execute(
                    'SELECT b.id FROM builds b JOIN projects p ON p.id=b.project WHERE p.owner=?', (owner,)
                )
            ]
            db.execute('DELETE FROM projects WHERE owner=?', (owner,))
        for build in builds:
            self.artifact_path(build).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description='Provisionner un worker Windows KChat (sur le serveur Linux).')
    parser.add_argument('--data', required=True)
    parser.add_argument('--worker', required=True)
    parser.add_argument('--owner', action='append', required=True)
    parser.add_argument('--token-file', required=True)
    args = parser.parse_args()
    token = secrets.token_urlsafe(48)
    with open(args.token_file, 'x', encoding='utf-8') as output:
        output.write(token + '\n')
    os.chmod(args.token_file, 0o600)
    Store(args.data).provision(args.worker, args.owner, token)
    print('Worker enregistré. Transférer le fichier de jeton par un canal privé ; ne pas le coller dans le chat.')


if __name__ == '__main__':
    main()
