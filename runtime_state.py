"""Persist each isolated Hermes profile without making it a chat attachment."""

import base64
import json
import time
import account_tools as account


def init():
    with account.db() as db:
        db.execute(
            'CREATE TABLE IF NOT EXISTS account_runtime_states(owner TEXT PRIMARY KEY,data BLOB NOT NULL,size INTEGER NOT NULL,updated REAL NOT NULL)'
        )
        db.execute('CREATE TABLE IF NOT EXISTS account_native_cron(owner TEXT PRIMARY KEY,native TEXT NOT NULL)')


def restore(owner, child=False):
    init()
    with account.db() as db:
        import personal_tools

        personal_tools.active(db, owner)
        row = db.execute('SELECT data FROM account_runtime_states WHERE owner=?', (owner,)).fetchone()
    if not row:
        return None
    data = row[0]
    if child:
        import io, tarfile

        output = io.BytesIO()
        with (
            tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as source,
            tarfile.open(fileobj=output, mode='w:gz') as target,
        ):
            for member in source:
                if member.isfile() and (member.name.startswith('workspace/') or member.name.startswith('home/skills/')):
                    target.addfile(member, source.extractfile(member))
        data = output.getvalue()
    return base64.b64encode(data).decode()


def save(owner, result):
    if result.get('empty'):
        return
    if result.get('error'):
        raise ValueError('Le profil privé ne peut pas être sauvegardé : ' + result['error'])
    data = base64.b64decode(result['data'], validate=True)
    if len(data) > 192 * 1024 * 1024:
        raise ValueError('Profil privé supérieur à 192 Mo.')
    with account.db() as db:
        db.execute('BEGIN IMMEDIATE')
        import personal_tools

        personal_tools.active(db, owner)
        old = db.execute('SELECT size FROM account_runtime_states WHERE owner=?', (owner,)).fetchone()
        if account.occupied(db, owner) - (old[0] if old else 0) + len(data) > account.LIMIT:
            raise ValueError('Le profil Hermes privé dépasserait la limite de stockage du compte.')
        db.execute(
            'INSERT OR REPLACE INTO account_runtime_states VALUES (?,?,?,?)', (owner, data, len(data), time.time())
        )


def used(db, owner):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_runtime_states'").fetchone():
        return 0
    row = db.execute('SELECT size FROM account_runtime_states WHERE owner=?', (owner,)).fetchone()
    return row[0] if row else 0
