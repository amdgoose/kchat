"""Account-bound autonomous work using Hermes' durable /v1/runs API.

No native global cron store, administrator profile, caller-supplied model, owner or
session ID is exposed. Every execution has a persistent identity before admission.
"""

import asyncio
from datetime import datetime
import json
from pathlib import Path
import re
import secrets
import time
from zoneinfo import ZoneInfo
from croniter import croniter
import httpx
import account_tools as account
import personal_tools as personal

BASE = Path(__file__).resolve().parent
ACTIVE = ('starting', 'running', 'cancel_requested', 'stopping')
TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted', 'uncertain'}
NATIVE_TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted'}
live = {}
stopping = False


def init():
    with account.db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS agent_jobs(id TEXT PRIMARY KEY,owner TEXT,request_key TEXT,name TEXT,prompt TEXT,
          cron TEXT,timezone TEXT,due REAL,channel TEXT,recipient TEXT,documents TEXT,state TEXT,created REAL,
          last_run TEXT,last_result TEXT DEFAULT '',UNIQUE(owner,request_key));
        CREATE INDEX IF NOT EXISTS agent_jobs_due ON agent_jobs(state,due);
        CREATE TABLE IF NOT EXISTS agent_runs(id TEXT PRIMARY KEY,owner TEXT,kind TEXT,parent_session TEXT,job TEXT,
          native TEXT UNIQUE,request_key TEXT,goal TEXT,state TEXT,created REAL,finished REAL,
          upstream_run TEXT,request_body TEXT,result TEXT DEFAULT '',usage TEXT DEFAULT '{}',delivery TEXT DEFAULT '',
          UNIQUE(owner,parent_session,request_key));
        CREATE INDEX IF NOT EXISTS agent_runs_owner ON agent_runs(owner,state);
        ''')


def run_identity(c, native):
    r = c.execute('SELECT id,kind,state FROM agent_runs WHERE native=?', (native,)).fetchone()
    return dict(r) if r else None


def guard(u, tool, args):
    run = u.get('_agent_run')
    if not run:
        return
    with account.db() as c:
        r = c.execute('SELECT state FROM agent_runs WHERE id=? AND owner=?', (run['id'], u['id'])).fetchone()
    if not r or r[0] not in ('starting', 'running'):
        raise ValueError('Cette exécution est arrêtée.')
    if run['kind'] == 'native_repair':
        if tool != 'kchat_native_project':
            raise ValueError('Cette correction automatique utilise seulement kchat_native_project.')
        import native_autorepair

        native_autorepair.guard(u, args)
    if tool in ('khassoum_send', 'kchat_send_message', 'kchat_send_to_me', 'kchat_schedule', 'kchat_reminder'):
        raise ValueError(
            'Les agents de travail ne créent pas d’envois ou de programmations. Retourne ton résultat : le compte principal ou le planificateur assurera la livraison autorisée.'
        )
    if tool == 'khassoum_site' and args.get('action') == 'publish':
        raise ValueError(
            'Prépare les fichiers et retourne-les ; la publication appartient à la conversation principale.'
        )
    if tool == 'kchat_delegate' and run['kind'] == 'delegate':
        raise ValueError('Un sous-agent ne peut pas créer de sous-agents supplémentaires.')


def due_at(args, now=None):
    now = time.time() if now is None else now
    zone = str(args.get('timezone', 'Europe/Paris'))
    tz = ZoneInfo(zone)
    expression = str(args.get('cron', '')).strip()
    when = args.get('when')
    if bool(expression) == bool(when):
        raise ValueError('Fournis soit when (une fois), soit cron (récurrent), jamais les deux.')
    if expression:
        if len(expression) > 100 or len(expression.split()) != 5:
            raise ValueError('Cron doit comporter cinq champs : minute heure jour mois jour_de_semaine.')
        iterator = croniter(expression, datetime.fromtimestamp(now, tz))
        first = previous = iterator.get_next(datetime)
        for _ in range(100):
            following = iterator.get_next(datetime)
            if following.timestamp() - previous.timestamp() < 900:
                raise ValueError('Les tâches doivent être espacées d’au moins 15 minutes.')
            previous = following
        return first.timestamp(), expression, zone
    dt = datetime.fromisoformat(str(when).replace('Z', '+00:00'))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
        if datetime.fromtimestamp(dt.timestamp(), tz).replace(tzinfo=None) != dt.replace(tzinfo=None):
            raise ValueError('Cette heure locale n’existe pas ; précise une heure valide.')
    if not 30 <= dt.timestamp() - now <= 366 * 86400:
        raise ValueError('Date attendue entre 30 secondes et un an dans le futur.')
    return dt.timestamp(), '', zone


def destination(args, u):
    channel = args.get('channel', 'chat')
    recipient = str(args.get('recipient', '')).strip()
    if channel not in ('chat', 'email', 'whatsapp'):
        raise ValueError('Canal invalide.')
    if channel == 'chat' and recipient:
        raise ValueError('Pas de destinataire externe pour le canal chat.')
    if recipient:
        if channel == 'email':
            if not re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+', recipient) or len(recipient) > 254:
                raise ValueError('Une adresse email unique est requise.')
        elif channel == 'whatsapp':
            recipient = re.sub(r'[\s().-]', '', recipient)
            if recipient.startswith('00'):
                recipient = '+' + recipient[2:]
            if not re.fullmatch(r'\+[1-9]\d{7,14}', recipient):
                raise ValueError('Numéro WhatsApp international requis.')
    elif channel == 'whatsapp' and not u['phone']:
        raise ValueError('Renseigne ton téléphone dans Mon profil pour recevoir les résultats sur WhatsApp.')
    return channel, recipient


def show_job(r):
    return {
        **{
            k: r[k]
            for k in (
                'id',
                'name',
                'prompt',
                'cron',
                'timezone',
                'channel',
                'recipient',
                'state',
                'last_run',
                'last_result',
            )
        },
        'next_run': datetime.fromtimestamp(r['due'], ZoneInfo(r['timezone'])).isoformat()
        if r['due'] and r['state'] == 'active'
        else None,
    }


def schedule(args, native):
    return schedule_for_owner(account.identity(native), args)


def schedule_for_owner(u, args):
    guard(u, 'kchat_schedule', args)
    action = args.get('action', 'list')
    owner = u['id']
    with account.db() as c:
        c.execute('BEGIN IMMEDIATE')
        personal.active(c, owner)
        if action == 'list':
            return {
                'tasks': [
                    show_job(r)
                    for r in c.execute(
                        'SELECT * FROM agent_jobs WHERE owner=? ORDER BY created DESC LIMIT 100', (owner,)
                    )
                ]
            }
        if action == 'create':
            name = str(args.get('name', '')).strip()
            prompt = str(args.get('prompt', '')).strip()
            key = str(args.get('request_id', ''))
            if (
                not 1 <= len(name) <= 100
                or not 1 <= len(prompt) <= 12000
                or not re.fullmatch('[A-Za-z0-9_-]{8,80}', key)
            ):
                raise ValueError('Nom, demande et request_id valides requis.')
            channel, recipient = destination(args, u)
            documents = args.get('documents', [])
            if not isinstance(documents, list) or len(documents) > 30 or any(not isinstance(x, str) for x in documents):
                raise ValueError('Sélection de documents invalide.')
            for doc in documents:
                if not c.execute('SELECT 1 FROM library WHERE id=? AND owner=?', (doc, owner)).fetchone():
                    raise ValueError('Document introuvable dans ce compte.')
            old = c.execute('SELECT * FROM agent_jobs WHERE owner=? AND request_key=?', (owner, key)).fetchone()
            # A recurring schedule's next occurrence changes over time; compare the stable specification.
            if old:
                same = (
                    old['name'],
                    old['prompt'],
                    old['cron'],
                    old['timezone'],
                    old['channel'],
                    old['recipient'],
                    json.loads(old['documents']),
                ) == (
                    name,
                    prompt,
                    str(args.get('cron', '')).strip(),
                    str(args.get('timezone', 'Europe/Paris')),
                    channel,
                    recipient,
                    documents,
                )
                if same and not old['cron']:
                    dt = datetime.fromisoformat(str(args.get('when', '')).replace('Z', '+00:00'))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=ZoneInfo(old['timezone']))
                    same = abs(dt.timestamp() - old['due']) < 0.01
                if not same:
                    raise ValueError('Identifiant déjà utilisé pour une autre tâche.')
                return show_job(old)
            due, expression, zone = due_at(args)
            if (
                c.execute(
                    "SELECT count(*) FROM agent_jobs WHERE owner=? AND state IN ('active','paused','running')", (owner,)
                ).fetchone()[0]
                >= 20
            ):
                raise ValueError('Maximum 20 tâches actives par compte.')
            jid = secrets.token_hex(16)
            c.execute(
                'INSERT INTO agent_jobs(id,owner,request_key,name,prompt,cron,timezone,due,channel,recipient,documents,state,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    jid,
                    owner,
                    key,
                    name,
                    prompt,
                    expression,
                    zone,
                    due,
                    channel,
                    recipient,
                    json.dumps(documents),
                    'active',
                    time.time(),
                ),
            )
            return show_job(c.execute('SELECT * FROM agent_jobs WHERE id=?', (jid,)).fetchone())
        job = c.execute('SELECT * FROM agent_jobs WHERE id=? AND owner=?', (args.get('id'), owner)).fetchone()
        if not job:
            raise ValueError('Tâche introuvable dans ce compte.')
        if action == 'runs':
            return {
                'runs': [
                    dict(r)
                    for r in c.execute(
                        'SELECT id,state,created,finished,result,usage,delivery,parent_session AS conversation FROM agent_runs WHERE job=? AND owner=? ORDER BY created DESC LIMIT 20',
                        (job['id'], owner),
                    )
                ]
            }
        if action in ('pause', 'cancel'):
            state = 'paused' if action == 'pause' else 'cancelled'
            c.execute('UPDATE agent_jobs SET state=? WHERE id=? AND owner=?', (state, job['id'], owner))
            c.execute(
                "UPDATE agent_runs SET state='cancel_requested' WHERE owner=? AND state IN ('starting','running') AND parent_session IN (SELECT parent_session FROM agent_runs WHERE job=? AND owner=?)",
                (owner, job['id'], owner),
            )
        elif action == 'resume':
            if c.execute(
                "SELECT 1 FROM agent_runs WHERE job=? AND state IN ('starting','running','cancel_requested','stopping')",
                (job['id'],),
            ).fetchone():
                raise ValueError('Attends la fin de l’arrêt en cours.')
            if job['cron']:
                due = croniter(job['cron'], datetime.now(ZoneInfo(job['timezone']))).get_next(datetime).timestamp()
            elif job['due'] > time.time():
                due = job['due']
            else:
                raise ValueError('La date est passée. Crée une nouvelle tâche ou demande run_now explicitement.')
            c.execute("UPDATE agent_jobs SET state='active',due=? WHERE id=?", (due, job['id']))
        elif action == 'run_now':
            if c.execute(
                "SELECT 1 FROM agent_runs WHERE job=? AND state IN ('starting','running','cancel_requested','stopping')",
                (job['id'],),
            ).fetchone():
                raise ValueError('Cette tâche travaille déjà.')
            c.execute("UPDATE agent_jobs SET state='active',due=? WHERE id=?", (time.time(), job['id']))
        elif action == 'delete':
            if c.execute(
                "SELECT 1 FROM agent_runs WHERE job=? AND state IN ('starting','running','cancel_requested','stopping')",
                (job['id'],),
            ).fetchone():
                raise ValueError('Annule la tâche et attends son arrêt avant de la supprimer.')
            c.execute('UPDATE agent_runs SET job=NULL WHERE job=? AND owner=?', (job['id'], owner))
            c.execute('DELETE FROM agent_jobs WHERE id=? AND owner=?', (job['id'], owner))
            return {
                'deleted': True,
                'instruction': 'Les conversations de résultat restent dans l’historique et peuvent être supprimées séparément.',
            }
        else:
            raise ValueError('Action inconnue.')
        return show_job(c.execute('SELECT * FROM agent_jobs WHERE id=?', (job['id'],)).fetchone())


def record(c, owner, kind, sid, goal, key, job=None):
    rid = secrets.token_hex(16)
    native = 'kchat-work-' + secrets.token_hex(20)
    c.execute(
        'INSERT INTO agent_runs(id,owner,kind,parent_session,job,native,request_key,goal,state,created) VALUES (?,?,?,?,?,?,?,?,?,?)',
        (rid, owner, kind, sid, job, native, key, goal, 'starting', time.time()),
    )
    return rid, native


def get_run(rid):
    with account.db() as c:
        row = c.execute('SELECT * FROM agent_runs WHERE id=?', (rid,)).fetchone()
    if not row:
        raise ValueError('Exécution supprimée.')
    return dict(row)


def mark(rid, state, **fields):
    allowed = {'upstream_run', 'request_body', 'result', 'usage', 'delivery', 'finished', 'native'}
    if set(fields) - allowed:
        raise ValueError('Invalid fields')
    with account.db() as c:
        c.execute(
            'UPDATE agent_runs SET state=?' + ''.join(',' + k + '=?' for k in fields) + ' WHERE id=?',
            (state, *fields.values(), rid),
        )


async def admitted(client, r, a):
    """Exact saved payload + idempotency key allows recovery of lost acceptance."""
    response = await client.post(
        a.UPSTREAM + '/v1/runs',
        headers={**a.headers(r['parent_session']), 'Idempotency-Key': 'kchat-work-' + r['id']},
        json=json.loads(r['request_body']),
    )
    response.raise_for_status()
    return response.json()['run_id']


async def stop_upstream(client, r, a):
    if not r.get('upstream_run'):
        if not r.get('request_body'):
            return True
        # Recover the same admission, never submit a new logical execution.
        try:
            r['upstream_run'] = await admitted(client, r, a)
        except Exception:
            return False
        mark(r['id'], 'stopping', upstream_run=r['upstream_run'])
    url = a.UPSTREAM + '/v1/runs/' + r['upstream_run']
    try:
        status = await client.get(url, headers=a.headers(r['parent_session']))
        if status.status_code == 404:
            return True
        status.raise_for_status()
        if status.json().get('status') in NATIVE_TERMINAL:
            return True
        await client.post(url + '/stop', headers=a.headers(r['parent_session']), json={})
        for _ in range(15):
            await asyncio.sleep(1)
            status = await client.get(url, headers=a.headers(r['parent_session']))
            if status.status_code == 404 or (status.is_success and status.json().get('status') in NATIVE_TERMINAL):
                return True
    except Exception:
        pass
    return False


async def execute(rid):
    import app as a
    import current_time, web_sources

    r = get_run(rid)
    start = time.monotonic()
    live[rid] = asyncio.current_task()
    try:
        with account.db() as c:
            personal.active(c, r['owner'])
            u = dict(c.execute('SELECT * FROM users WHERE id=?', (r['owner'],)).fetchone())
            job = dict(c.execute('SELECT * FROM agent_jobs WHERE id=?', (r['job'],)).fetchone()) if r['job'] else None
        if r['state'] in ('cancel_requested', 'stopping'):
            raise asyncio.CancelledError()
        instructions = (BASE / 'SOUL.md').read_text() + current_time.context() + personal.context(r['owner'])
        instructions += '\nTu es un agent de travail privé de ce compte. Accomplis la tâche confiée et retourne le résultat avec les sources utiles. Ne crée aucun envoi, aucune programmation et aucune publication. La livraison demandée est assurée par le parent ou le planificateur ; ne prétends jamais avoir toi-même envoyé le résultat. Utilise les outils KChat disponibles. Aucun accès aux autres comptes ni au profil administrateur.'
        if r['kind'] == 'delegate':
            instructions += '\nTu es un sous-agent : aucune délégation supplémentaire.'
        if r['kind'] == 'native_repair':
            instructions += '\nCorrection automatique native : utilise uniquement kchat_native_project status/files/update sur le projet attribué. Ne lance aucun build ni délégation ; le contrôleur gère la validation Windows.'
        prefs = a.features.prefs(r['owner'])
        instructions += personal.reply_language_context(
            r['owner'], a.features.LANGUAGES[prefs['language']], current_text=r['goal']
        )
        prompt = r['goal']
        if job and json.loads(job['documents']):
            rag, _ = a.features.retrieve(r['owner'], json.loads(job['documents']), prompt)
            prompt += rag
        model = a.model_config()
        body = {
            'session_id': r['native'],
            'input': prompt,
            'instructions': instructions,
            'model': model.get('default'),
            'provider': model.get('provider'),
        }
        # Atomic state check prevents an already cancelled run from being admitted.
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE')
            personal.active(c, r['owner'])
            state = c.execute('SELECT state FROM agent_runs WHERE id=?', (rid,)).fetchone()[0]
            if state not in ('starting', 'running'):
                raise asyncio.CancelledError()
            c.execute("UPDATE agent_runs SET request_body=?,state='running' WHERE id=?", (json.dumps(body), rid))
        r = get_run(rid)
        async with httpx.AsyncClient(timeout=30) as client:
            upstream = await admitted(client, r, a)
            with account.db() as c:
                c.execute('UPDATE agent_runs SET upstream_run=? WHERE id=?', (upstream, rid))
            r['upstream_run'] = upstream
            while True:
                state = get_run(rid)['state']
                with account.db() as c:
                    personal.active(c, r['owner'])
                if state in ('cancel_requested', 'stopping') or stopping:
                    raise asyncio.CancelledError()
                if time.monotonic() - start > (480 if r['kind'] == 'delegate' else 900):
                    raise TimeoutError('Execution deadline')
                response = await client.get(a.UPSTREAM + '/v1/runs/' + upstream, headers=a.headers(r['parent_session']))
                response.raise_for_status()
                status = response.json()
                if status.get('status') in NATIVE_TERMINAL:
                    break
                await asyncio.sleep(2)
            if status.get('status') != 'completed':
                raise RuntimeError('Native execution did not complete')
        text = status.get('output', '')
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError('Empty result')
        effective = status.get('session_id') or r['native']
        # Keep the original native identity for parent-lineage resolution after compression.
        clean, attachments = a.output_content(text, r['owner'])
        clean = web_sources.append_sources(clean, a.HOME, [r['native'], effective], r['created'])
        attachments.extend(account.artifacts(r['parent_session'], r['created']))
        usage = status.get('usage') or {}
        usage['seconds'] = round(time.monotonic() - start, 1)
        with account.db() as c:
            personal.active(c, r['owner'])
            state = c.execute('SELECT state FROM agent_runs WHERE id=?', (rid,)).fetchone()[0]
            if state in ('cancel_requested', 'stopping'):
                raise asyncio.CancelledError()
        if r['kind'] == 'job':
            a.save_message(r['parent_session'], 'assistant', clean, attachments)
            with account.db() as c:
                c.execute(
                    'UPDATE sessions SET stats=? WHERE id=? AND owner=?',
                    (json.dumps(usage), r['parent_session'], r['owner']),
                )
        mark(rid, 'completed', result=clean[:60000], usage=json.dumps(usage), finished=time.time())
        if job:
            await deliver_and_reschedule(rid, job, u, clean, attachments)
        return {
            'success': True,
            'result': clean[:24000],
            'usage': usage,
            'files': [{'id': f['id'], 'name': f['name']} for f in attachments],
        }
    except (Exception, asyncio.CancelledError) as error:
        cancelled = isinstance(error, asyncio.CancelledError)
        if not cancelled:
            import logging

            logging.getLogger('kchat.jobs').exception('Autonomous execution failed: %s', rid)
        try:
            r = get_run(rid)
            async with httpx.AsyncClient(timeout=20) as client:
                settled = await stop_upstream(client, r, a)
            state = ('cancelled' if cancelled else 'failed') if settled else 'stopping'
            message = (
                'Exécution annulée.'
                if cancelled
                else 'La tâche n’a pas abouti. Aucune relance ni livraison automatique du résultat.'
            )
            mark(rid, state, result=message, finished=time.time() if settled else None)
            if r['kind'] == 'job':
                a.save_message(r['parent_session'], 'assistant', message, [])
                with account.db() as c:
                    c.execute(
                        "UPDATE agent_jobs SET state=CASE WHEN state='running' THEN 'paused' ELSE state END,last_result=? WHERE id=?",
                        (message, r['job']),
                    )
        except Exception:
            state = 'stopping'
        return {
            'success': False,
            'state': state,
            'error': 'Exécution interrompue ; consulte son statut avant toute relance.',
        }
    finally:
        # Sub-agents have distinct temporary workspaces and cloned browser cookies.
        # Never overwrite the foreground browser state when their work ends.
        import sandbox_service

        try:
            await asyncio.to_thread(sandbox_service.stop, r['owner'] + ':' + rid)
        except Exception:
            pass
        live.pop(rid, None)


async def deliver_and_reschedule(rid, job, u, text, attachments):
    """At-most-once notification, owner/delete lock shared with reminder delivery."""

    def deliver():
        with personal.delivery_lock(u['id']):
            with account.db() as c:
                personal.active(c, u['id'])
                current = c.execute(
                    'SELECT state FROM agent_jobs WHERE id=? AND owner=?', (job['id'], u['id'])
                ).fetchone()
                if not current or current[0] != 'running':
                    return 'cancelled'
                previous = c.execute('SELECT delivery FROM agent_runs WHERE id=?', (rid,)).fetchone()[0]
                if previous:
                    return previous
                c.execute("UPDATE agent_runs SET delivery='delivering' WHERE id=?", (rid,))
                target = dict(c.execute('SELECT * FROM users WHERE id=?', (u['id'],)).fetchone())
            if job['recipient']:
                target['email' if job['channel'] == 'email' else 'phone'] = job['recipient']
            try:
                file = (
                    account.file_for({**u, 'session': get_run(rid)['parent_session']}, attachments[0]['id'])
                    if attachments
                    else None
                )
                if job['channel'] == 'email':
                    account.send_email(target, job['name'], text[:30000], file)
                elif job['channel'] == 'whatsapp':
                    if not target['phone']:
                        raise ValueError('Téléphone manquant dans le profil.')
                    account.send_whatsapp(target, job['name'] + '\n\n' + text[:12000], file)
                result = 'saved' if job['channel'] == 'chat' else 'sent'
            except Exception:
                result = 'uncertain'
            with account.db() as c:
                c.execute('UPDATE agent_runs SET delivery=? WHERE id=?', (result, rid))
            return result

    outcome = await asyncio.to_thread(deliver)
    with account.db() as c:
        current = c.execute('SELECT state FROM agent_jobs WHERE id=? AND owner=?', (job['id'], u['id'])).fetchone()
        if not current or current[0] != 'running':
            return
        state = 'completed'
        due = job['due']
        if outcome == 'uncertain':
            state = 'paused'
        elif job['cron']:
            state = 'active'
            due = croniter(job['cron'], datetime.now(ZoneInfo(job['timezone']))).get_next(datetime).timestamp()
        c.execute(
            'UPDATE agent_jobs SET state=?,due=?,last_result=? WHERE id=?',
            (
                state,
                due,
                'Résultat enregistré. '
                + {
                    'sent': 'Envoi accepté.',
                    'saved': 'Disponible dans l’historique.',
                    'uncertain': 'Envoi incertain : tâche suspendue, aucun renvoi automatique.',
                    'cancelled': 'Livraison annulée.',
                }.get(outcome, outcome),
                job['id'],
            ),
        )


async def delegate(args, native):
    u = account.identity(native)
    guard(u, 'kchat_delegate', args)
    tasks = args.get('tasks')
    key = str(args.get('request_id', ''))
    if (
        not isinstance(tasks, list)
        or not 1 <= len(tasks) <= 2
        or any(not isinstance(t, str) or not 1 <= len(t) <= 12000 for t in tasks)
    ):
        raise ValueError('Une ou deux sous-tâches textuelles sont attendues.')
    if not re.fullmatch('[A-Za-z0-9_-]{8,70}', key):
        raise ValueError('request_id requis.')
    ids = []
    with account.db() as c:
        c.execute('BEGIN IMMEDIATE')
        personal.active(c, u['id'])
        pending = []
        for i, goal in enumerate(tasks):
            request = key + '-' + str(i)
            old = c.execute(
                'SELECT * FROM agent_runs WHERE owner=? AND parent_session=? AND request_key=?',
                (u['id'], u['session'], request),
            ).fetchone()
            if old:
                if old['goal'] != goal or old['kind'] != 'delegate':
                    raise ValueError('Identifiant déjà utilisé pour une autre sous-tâche.')
                ids.append(old['id'])
            else:
                pending.append((i, goal, request))
                ids.append(None)
        busy = c.execute(
            "SELECT count(*) FROM agent_runs WHERE kind='delegate' AND state IN ('starting','running','cancel_requested','stopping')"
        ).fetchone()[0]
        if busy + len(pending) > 2:
            raise ValueError(
                'Les deux places de sous-agent sont occupées. Poursuis directement ou réessaie après leur fin.'
            )
        for i, goal, request in pending:
            ids[i] = record(c, u['id'], 'delegate', u['session'], goal, request)[0]

    async def one(rid):
        r = get_run(rid)
        if r['state'] == 'completed':
            return {'success': True, 'result': r['result'], 'usage': json.loads(r['usage'])}
        if rid not in live:
            if r['state'] != 'starting':
                return {
                    'success': False,
                    'state': r['state'],
                    'error': 'Cette sous-tâche a déjà été exécutée ou interrompue ; elle ne sera pas relancée.',
                }
            live[rid] = asyncio.create_task(execute(rid))
        return await asyncio.shield(live[rid])

    return {'results': await asyncio.gather(*(one(rid) for rid in ids))}


def claim_job():
    with account.db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute(
            "SELECT 1 FROM agent_runs WHERE kind='job' AND state IN ('starting','running','cancel_requested','stopping')"
        ).fetchone():
            return None
        job = c.execute(
            "SELECT j.* FROM agent_jobs j JOIN users u ON u.id=j.owner WHERE j.state='active' AND j.due<=? AND NOT EXISTS(SELECT 1 FROM admin_deletions d WHERE d.owner=j.owner) AND NOT EXISTS(SELECT 1 FROM kchat_disabled_accounts x WHERE x.owner=j.owner) ORDER BY j.due LIMIT 1",
            (time.time(),),
        ).fetchone()
        if not job:
            return None
        sid = secrets.token_hex(16)
        rid, native = record(
            c, job['owner'], 'job', sid, job['prompt'], 'scheduled-' + secrets.token_hex(12), job['id']
        )
        c.execute(
            'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
            (sid, job['owner'], native, 'Tâche · ' + job['name'], time.time()),
        )
        c.execute(
            'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
            (sid, 'user', job['prompt'], '[]', time.time()),
        )
        c.execute("UPDATE agent_jobs SET state='running',last_run=? WHERE id=?", (rid, job['id']))
        return rid


async def cancel_owner(owner, cancel_schedules=True):
    with account.db() as c:
        if cancel_schedules:
            c.execute("UPDATE agent_jobs SET state='cancelled' WHERE owner=?", (owner,))
        else:
            c.execute(
                "UPDATE agent_jobs SET state='paused',last_result='Service redémarré pendant l’exécution ; tâche suspendue.' WHERE owner=? AND state='running'",
                (owner,),
            )
        c.execute(
            "UPDATE agent_runs SET state='cancel_requested' WHERE owner=? AND state IN ('starting','running')", (owner,)
        )
        owned_ids = [r[0] for r in c.execute('SELECT id FROM agent_runs WHERE owner=?', (owner,))]
    import app as a

    async with httpx.AsyncClient(timeout=20) as client:
        with account.db() as c:
            rows = [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM agent_runs WHERE owner=? AND state IN ('starting','running','cancel_requested','stopping')",
                    (owner,),
                )
            ]
        for r in rows:
            if not await stop_upstream(client, r, a):
                raise ValueError('Une tâche termine son arrêt. Réessaie la suppression dans quelques instants.')
            mark(r['id'], 'cancelled', finished=time.time())
    tasks = [live[rid] for rid in owned_ids if rid in live and live[rid] is not asyncio.current_task()]
    if tasks:
        _, pending = await asyncio.wait(tasks, timeout=25)
        if pending:
            raise ValueError('Une tâche termine son nettoyage. Réessaie la suppression.')


async def recover():
    """Stop/reconcile interrupted runs; never auto-replay their work or notification."""
    import app as a

    with account.db() as c:
        rows = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM agent_runs WHERE state IN ('starting','running','cancel_requested','stopping') OR delivery='delivering' OR (state='completed' AND delivery='' AND job IN (SELECT id FROM agent_jobs WHERE state='running'))"
            )
            if r['id'] not in live
        ]
    async with httpx.AsyncClient(timeout=20) as client:
        for r in rows:
            if r['delivery'] == 'delivering':
                with account.db() as c:
                    c.execute("UPDATE agent_runs SET delivery='uncertain' WHERE id=?", (r['id'],))
            settled = await stop_upstream(client, r, a)
            mark(r['id'], 'interrupted' if settled else 'stopping', finished=time.time() if settled else None)
            if r['job']:
                with account.db() as c:
                    c.execute(
                        "UPDATE agent_jobs SET state=CASE WHEN state='cancelled' THEN state ELSE 'paused' END,last_result='Service interrompu : aucune relance ou livraison automatique.' WHERE id=?",
                        (r['job'],),
                    )


async def scheduler():
    await recover()
    reconcile = time.monotonic()
    while not stopping:
        try:
            if time.monotonic() - reconcile > 60:
                await recover()
                reconcile = time.monotonic()
            rid = claim_job()
            if rid:
                task = asyncio.create_task(execute(rid))
                live[rid] = task
        except Exception:
            import logging

            logging.getLogger('kchat.jobs').exception('Scheduler cycle failed')
        await asyncio.sleep(3)
