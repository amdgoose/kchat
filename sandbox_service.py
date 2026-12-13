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
from fastapi.responses import JSONResponse
from fastapi.responses import Response
import account_tools as account
import server_access
import personal_tools as personal
import agent_jobs
import document_agent
import application_agent
import runtime_state
import runtime_checkpoint
import native_capabilities
import rea_update
import socketserver
from public_proxy import Server, Handler, public_addresses

ROOT = account.DATA / 'sandboxes'
IMAGE = 'kchat-private-tools:rea-v2'
UPDATER = rea_update.Updater(account.DATA, Path(__file__).resolve().parent)
MAX_BOXES = 6
boxes = {}
locks = {}
catalog_lock = threading.RLock()
KEY = account.DATA / 'tools-bridge.key'


class NativeRPC(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            raw = self.rfile.readline(2_100_000)
            if len(raw) > 2_000_000:
                raise ValueError('Appel natif trop volumineux.')
            payload = json.loads(raw)
            native = self.server.box.get('native')
            u = account.identity(native)
            if u['id'] != self.server.owner:
                raise ValueError('Identité du runtime invalide.')
            name = payload['name']
            args = payload.get('args', {})
            if name == '_dns_resolve':
                with account.db() as db:
                    personal.active(db, u['id'])
                host = args.get('host')
                if not isinstance(host, str) or not 1 <= len(host) <= 253:
                    raise ValueError('Nom DNS invalide.')
                result = {'addresses': list(dict.fromkeys(addr[4][0] for addr in public_addresses(host, 443)))}
                self.wfile.write(json.dumps(result).encode() + b'\n')
                return
            if name == '_model_chat':
                for item in native_capabilities.inference(native, args):
                    self.wfile.write(json.dumps(item, ensure_ascii=False).encode() + b'\n')
                    self.wfile.flush()
                return
            result = (
                run_rea(u, native, args) if name == 'kchat_rea' else native_capabilities.dispatch(name, args, native)
            )
            self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b'\n')
        except Exception as error:
            try:
                self.wfile.write(json.dumps({'error': str(error)[:600]}).encode() + b'\n')
            except OSError:
                pass


class NativeServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def authorize(request):
    if request.client.host != '127.0.0.1' or not secrets.compare_digest(
        request.headers.get('X-KChat-Tools', ''), KEY.read_text().strip()
    ):
        raise HTTPException(403, 'Accès refusé.')


def owner_lock(owner):
    with catalog_lock:
        return locks.setdefault(owner, threading.RLock())


def docker(args, **kwargs):
    return subprocess.run(['docker', *args], check=True, capture_output=True, **kwargs)


def stop(owner):
    with catalog_lock:
        box = boxes.pop(owner, None)
        name = 'kchat-box-' + hashlib.sha256(owner.encode()).hexdigest()[:24]
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=20)
        if box:
            box['proxy'].shutdown()
            box['proxy'].server_close()
            box['rpc'].shutdown()
            box['rpc'].server_close()
        path = ROOT / hashlib.sha256(owner.encode()).hexdigest()[:24]
        if path.is_symlink() or path.resolve().parent != ROOT.resolve():
            raise ValueError('Invalid sandbox path')
        if path.exists():
            shutil.rmtree(path)


