"""Install the Arnaud-only dashboard extension; run after deploying the KChat sources."""
from pathlib import Path
import hashlib
import secrets
import shutil
import sqlite3
import subprocess
import yaml

ROOT=Path('/home/arnaud/HERMES')
SOURCE=ROOT/'tools/kchat'
HOME=ROOT/'.hermes-web'
DATA=ROOT/'kchat-data'
target=HOME/'plugins/kchat-admin'
shutil.copytree(SOURCE/'hermes_admin',target,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__'))
key=DATA/'admin-bridge.key'
if not key.exists():key.write_text(secrets.token_urlsafe(48))
key.chmod(0o600)
c=yaml.safe_load((HOME/'config.yaml').read_text())
plugins=c.setdefault('plugins',{})
enabled=plugins.setdefault('enabled',[])
if 'kchat-admin' not in enabled:enabled.append('kchat-admin')
plugins['disabled']=[x for x in plugins.get('disabled',[]) if x!='kchat-admin']
(HOME/'config.yaml').write_text(yaml.safe_dump(c,allow_unicode=True,sort_keys=False))
(HOME/'config.yaml').chmod(0o600)

# Register origins for older generated media, using exact byte matches. Never delete here.
with sqlite3.connect(DATA/'accounts.sqlite3') as db:
    db.execute('CREATE TABLE IF NOT EXISTS account_artifact_origins(file TEXT PRIMARY KEY, owner TEXT, path TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS admin_deletions(owner TEXT PRIMARY KEY, native_ids TEXT NOT NULL)')
    rows=db.execute('SELECT f.id,f.owner,f.size FROM files f JOIN account_artifacts a ON a.id=f.id WHERE NOT EXISTS (SELECT 1 FROM account_artifact_origins o WHERE o.file=f.id)').fetchall()
    wanted={}
    for fid,owner,size in rows:
        path=DATA/'files'/fid
        if path.is_file():
            with path.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            wanted.setdefault((size,digest),[]).append((fid,owner))
    sizes={key[0] for key in wanted}
    for media_root in (HOME/'generated-images',HOME/'generated-videos'):
        if not media_root.exists():continue
        for path in media_root.rglob('*'):
            if path.is_symlink() or not path.is_file() or path.stat().st_size not in sizes:continue
            with path.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            for fid,owner in wanted.get((path.stat().st_size,digest),[]):
                db.execute('INSERT OR IGNORE INTO account_artifact_origins VALUES (?,?,?)',(fid,owner,str(path.resolve())))
subprocess.run(['systemctl','--user','restart','kchat-web'],check=True)
subprocess.run(['systemctl','--user','restart','hermes-web'],check=True)
print('Hermes accounts section installed; gateway and model left running.')
