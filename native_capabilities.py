"""Hermes compatibility at KChat's account boundary, never the admin profile."""

import asyncio
import base64
import hashlib
import inspect
import json
from pathlib import Path
import secrets
import tempfile
import threading
import time
import httpx
import hermes_yaml as yaml
import account_tools as account
import personal_tools as personal
import agent_jobs

LOCAL = {
    'terminal',
    'process_manage',
    'read_file',
    'write_file',
    'patch',
    'search_files',
    'execute_code',
    'skills_list',
    'skill_view',
    'skill_manage',
    'manage_catalog',
    'manage_connections',
}
BROWSER = {
    'browser_navigate': 'navigate',
    'browser_snapshot': 'snapshot',
    'browser_click': 'click',
    'browser_type': 'fill',
    'browser_scroll': 'scroll',
    'browser_back': 'back',
    'browser_press': 'press',
    'browser_get_images': 'images',
    'browser_vision': 'screenshot',
    'browser_console': 'console',
    'browser_cdp': 'cdp',
    'browser_dialog': 'dialog',
}
REMOTE = {
    'web_search',
    'web_extract',
    'memory',
    'todo_list',
    'session_search',
    'delegate_task',
    'cronjob_manage',
    'vision_analyze',
    'image_generate',
    'video_generate',
    'video_analyze',
    'text_to_speech',
    'clarify',
    *BROWSER,
}
NAMES = LOCAL | REMOTE
INLINE = {'memory', 'todo_list', 'session_search', 'delegate_task', 'clarify', 'manage_connections', 'manage_catalog'}


def public_name(name):
    return 'kchat_native_' + name if name in INLINE else name


GUARDS = {'delegate_task': 'kchat_delegate', 'cronjob_manage': 'kchat_schedule'}
CONFIG = Path('/home/arnaud/HERMES/.hermes-web/config.yaml')
MODEL_LIMIT = threading.BoundedSemaphore(2)