def ensure(owner):
    with catalog_lock:
        active_image = rea_update.descriptor(account.DATA)['image']
        if owner in boxes:
            box = boxes[owner]
            if (
                ':' not in owner
                and box.get('image', IMAGE) != active_image
                and not box.get('active_calls', 0)
                and time.time() - box['used'] > 2
            ):
                try:
                    activity = (
                        worker_call(box, {'kind': 'native_activity'}, timeout=25)
                        if box.get('native_initialized')
                        else {'running': False}
                    )
                except Exception:
                    return box
                if not activity.get('running') and not activity.get('error'):
                    # Persist the workspace before replacing an idle container.
                    # A quota or snapshot failure keeps the old container alive.
                    try:
                        if ':' not in owner:
                            runtime_state.save(owner, worker_call(box, {'kind': 'state_export'}))
                    except Exception:
                        return box
                    stop(owner)
                else:
                    return box
            else:
                return box
        if len(boxes) >= MAX_BOXES:
            raise ValueError('Tous les espaces de travail sont occupés. Réessaie dans quelques minutes.')
        name = 'kchat-box-' + hashlib.sha256(owner.encode()).hexdigest()[:24]
        path = ROOT / hashlib.sha256(owner.encode()).hexdigest()[:24]
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        sock = path / 'egress.sock'
        sock.unlink(missing_ok=True)
        proxy = Server(str(sock), Handler)
        sock.chmod(0o600)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        rpc_socket = path / 'tools.sock'
        rpc_socket.unlink(missing_ok=True)
        box = {
            'name': name,
            'proxy': proxy,
            'used': time.time(),
            'native': None,
            'state_loaded': False,
            'native_used': False,
            'image': active_image,
            'active_calls': 0,
        }
        rpc = NativeServer(str(rpc_socket), NativeRPC)
        rpc_socket.chmod(0o600)
        rpc.owner = owner.split(':', 1)[0]
        rpc.box = box
        box['rpc'] = rpc
        threading.Thread(target=rpc.serve_forever, daemon=True).start()
        try:
            docker(
                [
                    'run',
                    '-d',
                    '--name',
                    name,
                    '--label',
                    'kchat.private-tools=1',
                    '--network',
                    'none',
                    '--read-only',
                    '--init',
                    '--dns',
                    '127.0.0.1',
                    '--sysctl',
                    'net.ipv4.ip_unprivileged_port_start=0',
                    '--user',
                    str(os.getuid()) + ':' + str(os.getgid()),
                    '--cap-drop=ALL',
                    '--security-opt=no-new-privileges',
                    '--pids-limit',
                    '256',
                    '--memory',
                    '6144m',
                    '--cpus',
                    '2',
                    '--log-driver',
                    'none',
                    '--tmpfs',
                    '/tmp:rw,nosuid,nodev,size=512m,mode=1777',
                    '--tmpfs',
                    '/workspace:rw,exec,nosuid,nodev,size=1536m,mode=1777',
                    '--mount',
                    'type=bind,source=/home/arnaud/.hermes/hermes-agent/skills,target=/opt/hermes-skills/bundled,readonly',
                    '--mount',
                    'type=bind,source=/home/arnaud/.hermes/hermes-agent/optional-skills,target=/opt/hermes-skills/optional,readonly',
                    '--mount',
                    'type=bind,source=/home/arnaud/HERMES/tools/craft-pilot,target=/opt/craft,readonly',
                    '--mount',
                    'type=bind,source=/home/arnaud/HERMES/tools/kchat/sandbox/worker_parity.py,target=/opt/worker_parity.py,readonly',
                    '--mount',
                    'type=bind,source=' + str(path) + ',target=/proxy,readonly',
                    active_image,
                ],
                timeout=40,
            )
            boxes[owner] = box
            for attempt in range(40):
                try:
                    docker(
                        [
                            'exec',
                            name,
                            'python',
                            '-c',
                            'import socket;s=socket.create_connection(("127.0.0.1",8765),1);s.close()',
                        ],
                        timeout=3,
                    )
                    break
                except Exception:
                    time.sleep(0.1)
            else:
                raise ValueError('L’espace isolé ne démarre pas.')
            data = runtime_state.restore(owner.split(':', 1)[0], child=':' in owner)
            if data:
                restored = worker_call(box, {'kind': 'state_import', 'data': data})
                if restored.get('error'):
                    raise ValueError('État privé impossible à restaurer : ' + restored['error'])
            box['state_loaded'] = True
            return box
        except Exception:
            rpc.shutdown()
            rpc.server_close()
            proxy.shutdown()
            proxy.server_close()
            stop(owner)
            raise


def worker_call(box, args, timeout=330):
    with catalog_lock:
        box['active_calls'] = box.get('active_calls', 0) + 1
    try:
        result = docker(
            ['exec', '-i', box['name'], 'python', '-I', '-S', '/opt/worker.py', 'call'],
            input=json.dumps(args).encode(),
            timeout=timeout,
        )
    finally:
        with catalog_lock:
            box['active_calls'] -= 1
    if len(result.stdout) > (270 if args.get('kind') in ('state_export', 'native_file') else 65) * 1024 * 1024:
        raise ValueError('Résultat trop volumineux.')
    return json.loads(result.stdout)


def run_native(u, native, kind, args):
    if kind == 'browser':
        import site_workflow

        hint = site_workflow.browser_hint(u, args.get('url'))
        if hint:
            return hint
    scope = u['id'] + ':' + u['_agent_run']['id'] if u.get('_agent_run') else u['id']
    with owner_lock(scope):
        with account.db() as db:
            personal.active(db, u['id'])
        box = ensure(scope)
        box['native'] = native
        box['used'] = time.time()
        if not box['state_loaded']:
            data = runtime_state.restore(u['id'], child=bool(u.get('_agent_run')))
            if data:
                restored = worker_call(box, {'kind': 'state_import', 'data': data})
                if restored.get('error'):
                    raise ValueError('Restauration du profil privé impossible : ' + restored['error'])
            box['state_loaded'] = True
        box['native_used'] = True
        if not box.get('native_initialized') and kind in ('native', 'native_catalog', 'execute'):
            initialized = worker_call(box, {'kind': 'native_init'})
            if initialized.get('error'):
                raise ValueError('Initialisation Hermes impossible : ' + initialized['error'])
            box['native_initialized'] = True
    # Do not hold the owner lock while execute_code awaits a nested RPC.
    if kind == 'browser':
        with account.db() as db:
            row = db.execute('SELECT state FROM personal_browser WHERE owner=?', (u['id'],)).fetchone()
        if row:
            args = {**args, 'storage': json.loads(row[0])}
    result = worker_call(box, {'kind': kind, **args})
    if 'storage' in result:
        state = json.dumps(result.pop('storage'))
        if len(state) > 5 * 1024 * 1024:
            raise ValueError('État du navigateur trop volumineux.')
        if not u.get('_agent_run'):
            with account.db() as db:
                personal.active(db, u['id'])
                db.execute('INSERT OR REPLACE INTO personal_browser VALUES (?,?)', (u['id'], state))
    if (
        (
            kind in ('native', 'native_original', 'native_catalog', 'native_tick', 'execute', 'file', 'rea')
            or (kind == 'browser' and result.get('downloaded'))
        )
        and not u.get('_agent_run')
        and runtime_checkpoint.needed(kind, args, result)
    ):
        try:
            with owner_lock(scope):
                runtime_state.save(u['id'], worker_call(box, {'kind': 'state_export'}))
        except ValueError as error:
            if isinstance(result, dict):
                result['persistence_warning'] = str(error)
                result['instruction'] = (
                    'L’action a déjà été exécutée ; ne la relance pas. Le profil privé n’a pas pu être sauvegardé : libère de l’espace avant le prochain redémarrage.'
                )
    box['used'] = time.time()
    return result


