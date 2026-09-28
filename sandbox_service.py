"""Private broker for per-account browsers/workspaces and durable reminders."""
import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
import account_tools as account
import personal_tools as personal
import agent_jobs
from public_proxy import Server,Handler

ROOT=account.DATA/'sandboxes'
IMAGE='kchat-private-tools:1'
MAX_BOXES=6
boxes={};locks={};catalog_lock=threading.RLock()
KEY=account.DATA/'tools-bridge.key'


def authorize(request):
    if request.client.host!='127.0.0.1' or not secrets.compare_digest(request.headers.get('X-KChat-Tools',''),KEY.read_text().strip()):
        raise HTTPException(403,'Accès refusé.')


def owner_lock(owner):
    with catalog_lock:return locks.setdefault(owner,threading.RLock())


def docker(args,**kwargs):
    return subprocess.run(['docker',*args],check=True,capture_output=True,**kwargs)


def stop(owner):
    with catalog_lock:
        box=boxes.pop(owner,None)
        name='kchat-box-'+hashlib.sha256(owner.encode()).hexdigest()[:24]
        subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=20)
        if box:
            box['proxy'].shutdown();box['proxy'].server_close()
        path=ROOT/hashlib.sha256(owner.encode()).hexdigest()[:24]
        if path.is_symlink() or path.resolve().parent!=ROOT.resolve():raise ValueError('Invalid sandbox path')
        if path.exists():shutil.rmtree(path)


def ensure(owner):
    with catalog_lock:
        if owner in boxes:return boxes[owner]
        if len(boxes)>=MAX_BOXES:raise ValueError('Tous les espaces de travail sont occupés. Réessaie dans quelques minutes.')
        name='kchat-box-'+hashlib.sha256(owner.encode()).hexdigest()[:24]
        path=ROOT/hashlib.sha256(owner.encode()).hexdigest()[:24];path.mkdir(parents=True,exist_ok=True,mode=0o700)
        sock=path/'egress.sock';sock.unlink(missing_ok=True)
        proxy=Server(str(sock),Handler);sock.chmod(0o600)
        threading.Thread(target=proxy.serve_forever,daemon=True).start()
        try:
            docker(['run','-d','--name',name,'--label','kchat.private-tools=1','--network','none','--read-only','--init',
                '--user',str(os.getuid())+':'+str(os.getgid()),'--cap-drop=ALL','--security-opt=no-new-privileges',
                '--pids-limit','256','--memory','1536m','--cpus','1.5','--log-driver','none',
                '--tmpfs','/tmp:rw,nosuid,nodev,size=256m,mode=1777',
                '--tmpfs','/workspace:rw,nosuid,nodev,size=128m,mode=1777',
                '--mount','type=bind,source='+str(path)+',target=/proxy,readonly',IMAGE],timeout=40)
            box={'name':name,'proxy':proxy,'used':time.time()};boxes[owner]=box
            for attempt in range(40):
                try:
                    docker(['exec',name,'python','-c','import socket;s=socket.create_connection(("127.0.0.1",8765),1);s.close()'],timeout=3);break
                except Exception:time.sleep(.1)
            else:raise ValueError('L’espace isolé ne démarre pas.')
            return box
        except Exception:
            proxy.shutdown();proxy.server_close();stop(owner);raise


def run_command(u,args):
    owner=u['id'];kind=args.get('kind')
    scope=owner+':'+u['_agent_run']['id'] if u.get('_agent_run') else owner
    if kind not in ('browser','file','execute'):raise ValueError('Outil inconnu.')
    # Reject any model-controlled broker/internal fields before forwarding.
    allowed={'browser':{'action','url','ref','text','key','pixels'},'file':{'action','path','text','file','offset'},'execute':{'language','code','timeout'}}
    a={k:v for k,v in args.items() if k in allowed[kind]};a['kind']=kind
    with owner_lock(owner):
        with account.db() as c:
            personal.active(c,owner)
            r=c.execute('SELECT state FROM personal_browser WHERE owner=?',(owner,)).fetchone()
        if kind=='browser' and r:a['storage']=json.loads(r[0])
        if kind=='file' and a.get('action')=='import':
            f=account.file_for(u,a.get('file'));data=f['path'].read_bytes()
            if len(data)>20*1024*1024:raise ValueError('Import limité à 20 Mo.')
            a['data']=base64.b64encode(data).decode();a['path']=a.get('path') or f['name']
        box=ensure(scope);box['used']=time.time()
        try:
            result=docker(['exec','-i',box['name'],'python','/opt/worker.py','call'],input=json.dumps(a).encode(),timeout=125)
            if len(result.stdout)>30*1024*1024:raise ValueError('Résultat trop volumineux.')
            result=json.loads(result.stdout)
        except Exception:
            stop(scope);raise ValueError('L’espace de travail a été interrompu. Les documents déjà exportés sont conservés ; les fichiers temporaires doivent être recréés.')
        box['used']=time.time()
        if 'storage' in result:
            state=json.dumps(result.pop('storage'))
            if len(state)>5*1024*1024:raise ValueError('État du navigateur trop volumineux ; ferme le navigateur.')
            if not u.get('_agent_run'):
                with account.db() as c:
                    c.execute('BEGIN IMMEDIATE');personal.active(c,owner)
                    c.execute('INSERT OR REPLACE INTO personal_browser VALUES (?,?)',(owner,state))
        if kind=='file' and a.get('action')=='export' and 'data' in result:return export(u,result)
        return result