def unpack(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return {'text': value}
    return value


def await_value(value):
    return asyncio.run(value) if inspect.isawaitable(value) else value


def global_tool(name, args, native):
    import model_tools
    from tools.registry import registry

    entry = registry.snapshot_registration(name, scope=None)
    if not entry:
        raise ValueError('Outil Hermes non installé : ' + name)
    return unpack(await_value(entry.handler(args, task_id=native, session_id=native)))


def inference(native, args):
    u = account.identity(native)
    with account.db() as db:
        personal.active(db, u['id'])
    if not isinstance(args, dict) or not isinstance(args.get('messages'), list):
        raise ValueError('Messages de modèle invalides.')
    if len(json.dumps(args, ensure_ascii=False)) > 2_000_000:
        raise ValueError('Contexte du runtime trop volumineux.')
    allowed = {
        'messages',
        'tools',
        'tool_choice',
        'temperature',
        'top_p',
        'max_tokens',
        'max_completion_tokens',
        'stop',
        'seed',
        'presence_penalty',
        'frequency_penalty',
        'stream',
        'stream_options',
        'response_format',
        'chat_template_kwargs',
        'top_k',
        'min_p',
        'repetition_penalty',
        'parallel_tool_calls',
    }
    for message in args['messages']:
        content = message.get('content')
        if isinstance(content, list):
            for part in content:
                if part.get('type') in ('text', 'input_text'):
                    continue
                if part.get('type') == 'image_url' and str(part.get('image_url', {}).get('url', '')).startswith(
                    'data:image/'
                ):
                    continue
                raise ValueError(
                    'Le runtime fournit les médias en données intégrées ; aucun chemin ou URL distante n’est transmis au moteur Qwen.'
                )
    cfg = yaml.safe_load(CONFIG.read_text())['model']
    body = {key: value for key, value in args.items() if key in allowed}
    body['model'] = cfg['default']
    body['max_tokens'] = min(8192, max(1, int(body.get('max_tokens', body.pop('max_completion_tokens', 4096)))))
    body.pop('api_key', None)
    body.pop('base_url', None)
    if not MODEL_LIMIT.acquire(timeout=20):
        raise ValueError('Deux travaux natifs utilisent déjà Qwen ; réessaie après leur fin.')
    try:
        with httpx.Client(timeout=300, trust_env=False) as client:
            url = cfg['base_url'].rstrip('/') + '/chat/completions'
            headers = {'Authorization': 'Bearer ' + cfg['api_key']}
            if body.get('stream'):
                with client.stream('POST', url, headers=headers, json=body) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        with account.db() as db:
                            personal.active(db, u['id'])
                        if line:
                            yield {'sse': line}
                yield {'done': True}
            else:
                response = client.post(url, headers=headers, json=body)
                response.raise_for_status()
                yield {'response': response.json()}
    finally:
        MODEL_LIMIT.release()


def memory(args, native):
    u = account.identity(native)
    target = args.get('target', 'memory')
    operations = args.get('operations') or [{key: value for key, value in args.items() if key != 'target'}]
    if target not in ('memory', 'user') or not isinstance(operations, list) or len(operations) > 20:
        raise ValueError('Mémoire privée invalide.')
    with account.db() as db:
        db.execute('BEGIN IMMEDIATE')
        personal.active(db, u['id'])
        rows = [dict(row) for row in db.execute('SELECT name,text FROM personal_notes WHERE owner=?', (u['id'],))]
        notes = {row['name']: row['text'] for row in rows}
        for operation in operations:
            action = operation.get('action')
            text = str(operation.get('content', operation.get('new_text', ''))).strip()
            if action == 'add':
                notes['native-' + target + '-' + secrets.token_hex(5)] = text
            elif action in ('replace', 'remove'):
                old = str(operation.get('old_text', ''))
                matches = [key for key, value in notes.items() if old and old in value]
                if len(matches) != 1:
                    raise ValueError('Le souvenir à modifier doit être présent et unique dans ce compte.')
                if action == 'remove':
                    del notes[matches[0]]
                else:
                    notes[matches[0]] = text
            else:
                raise ValueError('Action de mémoire inconnue.')
        if (
            len(notes) > 100
            or sum(map(len, notes.values())) > 24000
            or any(not 1 <= len(text) <= 1600 for text in notes.values())
        ):
            raise ValueError('Mémoire privée pleine ou entrée supérieure à 1600 caractères.')
        db.execute('DELETE FROM personal_notes WHERE owner=?', (u['id'],))
        db.executemany(
            'INSERT INTO personal_notes VALUES (?,?,?,?)',
            [(u['id'], name, text, time.time()) for name, text in notes.items()],
        )
    return {'success': True, 'target': target, 'entries': len(notes), 'scope': 'private_account'}


def todo(args, native):
    u = account.identity(native)
    if 'todos' not in args:
        return personal.todos({'action': 'list'}, native)
    todos = args['todos']
    if not isinstance(todos, list) or len(todos) > 100:
        raise ValueError('Liste de tâches invalide.')
    with account.db() as db:
        db.execute('BEGIN IMMEDIATE')
        personal.active(db, u['id'])
        if not args.get('merge'):
            db.execute('DELETE FROM personal_todos WHERE owner=?', (u['id'],))
        for item in todos:
            if (
                not isinstance(item, dict)
                or not 1 <= len(str(item.get('content', ''))) <= 1000
                or item.get('status') not in ('pending', 'in_progress', 'completed', 'cancelled')
            ):
                raise ValueError('Tâche invalide.')
            db.execute(
                'INSERT OR REPLACE INTO personal_todos VALUES (?,?,?,?)',
                (u['id'], str(item['id'])[:100], item['content'], item['status']),
            )
    return {'success': True, 'todos': todos}


def history(args, native):
    import sandbox_service as service

    u = account.identity(native)
    local = service.run_native(u, native, 'native_original', {'name': 'session_search', 'args': args})
    if args.get('profile'):
        return {'scope': 'private_runtime_profile', 'result': local}
    return {
        'kchat': personal.history({'query': args.get('query', ''), 'conversation': args.get('session_id', '')}, native),
        'private_runtime': local,
    }


def schedule(args, native):
    import sandbox_service as service

    u = account.identity(native)
    result = service.run_native(u, native, 'native_original', {'name': 'cronjob_manage', 'args': args})
    with account.db() as db:
        db.execute('INSERT OR REPLACE INTO account_native_cron VALUES (?,?)', (u['id'], native))
    if result.get('success'):
        result['scheduler'] = 'kchat_private_runtime'
        if 'gateway_running' in result:
            result['gateway_running'] = True
        if 'gateway is not running' in str(result.get('warning', '')):
            result.pop('warning', None)
    return result


def delegate(args, native):
    if args.get('action', 'spawn') != 'spawn':
        u = account.identity(native)
        with account.db() as db:
            rows = [
                dict(row)
                for row in db.execute(
                    "SELECT id,state,result FROM agent_runs WHERE owner=? AND kind='delegate' ORDER BY created DESC LIMIT 20",
                    (u['id'],),
                )
            ]
        if args['action'] == 'list':
            return {'agents': rows}
        jid = args.get('subagent_id')
        if args['action'] == 'steer':
            with account.db() as db:
                run = db.execute(
                    "SELECT upstream_run,parent_session,state FROM agent_runs WHERE id=? AND owner=? AND kind='delegate'",
                    (jid, u['id']),
                ).fetchone()
            if not run or run['state'] != 'running' or not run['upstream_run']:
                raise ValueError('Ce sous-agent du compte ne reçoit pas de consignes actuellement.')
            import app

            with httpx.Client(timeout=20, trust_env=False) as client:
                response = client.post(
                    app.UPSTREAM + '/v1/runs/' + run['upstream_run'] + '/steer',
                    headers=app.headers(run['parent_session']),
                    json={'input': args.get('message', '')},
                )
                response.raise_for_status()
            return response.json()
        if args['action'] == 'stop':
            with account.db() as db:
                db.execute(
                    "UPDATE agent_runs SET state='cancel_requested' WHERE id=? AND owner=? AND kind='delegate' AND state IN ('starting','running')",
                    (jid, u['id']),
                )
            return {'cancel_requested': True}
        raise ValueError('Action de sous-agent inconnue.')
    tasks = args.get('tasks') or []
    if not tasks:
        raise ValueError('Fournis tasks avec goal et le contexte utile.')
    goals = [item['goal'] + '\n\n' + str(item.get('context', '')) for item in tasks]
    key = 'native-delegate-' + hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()[:24]
    return await_value(agent_jobs.delegate({'tasks': goals, 'request_id': key}, native))


def media(name, args, native):
    import model_tools
    from tools.registry import registry

    target = {'image_generate': 'kchat_generate_image', 'video_generate': 'kchat_generate_video'}[name]
    payload = dict(args)
    if name == 'image_generate':
        payload.setdefault('edit_previous', bool(args.get('reference_file') or args.get('image_path')))
    else:
        payload.setdefault('use_previous_image', bool(args.get('image_path') or args.get('reference_file')))
    entry = registry.get_entry(target)
    if not entry:
        raise ValueError('Service multimédia KChat non installé.')
    return unpack(await_value(entry.handler(payload, session_id=native)))


def audio(args, native):
    import sandbox_service as service

    u = account.identity(native)
    with tempfile.TemporaryDirectory(prefix='kchat-audio-') as directory:
        result = global_tool('text_to_speech', {**args, 'output_path': str(Path(directory) / 'voice.mp3')}, native)
        if not result.get('success'):
            return result
        files = []
        for value in result.get('file_paths') or [result['file_path']]:
            path = Path(value).resolve()
            if not path.is_relative_to(Path(directory).resolve()) or not path.is_file():
                raise ValueError('Le service vocal n’a pas produit un fichier dans son espace de travail privé.')
            exported = service.export(
                u, {'data': base64.b64encode(path.read_bytes()).decode(), 'name': 'Voix-KChat' + path.suffix}
            )
            files.append(exported)
    return {'success': True, 'files': files, 'instruction': 'Audio joint au chat. Aucun envoi externe effectué.'}


def vision(args, native, source_name='image_url', tool='vision_analyze'):
    u = account.identity(native)
    value = str(args.get(source_name, ''))
    if value.startswith(('/workspace/', '/tmp/')):
        import sandbox_service as service

        content = service.native_file_bytes(u, native, value)
        with tempfile.NamedTemporaryFile(suffix=Path(value).suffix) as temporary:
            temporary.write(content)
            temporary.flush()
            return global_tool(tool, {**args, source_name: temporary.name}, native)
    file = account.file_for(u, value or 'latest_image')
    if tool == 'vision_analyze' and not file['mime'].startswith('image/'):
        raise ValueError('Une image du compte est requise.')
    return global_tool(tool, {**args, source_name: str(file['path'])}, native)


def dispatch(name, args, native):
    if name.startswith("mcp__kchat_craft__"):
        import craft_tools

        craft_tools.validate(name, args)
    if name == 'kchat_admin_accounts':
        import account_admin

        return account_admin.manage(args, native)
    if name == 'kchat_host':
        import sandbox_tools

        return sandbox_tools.host(args, native)
    import sandbox_service as service

    if name == '_memory_snapshot':
        return personal.memory({'action': 'recall'}, native)
    if name.startswith('_shared_'):
        return shared(name.removeprefix('_shared_'), args, native)
    u = account.identity(native)
    agent_jobs.guard(u, GUARDS.get(name, name), args)
    if name.startswith('mcp__kchat_craft__'):
        import powerpoint_templates

        powerpoint_templates.guard_craft(u['id'], u['session'], name, args)
    if u.get('_agent_run') and (name in ('manage_connections', 'manage_catalog', 'skill_manage') or name not in NAMES):
        raise ValueError('Cette intégration ou modification du profil appartient à la conversation principale.')
    result = service.run_native(u, native, 'native', {'name': name, 'args': args})
    if (
        name in ('image_generate', 'video_generate', 'text_to_speech')
        and result.get('success')
        and result.get('file_path')
    ):
        paths = result.get('file_paths') or [result['file_path']]
        exports = []
        for path in paths:
            if not str(path).startswith(('/workspace/', '/tmp/')):
                raise ValueError('Média hors du runtime privé.')
            data = service.native_file_bytes(u, native, path)
            exports.append(service.export(u, {'data': base64.b64encode(data).decode(), 'name': Path(path).name}))
        result = {key: value for key, value in result.items() if key not in ('file_path', 'file_paths')}
        result['files'] = exports
        result['attachment_id'] = exports[0]['attachment_id']
        result['instruction'] = (
            'Média joint automatiquement au chat. Utilise cet attachment_id pour un envoi explicitement demandé.'
        )
    return result


def shared(name, args, native):
    import sandbox_service as service

    u = account.identity(native)
    agent_jobs.guard(u, GUARDS.get(name, name), args)
    if name not in REMOTE:
        raise ValueError('Outil partagé inconnu.')
    if name in BROWSER:
        payload = {'action': BROWSER[name], **args}
        if name == 'browser_dialog':
            payload['action'] = 'dialog'
            payload['dialog_action'] = args.get('action', 'dismiss')
        if name == 'browser_scroll':
            payload['pixels'] = -800 if args.get('direction') == 'up' else 800
        if name == 'browser_vision':
            service.run_native(u, native, 'browser', payload)
            return vision({'image_url': '/workspace/browser.png', 'question': args['question']}, native)
        return service.run_native(u, native, 'browser', payload)
    handlers = {
        'memory': memory,
        'todo_list': todo,
        'session_search': history,
        'delegate_task': delegate,
        'cronjob_manage': schedule,
        'text_to_speech': audio,
    }
    if name in handlers:
        return handlers[name](args, native)
    if name in ('web_search', 'web_extract'):
        return global_tool(name, args, native)
    if name in ('image_generate', 'video_generate'):
        return media(name, args, native)
    if name == 'vision_analyze':
        return vision(args, native)
    if name == 'video_analyze':
        return vision(args, native, 'video_url', 'video_analyze')
    if name == 'clarify':
        return {
            'question': args,
            'instruction': 'Présente cette question au propriétaire dans le chat et attends sa réponse ; aucune réponse automatique.',
        }
    # Dynamic tools and integrations resolve only inside this owner's runtime.
    return service.run_native(u, native, 'native', {'name': name, 'args': args})