def native_file_bytes(u, native, path):
    if not str(path).startswith(('/workspace/', '/tmp/')):
        raise ValueError('Fichier hors du runtime privé.')
    result = run_native(u, native, 'native_file', {'path': path})
    if result.get('error'):
        raise ValueError(result['error'])
    return base64.b64decode(result['data'], validate=True)


def run_command(u, args):
    if args.get('kind') == 'browser':
        import site_workflow

        hint = site_workflow.browser_hint(u, args.get('url'))
        if hint:
            return hint
    if args.get('kind') == 'file':
        from workspace_arguments import normalize

        args = normalize(args)
    owner = u['id']
    kind = args.get('kind')
    scope = owner + ':' + u['_agent_run']['id'] if u.get('_agent_run') else owner
    if kind not in ('browser', 'file', 'execute'):
        raise ValueError('Outil inconnu.')
    # Reject any model-controlled broker/internal fields before forwarding.
    allowed = {
        'browser': {'action', 'url', 'ref', 'text', 'key', 'pixels', 'path'},
        'file': {'action', 'path', 'text', 'file', 'offset'},
        'execute': {'language', 'code', 'timeout'},
    }
    a = {k: v for k, v in args.items() if k in allowed[kind]}
    a['kind'] = kind
    if kind == 'execute' and u.get('_native'):
        return run_native(u, u['_native'], 'execute', {k: v for k, v in a.items() if k != 'kind'})
    with owner_lock(owner):
        with account.db() as c:
            personal.active(c, owner)
            r = c.execute('SELECT state FROM personal_browser WHERE owner=?', (owner,)).fetchone()
        if kind == 'browser' and r:
            a['storage'] = json.loads(r[0])
        if kind == 'file' and a.get('action') == 'import':
            if isinstance(a.get('file'), str) and a['file'].startswith('site:'):
                import site_workflow

                f = site_workflow.published_source(u, a['file'])
            else:
                f = account.file_for(u, a.get('file'))
            data = f['path'].read_bytes()
            if len(data) > 200_000_000:
                raise ValueError('Import limité à 200 Mo.')
            a['data'] = base64.b64encode(data).decode()
            a['path'] = a.get('path') or f['name']
        box = ensure(scope)
        box['used'] = time.time()
        box['native'] = u.get('_native') or box.get('native')
        try:
            result = docker(
                ['exec', '-i', box['name'], 'python', '-I', '-S', '/opt/worker.py', 'call'],
                input=json.dumps(a).encode(),
                timeout=125,
            )
            if len(result.stdout) > (
                270_000_000 if kind == 'file' and a.get('action') == 'export' else 30 * 1024 * 1024
            ):
                raise ValueError('Résultat trop volumineux.')
            result = json.loads(result.stdout)
        except Exception:
            stop(scope)
            raise ValueError(
                'L’espace de travail a été interrompu. Les documents déjà exportés sont conservés ; les fichiers temporaires doivent être recréés.'
            )
        box['used'] = time.time()
        if 'storage' in result:
            state = json.dumps(result.pop('storage'))
            if len(state) > 5 * 1024 * 1024:
                raise ValueError('État du navigateur trop volumineux ; ferme le navigateur.')
            if not u.get('_agent_run'):
                with account.db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    personal.active(c, owner)
                    c.execute('INSERT OR REPLACE INTO personal_browser VALUES (?,?)', (owner, state))
        if kind == 'file' and a.get('action') == 'export' and 'data' in result:
            return export(u, result)
        if (
            (kind == 'file' or (kind == 'browser' and result.get('downloaded')))
            and not u.get('_agent_run')
            and runtime_checkpoint.needed(kind, a, result)
        ):
            runtime_state.save(owner, worker_call(box, {'kind': 'state_export'}))
        return result


