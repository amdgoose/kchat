import sqlite3
import os
from pathlib import Path
DB=Path(os.environ.get('KCHAT_REFERENCE_DB','/home/arnaud/HERMES/site-chat/media-context.sqlite3'))
def connection():
    DB.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    db=sqlite3.connect(DB,timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS images (session TEXT PRIMARY KEY, path TEXT)')
    DB.chmod(0o600)
    return db
def remember(session,path):
    if not session: raise ValueError('Conversation identity required')
    with connection() as db:
        db.execute('INSERT OR REPLACE INTO images VALUES (?,?)',(str(session),str(path)))
def previous(session):
    with connection() as db:
        row=db.execute('SELECT path FROM images WHERE session=?',(str(session),)).fetchone()
    if not row or not Path(row[0]).is_file(): raise ValueError('Aucune image dans cette conversation. Demande une image au visiteur.')
    return row[0]