def export(u,result):
    data=base64.b64decode(result['data'],validate=True)
    if len(data)>20*1024*1024:raise ValueError('Export limité à 20 Mo.')
    fid=secrets.token_hex(24);name=Path(result['name']).name[:150];mime=mimetypes.guess_type(name)[0] or 'application/octet-stream'
    path=account.DATA/'files'/fid
    try:
        path.write_bytes(data);path.chmod(0o600)
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE');personal.active(c,u['id'])
            if account.occupied(c,u['id'])+len(data)>account.LIMIT:raise ValueError('Limite de stockage de 500 Mo atteinte.')
            c.execute('INSERT INTO files VALUES (?,?,?,?,?,?)',(fid,u['id'],name,mime,len(data),time.time()))
            c.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)',(fid,u['id'],u['session'],time.time()))
        return {'attachment_id':fid,'name':name,'mime':mime,'instruction':'Fichier joint automatiquement au chat et disponible pour kchat_send_message.'}
    except BaseException:path.unlink(missing_ok=True);raise


def maintenance(stop_event):
    while not stop_event.wait(3):
        try:personal.dispatch_once()
        except Exception:pass  # Reminder state remains durable; never replay a delivery marked in-flight.
        with catalog_lock:expired=[owner for owner,b in boxes.items() if time.time()-b['used']>1800]
        for owner in expired:
            lock=owner_lock(owner)
            if lock.acquire(blocking=False):
                try:
                    with catalog_lock:box=boxes.get(owner)
                    if box and time.time()-box['used']>1800:stop(owner)
                finally:lock.release()


@asynccontextmanager
async def lifespan(app):
    personal.init();agent_jobs.init();ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Only remove containers explicitly labelled as owned by this service.
    old=docker(['ps','-aq','--filter','label=kchat.private-tools=1'],timeout=15).stdout.decode().split()
    if old:docker(['rm','-f',*old],timeout=30)
    with account.db() as c:c.execute("UPDATE personal_reminders SET state='uncertain',last_result='Service interrompu pendant l’envoi ; pas de renvoi automatique.' WHERE state='delivering'")
    done=threading.Event();thread=threading.Thread(target=maintenance,args=(done,),daemon=True);thread.start()
    agent_jobs.stopping=False
    planner=asyncio.create_task(agent_jobs.scheduler())
    yield
    agent_jobs.stopping=True
    with account.db() as c:owners=[r[0] for r in c.execute("SELECT DISTINCT owner FROM agent_runs WHERE state IN ('starting','running','cancel_requested','stopping')")]
    for owner in owners:
        try:await agent_jobs.cancel_owner(owner,cancel_schedules=False)
        except Exception:logging.getLogger('kchat.tools').warning('Work still stopping on shutdown')
    planner.cancel()
    try:await planner
    except asyncio.CancelledError:pass
    done.set();thread.join(timeout=95)
    for owner in list(boxes):stop(owner)


app=FastAPI(docs_url=None,openapi_url=None,lifespan=lifespan)

@app.get('/health')
def health():return {'ok':True}

@app.post('/call')
async def call(request:Request):
    authorize(request)
    if int(request.headers.get('Content-Length','0'))>200000:raise HTTPException(413,'Requête trop longue.')
    payload=await request.json()
    try:
        u=account.identity(payload.get('native'))
        return await asyncio.to_thread(run_command,u,payload.get('args',{}))
    except ValueError as e:return {'success':False,'error':str(e)}
    except Exception:
        logging.getLogger('kchat.tools').exception('Private tool execution failed')
        return {'success':False,'error':'Outil temporairement indisponible.'}

@app.post('/delete')
async def delete(request:Request):
    authorize(request);payload=await request.json();owner=payload.get('owner')
    with account.db() as c:
        if not c.execute('SELECT 1 FROM admin_deletions WHERE owner=?',(owner,)).fetchone():raise HTTPException(409,'Suppression du compte non engagée.')
    try:await agent_jobs.cancel_owner(owner)
    except ValueError as e:raise HTTPException(409,str(e))
    def cleanup():
        with owner_lock(owner):
            with catalog_lock:scopes=[scope for scope in boxes if scope==owner or scope.startswith(owner+':')]
            for scope in scopes:stop(scope)
            stop(owner)
    await asyncio.to_thread(cleanup)
    return {'deleted':True}


@app.post('/agents/delegate')
async def delegate(request:Request):
    authorize(request)
    if int(request.headers.get('Content-Length','0'))>40000:raise HTTPException(413,'Demande trop longue.')
    payload=await request.json()
    try:return await agent_jobs.delegate(payload.get('args',{}),payload.get('native'))
    except ValueError as e:return {'success':False,'error':str(e)}
    except Exception:
        logging.getLogger('kchat.jobs').exception('Delegation failed')
        return {'success':False,'error':'Délégation indisponible. Vérifie son résultat avant de la relancer.'}