def export(u, result):
    data = base64.b64decode(result['data'], validate=True)
    if len(data) > 200_000_000:
        raise ValueError('Export limité à 200 Mo.')
    fid = secrets.token_hex(24)
    name = Path(result['name']).name[:150]
    mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    # A model cannot evade the document/task boundary by generating a PDF with Python.
    import turn_policy

    turn_policy.guard_delivery_file(u, {'mime': mime})
    template_check = None
    if name.lower().endswith('.pptx'):
        import powerpoint_templates

        template_check = powerpoint_templates.validate_delivery(u['id'], u['session'], data)
    path = account.DATA / 'files' / fid
    try:
        path.write_bytes(data)
        path.chmod(0o600)
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE')
            personal.active(c, u['id'])
            if account.occupied(c, u['id']) + len(data) > account.LIMIT:
                raise ValueError('Limite de stockage de 500 Mo atteinte.')
            c.execute('INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, u['id'], name, mime, len(data), time.time()))
            c.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)', (fid, u['id'], u['session'], time.time()))
        response = {
            'attachment_id': fid,
            'name': name,
            'mime': mime,
            'instruction': 'Fichier joint automatiquement au chat et disponible pour kchat_send_message.',
        }
        if template_check:
            response['powerpoint_template'] = template_check
        return response
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def maintenance(stop_event):
    last_native = 0
    while not stop_event.wait(3):
        try:
            personal.dispatch_once()
        except Exception:
            pass  # Reminder state remains durable; never replay a delivery marked in-flight.
        if time.time() - last_native > 60:
            last_native = time.time()
            with account.db() as db:
                native_jobs = [dict(row) for row in db.execute('SELECT owner,native FROM account_native_cron')]
            for job in native_jobs:
                try:
                    u = account.identity(job['native'])
                    if u['id'] == job['owner']:
                        run_native(u, job['native'], 'native_tick', {})
                except Exception:
                    logging.getLogger('kchat.hermes').warning('Private native scheduler could not tick')
            with catalog_lock:
                active_boxes = list(boxes.items())
            for scope, box in active_boxes:
                if ':' in scope or not box.get('native_initialized'):
                    continue
                try:
                    activity = worker_call(box, {'kind': 'native_activity'}, timeout=20)
                    if activity.get('running'):
                        box['used'] = time.time()
                    with owner_lock(scope):
                        runtime_state.save(scope, worker_call(box, {'kind': 'state_export'}))
                except Exception:
                    logging.getLogger('kchat.hermes').warning('Private runtime periodic save unavailable')
        with catalog_lock:
            expired = [owner for owner, b in boxes.items() if time.time() - b['used'] > 1800]
        for owner in expired:
            lock = owner_lock(owner)
            if lock.acquire(blocking=False):
                try:
                    with catalog_lock:
                        box = boxes.get(owner)
                    if box and time.time() - box['used'] > 1800:
                        stop(owner)
                finally:
                    lock.release()


@asynccontextmanager
async def lifespan(app):
    personal.init()
    agent_jobs.init()
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    document_agent.init()
    document_agent.recover()
    application_agent.init()
    application_agent.recover()
    runtime_state.init()
    import video_sequences

    video_sequences.recover()
    # Only remove containers explicitly labelled as owned by this service.
    old = docker(['ps', '-aq', '--filter', 'label=kchat.private-tools=1'], timeout=15).stdout.decode().split()
    if old:
        docker(['rm', '-f', *old], timeout=30)
    with account.db() as c:
        c.execute(
            "UPDATE personal_reminders SET state='uncertain',last_result='Service interrompu pendant l’envoi ; pas de renvoi automatique.' WHERE state='delivering'"
        )
    done = threading.Event()
    thread = threading.Thread(target=maintenance, args=(done,), daemon=True)
    thread.start()
    video_thread = threading.Thread(target=video_sequences.worker, args=(done,), daemon=True)
    video_thread.start()
    agent_jobs.stopping = False
    planner = asyncio.create_task(agent_jobs.scheduler())
    import native_autorepair

    native_planner = asyncio.create_task(native_autorepair.scheduler(account.DATA))
    yield
    agent_jobs.stopping = True
    with account.db() as c:
        owners = [
            r[0]
            for r in c.execute(
                "SELECT DISTINCT owner FROM agent_runs WHERE state IN ('starting','running','cancel_requested','stopping')"
            )
        ]
    for owner in owners:
        try:
            await agent_jobs.cancel_owner(owner, cancel_schedules=False)
        except Exception:
            logging.getLogger('kchat.tools').warning('Work still stopping on shutdown')
    planner.cancel()
    native_planner.cancel()
    try:
        await planner
    except asyncio.CancelledError:
        pass
    try:
        await native_planner
    except asyncio.CancelledError:
        pass
    done.set()
    thread.join(timeout=95)
    video_thread.join(timeout=20)
    for owner in list(boxes):
        stop(owner)


app = FastAPI(docs_url=None, openapi_url=None, lifespan=lifespan)


@app.get('/health')
def health():
    return {'ok': True}


