"""Bridge private uploads to the existing image tool's session reference store."""

import hashlib
import os
from pathlib import Path
import secrets
import shutil
import sqlite3

REFERENCE_DB = Path(os.environ.get('KCHAT_REFERENCE_DB', '/home/arnaud/HERMES/site-chat/media-context.sqlite3'))
REFERENCE_DIR = Path(os.environ.get('KCHAT_REFERENCE_DIR', '/home/arnaud/HERMES/site-chat/media/kchat'))


def remember_reference(native_session, source):
    """Copy only a caller-validated owned image into the worker's existing media root."""
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = hashlib.sha256(native_session.encode()).hexdigest()
    target = REFERENCE_DIR / (name + '.img')
    temporary = REFERENCE_DIR / (name + '.' + secrets.token_hex(8) + '.tmp')
    try:
        shutil.copyfile(source, temporary)
        temporary.chmod(0o600)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    with sqlite3.connect(REFERENCE_DB, timeout=30) as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS images (session TEXT PRIMARY KEY, path TEXT)')
        connection.execute('INSERT OR REPLACE INTO images VALUES (?,?)', (native_session, str(target)))
    return target


def carry_reference(old_session, new_session):
    if old_session == new_session or not REFERENCE_DB.exists():
        return
    with sqlite3.connect(REFERENCE_DB, timeout=30) as connection:
        row = connection.execute('SELECT path FROM images WHERE session=?', (old_session,)).fetchone()
        if row:
            # An image tool may already have set a newer reference under the compressed session.
            connection.execute('INSERT OR IGNORE INTO images VALUES (?,?)', (new_session, row[0]))