@app.post('/videos/sequence')
async def video_sequence(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 100000:
        raise HTTPException(413, 'Requête trop longue.')
    payload = await request.json()
    import video_sequences

    try:
        return await asyncio.to_thread(video_sequences.tool, payload.get('args', {}), payload.get('native'))
    except ValueError as error:
        return {'success': False, 'error': str(error)}


@app.post('/call')
async def call(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 200000:
        raise HTTPException(413, 'Requête trop longue.')
    payload = await request.json()
    try:
        u = account.identity(payload.get('native'))
        u['_native'] = payload.get('native')
        return await asyncio.to_thread(run_command, u, payload.get('args', {}))
    except ValueError as e:
        return {'success': False, 'error': str(e)}
    except Exception:
        logging.getLogger('kchat.tools').exception('Private tool execution failed')
        return {'success': False, 'error': 'Outil temporairement indisponible.'}


def run_rea(u, native, args):
    if not isinstance(args, dict):
        raise ValueError('Arguments REA invalides.')
    u = {**u, '_native': native}
    allowed = {'action', 'query', 'tool', 'target', 'parameters'}
    forwarded = {key: value for key, value in args.items() if key in allowed}
    if not forwarded.get('tool') and isinstance(args.get('name'), str):
        forwarded['tool'] = args['name']
    if (
        args.get('action') == 'describe'
        and not forwarded.get('tool')
        and isinstance(args.get('names'), list)
        and args['names']
    ):
        forwarded['tool'] = args['names'][0]
    if args.get('action') in ('call', 'describe') and not forwarded.get('tool'):
        raise ValueError(
            'Paramètre tool manquant. Pour commencer avec ce binaire, appelle kchat_rea avec {"action":"call","tool":"binary_overview","file":"'
            + str(args.get('file', 'ID_DU_FICHIER'))
            + '","parameters":{}}. Ne relance pas catalog : le nom de l’opération doit être dans tool.'
        )
    if args.get('action') == 'call':
        params = args.get('parameters', {})
        if not isinstance(params, dict):
            raise ValueError('parameters doit être un objet JSON.')
        # The generic Hermes bridge has untyped args. Accept the same static
        # operation fields flat or under parameters, while identity and all
        # target paths remain broker-owned and excluded from this set.
        fields = {
            'procedure',
            'pattern',
            'address',
            'document',
            'length',
            'direction',
            'mode',
            'case_sensitive',
            'mask',
            'start',
            'end',
            'limit',
            'cursor',
            'type',
            'detail',
            'integrity_policy',
            'source_paths',
            'type_names',
            'glue_paths',
            'candidate_paths',
            'source',
            'view',
            'application',
            'seed',
            'native_observations',
            'max_semantic_nodes',
            'max_semantic_nodes_per_file',
            'max_heap_mb',
            'analysis_timeout_ms',
        }
        if args.get('tool'):
            fields.add('name')
        params = {**{key: value for key, value in args.items() if key in fields}, **params}
        if params.get('regex') is False:
            params = {key: value for key, value in params.items() if key != 'regex'}
        forwarded['parameters'] = params
    if args.get('action') == 'call' and not args.get('file') and not args.get('target'):
        import rea_mode

        with account.db() as db:
            last = db.execute(
                "SELECT files FROM messages WHERE session=? AND role='user' AND files!='[]' ORDER BY id DESC LIMIT 1",
                (u['session'],),
            ).fetchone()
        if last:
            candidates = [
                f['id']
                for f in json.loads(last['files'])
                if isinstance(f, dict) and f.get('mime') == rea_mode.BINARY_MIME
            ]
            if len(candidates) == 1:
                args = {**args, 'file': candidates[0]}
    if args.get('action') == 'call' and not args.get('file') and not args.get('target'):
        raise ValueError(
            'Cible manquante : fournis file=identifiant de pièce jointe ou target=/workspace/chemin dans les mêmes args que action=call et tool. Exemple : {"action":"call","tool":"binary_overview","file":"ID","parameters":{}}.'
        )
    if args.get('file') and args.get('action') == 'call':
        f = account.file_for(u, args['file'])
        name = Path(f['name'].replace('\\', '/')).name
        path = 'rea-inputs/' + f['id'] + '/' + name
        imported = run_command(u, {'kind': 'file', 'action': 'import', 'file': f['id'], 'path': path})
        if imported.get('error'):
            raise ValueError(imported['error'])
        forwarded['target'] = '/workspace/' + path
    return run_native(u, native, 'rea', forwarded)


@app.post('/rea/update')
async def update_rea(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 3000:
        raise HTTPException(413, 'Commande trop longue.')
    payload = await request.json()
    if not isinstance(payload, dict) or set(payload) - {'native', 'action', 'job'}:
        raise HTTPException(422, 'Commande de mise à jour invalide.')
    try:
        u = account.identity(payload.get('native'))
    except ValueError:
        raise HTTPException(403, 'Compte KChat requis.')
    if not rea_update.allowed(account.DATA, u):
        raise HTTPException(403, 'Mise à jour REA réservée au compte administrateur autorisé.')
    action = payload.get('action', 'start')
    if action == 'status':
        return await asyncio.to_thread(UPDATER.status, payload.get('job'))
    if action not in ('start', 'check'):
        raise HTTPException(422, 'Action de mise à jour inconnue.')
    try:
        return UPDATER.start(u['id'], check_only=action == 'check')
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post('/rea/call')
async def rea_call(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 50000:
        raise HTTPException(413, 'Requête REA trop longue.')
    payload = await request.json()
    try:
        u = account.identity(payload.get('native'))
        return await asyncio.to_thread(run_rea, u, payload['native'], payload.get('args', {}))
    except (ValueError, TimeoutError) as error:
        return {'success': False, 'error': str(error)[:1000]}
    except Exception:
        logging.getLogger('kchat.rea').exception('REA request failed')
        return {
            'success': False,
            'error': 'Analyse REA interrompue ou indisponible. Ne prétends pas avoir analysé la cible.',
        }


@app.post('/images/find')
async def find_web_image(request: Request):
    authorize(request)
    payload = await request.json()
    try:
        import web_image_lookup

        return await asyncio.to_thread(web_image_lookup.lookup, payload.get('native'))
    except ValueError as error:
        return {'success': False, 'error': str(error)}
    except Exception:
        logging.getLogger('kchat.images').exception('Verified web image lookup failed')
        return {
            'success': False,
            'error': 'La recherche sur le site demandé n’a pas abouti. Aucune image de substitution n’a été jointe.',
        }


@app.post('/powerpoint-templates/preview')
async def powerpoint_template_preview(request: Request, name: str, filename: str):
    authorize(request)
    import powerpoint_templates
    from types import SimpleNamespace

    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > powerpoint_templates.MAX_BYTES:
            raise HTTPException(413, 'Modèle trop volumineux.')
    try:
        name, _ = powerpoint_templates.name_value(name)
        metadata, _ = powerpoint_templates.inspect(bytes(data), filename)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    host = SimpleNamespace(DATA=account.DATA, log=logging.getLogger('kchat.powerpoint-templates'))
    png = await asyncio.to_thread(
        powerpoint_templates.preview_local, host, bytes(data), metadata['format'], metadata, name
    )
    return Response(content=png, media_type='image/png') if png else Response(status_code=204)


@app.post('/documents/create')
async def create_document(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 250000:
        raise HTTPException(413, 'Contenu Documents trop long.')
    payload = await request.json()
    try:
        return await document_agent.create(payload.get('args', {}), payload.get('native'))
    except ValueError as error:
        return {
            'success': False,
            'error': str(error),
            'instruction': 'Aucun PDF validé n’a été livré. Ne substitue aucun ancien fichier.',
        }
    except Exception:
        logging.getLogger('kchat.documents').exception('Document creation failed')
        return {'success': False, 'error': 'Documents est temporairement indisponible. Aucun fichier n’a été livré.'}


@app.post('/sites/check')
async def check_published_site(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 4000:
        raise HTTPException(413, 'Demande trop longue.')
    payload = await request.json()
    try:
        import site_runtime

        return await asyncio.to_thread(site_runtime.check, payload.get('args', {}), payload.get('native'), image=IMAGE)
    except ValueError as error:
        return {'available': False, 'error': str(error), 'functional_tested': False}


@app.post('/applications/create')
async def create_application(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 20000:
        raise HTTPException(413, 'Demande trop longue.')
    payload = await request.json()
    try:
        return await application_agent.create(payload.get('args', {}), payload.get('native'))
    except ValueError as error:
        return {'success': False, 'error': str(error)}
    except Exception:
        logging.getLogger('kchat.applications').exception('Application creation failed')
        return {
            'success': False,
            'error': 'La création de l’application n’a pas abouti. Aucun ancien binaire n’a été livré.',
        }


@app.post('/native/projects')
async def native_project(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 8 * 1024 * 1024:
        raise HTTPException(413, 'Révision native trop volumineuse.')
    payload = await request.json()
    import native_windows_chat

    try:
        return await asyncio.to_thread(native_windows_chat.tool, payload.get('args', {}), payload.get('native'))
    except (ValueError, LookupError) as error:
        return {'success': False, 'error': str(error)}


@app.post('/hermes/call')
async def hermes_call(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 250000:
        raise HTTPException(413, 'Appel Hermes trop long.')
    payload = await request.json()
    try:
        u = account.identity(payload.get('native'))
        action = payload.get('action', 'call')
        if action in ('search', 'catalog', 'describe'):
            import native_catalog

            native_catalog.parameters(payload)
            result = await asyncio.to_thread(run_native, u, payload['native'], 'native_catalog', {'query': ''})
            return native_catalog.view(result, payload)
        if action != 'call':
            raise ValueError('Action Hermes inconnue.')
        name = payload.get('name', '')
        if not isinstance(name, str) or name.startswith('_'):
            raise ValueError('Nom d’outil Hermes invalide.')
        if name == 'kchat_rea':
            return await asyncio.to_thread(run_rea, u, payload['native'], payload.get('args', {}))
        if name == 'kchat_native_project':
            import native_windows_chat

            return await asyncio.to_thread(native_windows_chat.tool, payload.get('args', {}), payload['native'])
        return await asyncio.to_thread(native_capabilities.dispatch, name, payload.get('args', {}), payload['native'])
    except ValueError as error:
        return {'success': False, 'error': str(error)}
    except Exception:
        logging.getLogger('kchat.hermes').exception('Native account tool failed')
        return {
            'success': False,
            'error': 'L’outil Hermes n’a pas abouti. Aucun résultat ni livraison ne doit être inventé.',
        }


@app.post('/delete')
async def delete(request: Request):
    authorize(request)
    payload = await request.json()
    owner = payload.get('owner')
    with account.db() as c:
        if not c.execute('SELECT 1 FROM admin_deletions WHERE owner=?', (owner,)).fetchone():
            raise HTTPException(409, 'Suppression du compte non engagée.')
        c.execute(
            "UPDATE document_jobs SET state='cancel_requested',updated=? WHERE owner=? AND state='running'",
            (time.time(), owner),
        )
        c.execute(
            "UPDATE application_jobs SET state='cancel_requested',updated=? WHERE owner=? AND state='running'",
            (time.time(), owner),
        )
    try:
        await agent_jobs.cancel_owner(owner)
    except ValueError as e:
        raise HTTPException(409, str(e))
    import video_sequences

    try:
        await asyncio.to_thread(video_sequences.delete_owner, owner)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error

    def cleanup():
        with owner_lock(owner):
            with catalog_lock:
                scopes = [scope for scope in boxes if scope == owner or scope.startswith(owner + ':')]
            for scope in scopes:
                stop(scope)
            stop(owner)

    await asyncio.to_thread(cleanup)
    from native_windows import Store

    await asyncio.to_thread(Store(account.DATA).delete_owner, owner)
    return {'deleted': True}


# ─── Host tools (accès système contrôlé depuis le sandbox) ───
ALLOWED_HOST_COMMANDS = {
    'rocm-smi': {'desc': 'Status des GPU AMD', 'args_re': None, 'timeout': 10},
    'rocm-smi-detail': {'desc': 'Status détaillé GPU', 'args_re': None, 'timeout': 10},
    'pip-list': {'desc': 'Paquets pip installés', 'args_re': None, 'timeout': 10},
    'pip-show': {'desc': 'Infos paquet pip', 'args_re': r'^[A-Za-z0-9_\-]+$', 'timeout': 5},
    'system-info': {'desc': 'Infos OS/CPU/RAM', 'args_re': None, 'timeout': 5},
    'processes': {'desc': 'Top processus RAM', 'args_re': None, 'timeout': 10},
    'disk-info': {'desc': 'Usage disque', 'args_re': None, 'timeout': 10},
}


def _run_host_command(cmd_name, raw_args):
    import platform, os, re

    if not isinstance(cmd_name, str) or cmd_name not in ALLOWED_HOST_COMMANDS:
        return {'ok': False, 'success': False, 'error': 'Commande non autorisée.'}
    if not isinstance(raw_args, str) or len(raw_args) > 100:
        return {'ok': False, 'success': False, 'error': 'Arguments invalides.'}
    if cmd_name == 'pip-show':
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', raw_args):
            return {'ok': False, 'success': False, 'error': 'Indique un seul nom de paquet.'}
    elif raw_args:
        return {
            'ok': False,
            'success': False,
            'error': 'Ce diagnostic utilise des paramètres fixes en lecture seule. Omettre args.',
        }
    timeout = ALLOWED_HOST_COMMANDS.get(cmd_name, {}).get('timeout', 30)
    try:
        if cmd_name == 'system-info':
            info = {
                'os': platform.platform(),
                'python': platform.python_version(),
                'hostname': platform.node(),
                'kernel': platform.release(),
                'cpu_model': platform.processor() or 'unknown',
                'cpus': os.cpu_count(),
            }
            try:
                with open('/proc/meminfo') as f:
                    mem = dict(line.split(':') for line in f)
                info['ram_total_gb'] = round(int(mem['MemTotal'].strip().split()[0]) / 1024 / 1024, 1)
            except Exception:
                info['ram_total_gb'] = 'unknown'
            try:
                st = os.statvfs('/home')
                info['disk_total_gb'] = round(st.f_blocks * st.f_bsize / 1e9, 1)
                info['disk_free_gb'] = round(st.f_bavail * st.f_bsize / 1e9, 1)
            except Exception:
                info['disk_total_gb'] = 'unknown'
            return {'ok': True, 'info': info}
        elif cmd_name == 'pip-show':
            r = subprocess.run(
                ['/home/arnaud/HERMES/.venv/bin/python', '-m', 'pip', 'show', raw_args],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode != 0:
                return {'ok': False, 'error': r.stderr.strip() or 'Paquet non trouvé'}
            return {'ok': True, 'info': r.stdout.strip()}
        elif cmd_name == 'pip-list':
            r = subprocess.run(
                ['/home/arnaud/HERMES/.venv/bin/python', '-m', 'pip', 'list'],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if r.returncode != 0:
                return {'ok': False, 'error': r.stderr.strip()}
            out = r.stdout.strip()
            return {'ok': True, 'output': out[:200000]}
        elif cmd_name == 'rocm-smi':
            r = subprocess.run(['/opt/rocm/bin/rocm-smi'], capture_output=True, text=True, timeout=timeout)
            out = r.stdout
            if r.stderr and r.returncode != 0:
                out += '\n' + r.stderr
            if r.returncode != 0:
                return {'ok': False, 'error': out.strip()}
            return {'ok': True, 'output': out.strip()}
        elif cmd_name == 'rocm-smi-detail':
            r = subprocess.run(
                [
                    '/opt/rocm/bin/rocm-smi',
                    '--showproductname',
                    '--showuse',
                    '--showmeminfo',
                    'vram',
                    '--showtemp',
                    '--showpower',
                    '--json',
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            out = r.stdout + r.stderr
            if r.returncode != 0:
                return {'ok': False, 'error': out.strip()}
            return {'ok': True, 'output': out.strip()[:200000]}
        elif cmd_name == 'processes':
            import time

            procs = []
            for pid_path in os.scandir('/proc'):
                if not pid_path.name.isdigit():
                    continue
                try:
                    with open(f'/proc/{pid_path.name}/status') as f:
                        status = f.read()
                    cmd, rss = '', 0
                    for line in status.splitlines():
                        if line.startswith('Name:'):
                            cmd = line.split(':', 1)[1].strip()
                        elif line.startswith('VmRSS:'):
                            rss = int(line.split()[1])
                    if rss > 50_000:
                        procs.append({'pid': pid_path.name, 'name': cmd, 'ram_mb': round(rss / 1024, 1)})
                except (PermissionError, FileNotFoundError, ProcessLookupError, ValueError):
                    pass
            procs.sort(key=lambda p: p['ram_mb'], reverse=True)
            return {'ok': True, 'processes': procs[:50]}
        elif cmd_name == 'disk-info':
            r = subprocess.run(
                ['/usr/bin/df', '-Ph', '/home', '/srv', '/tmp'], capture_output=True, text=True, timeout=10
            )
            disks = []
            for line in r.stdout.strip().split('\n')[1:]:
                parts = line.split()
                if len(parts) >= 6:
                    disks.append(
                        {
                            'fs': parts[0],
                            'size': parts[1],
                            'used': parts[2],
                            'avail': parts[3],
                            'use%': parts[4],
                            'mount': parts[5],
                        }
                    )
            return {'ok': True, 'disks': disks}
        else:
            return {'ok': False, 'error': 'Commande non supportée'}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': f'Timeout après {timeout}s'}
    except FileNotFoundError as e:
        return {'ok': False, 'error': f'Exécutable manquant: {e}'}
    except Exception as e:
        return {'ok': False, 'error': str(e)}


@app.post('/agents/delegate')
async def delegate(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 40000:
        raise HTTPException(413, 'Demande trop longue.')
    payload = await request.json()
    try:
        return await agent_jobs.delegate(payload.get('args', {}), payload.get('native'))
    except ValueError as e:
        return {'success': False, 'error': str(e)}
    except Exception:
        logging.getLogger('kchat.jobs').exception('Delegation failed')
        return {'success': False, 'error': 'Délégation indisponible. Vérifie son résultat avant de la relancer.'}


@app.post('/host')
async def host_tools(request: Request):
    """Endpoint host tools — accès système contrôlé depuis le sandbox."""
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > 5000:
        raise HTTPException(413, 'Requête trop longue.')
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(400, 'Demande invalide.')
    try:
        u = server_access.authorize(payload.get('native'))
    except ValueError as e:
        raise HTTPException(403, str(e))
    cmd_name = payload.get('command')
    raw_args = payload.get('args', '')
    if not cmd_name:
        return JSONResponse({'error': 'commande requise'}, status_code=400)
    if not isinstance(cmd_name, str) or cmd_name not in ALLOWED_HOST_COMMANDS:
        return JSONResponse({'error': f'Commande inconnue: {cmd_name}'}, status_code=400)
    result = await asyncio.to_thread(_run_host_command, cmd_name, raw_args)
    result['success'] = bool(result.get('ok'))
    result['source'] = 'server_host'
    logging.getLogger('kchat.host').info(
        'Host diagnostic owner=%s command=%s success=%s', u['id'], cmd_name, result['success']
    )
    # Tronquer output volumineux
    for k in ('output', 'info'):
        if k in result and isinstance(result[k], str) and len(result[k]) > 200_000:
            result[k] = result[k][:200_000] + '... (tronqué)'
    return JSONResponse(result)
