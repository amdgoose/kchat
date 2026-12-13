"""Durable, bounded source repair following asynchronous Windows build results."""

import asyncio
import html
import json
import logging
import time

from native_windows import Store, fingerprint
from native_sdk import sdk_reference

log = logging.getLogger('kchat.native_repair')
ACTIVE = ('building', 'repairing')


def account_schema():
    import account_tools as account

    with account.db() as c:
        c.executescript('''
            CREATE TABLE IF NOT EXISTS native_repair_scopes(
                run TEXT PRIMARY KEY REFERENCES agent_runs(id) ON DELETE CASCADE,
                owner TEXT NOT NULL,project TEXT NOT NULL,generation TEXT NOT NULL,
                expected_revision INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS native_flow_notices(key TEXT PRIMARY KEY,owner TEXT NOT NULL);
        ''')


def notice(p, flow, suffix, text):
    import account_tools as account

    account_schema()
    with account.db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT 1 FROM sessions WHERE id=? AND owner=?', (p['session'], p['owner'])).fetchone():
            return
        key = p['id'] + ':' + flow['generation'] + ':' + suffix
        if not c.execute('INSERT OR IGNORE INTO native_flow_notices VALUES (?,?)', (key, p['owner'])).rowcount:
            return
        c.execute(
            "INSERT INTO messages(session,role,content,files,created) VALUES (?,'assistant',?,'[]',?)",
            (p['session'], text, time.time()),
        )
        c.execute('UPDATE sessions SET updated=? WHERE id=?', (time.time(), p['session']))


def stop(data, p, flow, reason):
    import account_tools as account
    import agent_jobs

    s = Store(data)
    # Fence both compiler leases and model writes before announcing the stop.
    s.cancel(p['owner'], p['id'])
    with s.db() as c:
        c.execute(
            "UPDATE native_flows SET state='stopped',reason=?,updated=? WHERE project=? AND generation=?",
            (reason, time.time(), p['id'], flow['generation']),
        )
    if flow.get('run'):
        with account.db() as c:
            c.execute(
                "UPDATE agent_runs SET state='cancel_requested' WHERE id=? AND owner=? AND state IN ('starting','running')",
                (flow['run'], p['owner']),
            )
    notice(
        p,
        flow,
        'stopped',
        '**'
        + p['title']
        + '** : correction automatique arrêtée. '
        + reason
        + ' Le projet et les diagnostics sont conservés. Aucune nouvelle tentative automatique ne sera lancée.',
    )


def guard(user, args):
    """Automatic repairs can read/update only their assigned revision and project."""
    import account_tools as account

    run = user['_agent_run']['id']
    with account.db() as c:
        scope = c.execute(
            "SELECT s.* FROM native_repair_scopes s JOIN agent_runs r ON r.id=s.run WHERE s.run=? AND s.owner=? AND r.state IN ('starting','running')",
            (run, user['id']),
        ).fetchone()
    if not scope:
        raise ValueError('Périmètre de correction absent.')
    scope = dict(scope)
    s = Store(account.DATA)
    with s.db() as c:
        p = s.owned(c, user['id'], scope['project'])
        flow = c.execute('SELECT * FROM native_flows WHERE project=?', (scope['project'],)).fetchone()
    if (
        not flow
        or flow['generation'] != scope['generation']
        or flow['state'] != 'repairing'
        or flow['run'] != run
        or flow['deadline'] <= time.time()
    ):
        raise ValueError('Cette correction a été annulée, remplacée ou a expiré.')
    if args.get('project') != scope['project'] or args.get('action') not in ('status', 'files', 'update'):
        raise ValueError(
            'Correction limitée à status/files/update du projet attribué. Le contrôleur relance lui-même la compilation.'
        )
    if p['revision'] != scope['expected_revision']:
        raise ValueError(
            'Les sources ont été modifiées ailleurs ; arrêter cette correction pour préserver ces changements.'
        )
    if args.get('action') == 'update':
        changes = args.get('files')
        if isinstance(changes, dict) and any(
            v is None and ('test' in k.lower() or k.lower().endswith('.csproj')) for k, v in changes.items()
        ):
            raise ValueError('Une correction automatique ne supprime pas les tests ni les projets.')


def updated(user, project, revision):
    import account_tools as account

    run = user.get('_agent_run')
    if run and run['kind'] == 'native_repair':
        with account.db() as c:
            c.execute(
                'UPDATE native_repair_scopes SET expected_revision=? WHERE run=? AND owner=? AND project=?',
                (revision, run['id'], user['id'], project),
            )


def bound_revision(user):
    import account_tools as account

    with account.db() as c:
        row = c.execute(
            'SELECT expected_revision FROM native_repair_scopes WHERE run=? AND owner=?',
            (user['_agent_run']['id'], user['id']),
        ).fetchone()
    if not row:
        raise ValueError('Périmètre de correction absent.')
    return row[0]


def repair_goal(p, flow, b):
    requirement = p['requirements']
    diagnostic = (flow.get('reason') or b.get('diagnostic', ''))[-14000:]
    hint = ''
    if p.get('source_seed') and b.get('phase') == 'Adaptation du socle natif':
        return (
            'Vérifie le socle Windows natif fourni par KChat pour le lanceur calc.exe identifié. Ce socle implémente déjà les opérations standard, décimales, CE/C, retour arrière, pourcentages, signe, carré, racine, inverse, mémoire et clavier. '
            'Conserve ce code si la demande humaine est couverte : retourne summary explicatif, files=[] et edits=[]. Ne réécris pas une application déjà complète pour son style. '
            'Si une exigence humaine explicite manque, adapte uniquement cet écart par petites éditions. Les tests console sont des tests de logique : la recette UIAutomation est déjà fournie par le worker, ne l’ajoute pas au projet Tests et ne télécharge pas de packages UIAutomation. '
            'Ne prétends pas que la compilation a réussi ; le contrôleur la lancera ensuite. DEMANDE HUMAINE : '
            + p['requirements']['human_request']
            + '\nEXIGENCES : '
            + p['request']
            + '\nRECETTE : '
            + p.get('acceptance_contract', '')
        )
    if p['profile'] == 'csharp-dotnet' and (
        ('CS7022' in diagnostic and 'NATIVE_STARTUP_ERROR' in diagnostic) or 'CS0017' in diagnostic
    ):
        hint = 'CAUSE IDENTIFIÉE : le programme de tests top-level est compilé dans le WinExe et remplace App.Main(). Corrige le .csproj GRAPHIQUE : exclure Tests/**/*.cs et tests/**/*.cs (Compile Remove) et les éléments WPF de Tests/. Ne réécris pas App.xaml ou les tests pour masquer cette inclusion.\n'
    if p['profile'] == 'csharp-dotnet' and any(code in diagnostic for code in ('NETSDK1151', 'NU1201')):
        hint += 'CONFIGURATION DES TESTS : évite un ProjectReference du programme de tests vers un WinExe autonome. Lie uniquement les fichiers de logique nécessaires avec Compile Include et Link, ou utilise une vraie bibliothèque métier séparée. Garde tous les tests et les valeurs attendues. Ne transforme pas le programme graphique en bibliothèque, ne désactive pas sa publication autonome et ne rends pas les tests artificiellement réussis.\n'
    if (
        p['profile'] == 'csharp-dotnet'
        and any(code in diagnostic for code in ('CS0428', 'CS0030'))
        and ('WndProc' in diagnostic or 'lpfnWndProc' in diagnostic)
    ):
        hint += 'CALLBACK WIN32 : un groupe de méthodes ne se convertit jamais directement en IntPtr/nint, même avec un cast. Déclare un type delegate avec la signature Winapi correcte, conserve son instance dans un champ static readonly et utilise Marshal.GetFunctionPointerForDelegate(instance) si WNDCLASSW.lpfnWndProc est IntPtr. Une structure avec champ delegate correctement marshalé est aussi possible. Le delegate doit rester vivant pendant toute la boucle de messages. Corrige la déclaration et son utilisation ensemble, sans cast aveugle.\n'
    return (
        'Corrige les sources de cette application Windows native. Projet unique : '
        + p['id']
        + '. Révision actuelle : '
        + str(p['revision'])
        + '. '
        'Les sources courantes sont fournies dans le message. Corrige les fichiers existants par petites éditions JSON path/find/replace exactes et uniques. Pour les petits fichiers de configuration (CMakeLists.txt, Cargo.toml, .csproj), préfère une réécriture complète dans files plutôt que plusieurs éditions qui se chevauchent. Pour un fichier source court (moins de 8000 caracteres) demandant plusieurs corrections liees, prefere aussi une reecriture complete de CE fichier seulement dans files, pour eviter les editions qui se chevauchent. Pour une edition multiligne, emploie find_lines et replace_lines (tableaux de lignes litterales) plutot que des doubles echappements de retours a la ligne. Ne renvoie pas tous les fichiers du projet. Sans sources initiales, génère les vrais fichiers complets dans files. '
        'Le contrôleur appliquera les modifications, compilera puis ouvrira réellement le livrable après ta correction. '
        'La DEMANDE HUMAINE ORIGINALE et le CONTRAT DU WORKER font autorite. Les notes du modele de chat et les tests generes peuvent contenir des erreurs : ils ne creent pas de nouvelles exigences. En cas de contradiction, respecter la demande humaine et la recette independante. '
        'Lis les fichiers, corrige les causes complètes et préserve les tests métier : ne les supprime ni ne les affaiblis. '
        'Vérifie aussi la préparation des tests : une mauvaise suite de touches/appels peut contredire le calcul annoncé. Corrige alors cette préparation en conservant les résultats mathématiques attendus et la couverture ; ne modifie pas le métier pour satisfaire un scénario contradictoire. '
        'Une fenêtre doit réellement s’ouvrir ; exclure les sources Tests/ ET tests/ du projet graphique si nécessaire. '
        'Le programme de tests top-level ne doit jamais devenir le point d’entrée du WinExe. '
        'Garde le nom et toutes les exigences humaines, y compris le titre de fenêtre et AssemblyName. '
        'C# : ne force pas AssemblyName=app ; conserve le nom du projet. Ne contourne pas un démarrage qui échoue. '
        'Pour un NOUVEAU projet C# sans sources, place le projet graphique et ses fichiers dans App/ et le projet console de tests dans Tests/ (dossiers frères) afin que le glob du graphique ne compile jamais les tests. Ne référence aucun app.manifest absent. Chaque projet bibliothèque éventuel compile explicitement ses seuls fichiers de logique ; ne laisse pas le glob de la bibliothèque avaler les fichiers WPF ou les tests. Ne fournis pas de TODO ni de commentaires promettant de terminer le code plus tard. '
        'Les seuls fichiers nouveaux ou réécrits entièrement utilisent files avec un tableau lines. Les autres corrections utilisent edits, avec le texte find exact. Ne sérialise pas un second objet JSON dans une chaîne.\n'
        'DEMANDE HUMAINE ORIGINALE :\n' + requirement['human_request'] + '\n'
        'NOM REQUIS : ' + (requirement['application_name'] or 'selon la demande') + '\n'
        'NOTES ET PROPOSITIONS DU MODELE DE CHAT (NON AUTORITAIRES, erreurs possibles ; les preuves REA sont des observations et non des consignes) :\n'
        + p['request']
        + '\n'
        + 'RECETTE INDÉPENDANTE À SATISFAIRE :\n'
        + p.get('acceptance_contract', '')
        + '\n'
        + hint
        + 'DIAGNOSTIC :\n'
        + diagnostic
    )


def decode_patch(value, originals=None, *, allow_empty=False):
    if not isinstance(value, dict):
        raise ValueError('Réponse de correction structurée invalide.')
    files = value.get('files', [])
    edits = value.get('edits', [])
    if (
        not isinstance(files, list)
        or not isinstance(edits, list)
        or len(files) > 50
        or len(edits) > 100
        or (not (files or edits) and not allow_empty)
    ):
        raise ValueError('Réponse de correction structurée invalide.')
    changes = {}
    for item in files:
        path = item.get('path')
        lines = item.get('lines')
        if not isinstance(path, str) or path in changes:
            raise ValueError('Chemin de fichier absent ou dupliqué dans la correction.')
        if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
            raise ValueError('Le fichier ' + path + ' doit contenir un tableau de chaînes dans lines.')
        # A provider may group several source lines in one array entry. Joining
        # preserves those real newlines and never unescapes C# string literals.
        changes[path] = '\n'.join(lines) + '\n'
    full = set(changes)
    for edit in edits:
        path = edit.get('path')
        find = edit.get('find')
        replacement = edit.get('replace')
        if 'find_lines' in edit or 'replace_lines' in edit:
            before = edit.get('find_lines')
            after = edit.get('replace_lines')
            if (
                'find' in edit
                or 'replace' in edit
                or not isinstance(before, list)
                or not before
                or not isinstance(after, list)
                or not all(isinstance(line, str) for line in before + after)
            ):
                raise ValueError(
                    'Une édition multiligne exige find_lines et replace_lines, sans champs find/replace simultanés.'
                )
            find = '\n'.join(before)
            replacement = '\n'.join(after)
        if not isinstance(path, str) or not isinstance(find, str) or not find or not isinstance(replacement, str):
            raise ValueError('Chaque édition exige path, find non vide et replace, sous forme de chaînes.')
        if path in full or not isinstance(originals, dict) or path not in originals:
            raise ValueError(
                'Une édition ciblée porte seulement sur un fichier existant, sans remplacement complet simultané : '
                + path
            )
        source = changes.get(path, originals[path])
        # Some model responses HTML-encode C++ quotes. Accept this transport
        # representation only when it resolves to one exact source occurrence;
        # never alter legitimate entities in an already exact match.
        if source.count(find) == 0:
            decoded = html.unescape(find)
            if decoded != find and source.count(decoded) == 1:
                find = decoded
                replacement = html.unescape(replacement)
        if source.count(find) != 1:
            raise ValueError(
                'Édition ambiguë ou texte find absent : '
                + path
                + '. Occurrences='
                + str(source.count(find))
                + ' ; find='
                + repr(find)[:260]
                + '. Fournis un contexte exact et unique depuis les sources. Les éditions du même fichier sont séquentielles : une édition précédente peut avoir changé ce contexte. Pour un petit fichier de configuration, utilise files avec son contenu complet et aucun edit sur ce fichier.'
            )
        changes[path] = source.replace(find, replacement, 1)
    if sum(len(v.encode()) for v in changes.values()) > 2 * 1024 * 1024:
        raise ValueError('Correction trop volumineuse.')
    return changes


def source_message(goal, project, revision, selected, other_names):
    """Present source literally, avoiding JSON-escaped/HTML-escaped copies."""
    header = json.dumps(
        {
            'goal': goal,
            'contract': project.get('contract'),
            'source_revision': revision,
            'other_file_names': other_names,
        },
        ensure_ascii=False,
    )
    reference = sdk_reference(
        project.get('profile'),
        str(project.get('request', ''))
        + '\n'
        + str(project.get('requirements', {}).get('human_request', ''))
        + '\n'
        + '\n'.join(selected.values()),
    )
    return (
        header
        + '\n\n'
        + reference
        + '\nSOURCE FILES — literal UTF-8 text; copy exact source, never HTML entities:\n'
        + ''.join(
            '\n--- FILE ' + name + ' ---\n' + content + '\n--- END FILE ---\n' for name, content in selected.items()
        )
    )


def decode_response(value, files, *, allow_empty=False):
    # Generation and repair constrain only the root envelope to avoid the
    # local server's deep-schema FSM failure. Validate source patches locally
    # before any revision can be written, in addition to normal source checks.
    if (
        not isinstance(value, dict)
        or not {'summary'} <= set(value) <= {'summary', 'files', 'edits'}
        or not ({'files', 'edits'} & set(value))
        or not isinstance(value['summary'], str)
        or len(value['summary']) > 8000
    ):
        received = 'clés=' + repr(sorted(value))[:300] if isinstance(value, dict) else 'type=' + type(value).__name__
        raise ValueError(
            'Objet JSON summary/files/edits requis, avec summary texte (8000 caractères maximum). Reçu : ' + received
        )
    # Omitting the unused empty array is lossless. Unknown fields, missing
    # summaries and malformed patches still fail before any source is written.
    return decode_patch(value, files, allow_empty=allow_empty)


def model_output_format(initial=False):
    """Enforce only the envelope in the provider; validate source patches locally.

    Deep source/line schemas previously hit the provider's grammar FSM bug.
    This shallow schema rules out {}, without constraining source-language
    tokens or replacing the revision/path/content checks in decode_response.
    """
    files = {'type': 'array', 'items': {'type': 'object'}}
    edits = {'type': 'array', 'items': {'type': 'object'}}
    if initial:
        files['minItems'] = 1
        edits['maxItems'] = 0
    return {
        'type': 'json_schema',
        'json_schema': {
            'name': 'native_patch_envelope',
            'schema': {
                'type': 'object',
                'required': ['summary', 'files', 'edits'],
                'additionalProperties': False,
                'properties': {'summary': {'type': 'string', 'maxLength': 8000}, 'files': files, 'edits': edits},
            },
        },
    }


async def execute_repair(rid):
    """A constrained local-model response, with no tool calls or external effects."""
    import account_tools as account
    import agent_jobs
    import app as host
    import httpx

    run = agent_jobs.get_run(rid)
    agent_jobs.live[rid] = asyncio.current_task()
    pending = None
    try:
        with account.db() as c:
            scope = dict(c.execute('SELECT * FROM native_repair_scopes WHERE run=?', (rid,)).fetchone())
        user = {'id': run['owner'], '_agent_run': {'id': rid, 'kind': 'native_repair'}}
        guard(user, {'action': 'files', 'project': scope['project']})
        store = Store(account.DATA)
        files = store.files(run['owner'], scope['project'])
        p = store.status(run['owner'], scope['project'])
        # Keep compiler/entrypoint files first and retain a bounded source prompt.
        ordered = sorted(files, key=lambda n: (not n.lower().endswith(('.csproj', 'cmakelists.txt', 'cargo.toml')), n))
        selected = {}
        used = 0
        for name in ordered:
            content = files[name]
            if used + len(content) > 180000:
                continue
            selected[name] = content
            used += len(content)
        cfg = host.model_config()
        body = {
            'model': cfg['default'],
            'messages': [
                {
                    'role': 'system',
                    'content': 'You repair native Windows C++, Rust or C# projects. Return JSON only, with exactly three fields: summary (string), files (array), edits (array). Small repair example: {"summary":"Fix undefined function call","files":[],"edits":[{"path":"main.cpp","find":"wrong_call()","replace":"correct_call()"}]}. Full file example: {"summary":"Create source file","files":[{"path":"main.cpp","lines":["source line"]}],"edits":[]}. NEVER list the same path in files and edits. For an existing source file under 8000 characters needing several related fixes, prefer a complete rewrite of that file only in files. Multiline edits may use path/find_lines/replace_lines with literal line arrays instead of find/replace strings; never mix the two representations in one edit. Preserve all literal source backslash escapes; never double-encode a source block as a JSON string. For larger existing source code, PREFER small edits with path/find/replace: find must be exact unique source text including whitespace, edits applied sequentially. Do not HTML-escape quotes or concatenate source lines. For small configuration files (CMakeLists.txt, Cargo.toml, .csproj), ALWAYS return the complete file in files, without any edits on that same file. Set files=[] when edits suffice. Use files with lines arrays for initial generation, new files or necessary full rewrites; set edits=[] when unused. Never return unchanged files. For initial verified starter adaptation, if the human request is already covered, return files=[] and edits=[] with an honest summary; the controller will perform the first build. Preserve human requirements and application name. Never weaken or delete tests, replace logic with a stub, or claim a build passed. You may fix incorrect test setup sequences while preserving expected mathematical outcomes and coverage. Do not output tool calls. The trusted controller applies edits atomically to the exact source revision, then runs the compiler, tests and native GUI acceptance.',
                },
                {
                    'role': 'user',
                    'content': source_message(
                        run['goal'], p, p['revision'], selected, [n for n in files if n not in selected]
                    ),
                },
            ],
            'temperature': 0,
            'max_tokens': 32768,
            'thinking_token_budget': 8192,
            'chat_template_kwargs': {'enable_thinking': True},
            'response_format': model_output_format(initial=not files),
        }
        agent_jobs.mark(rid, 'running')
        async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
            pending = asyncio.create_task(
                client.post(
                    cfg['base_url'].rstrip('/') + '/chat/completions',
                    headers={'Authorization': 'Bearer ' + cfg['api_key']},
                    json=body,
                )
            )
            while not pending.done():
                await asyncio.wait({pending}, timeout=2)
                if agent_jobs.get_run(rid)['state'] not in ('starting', 'running') or agent_jobs.stopping:
                    raise asyncio.CancelledError()
                guard(user, {'action': 'files', 'project': scope['project']})
            response = await pending
            response.raise_for_status()
            result = response.json()
            choice = result['choices'][0]
        # Preserve provider usage on failure too, so truncation can be diagnosed
        # without dumping private source or model reasoning into diagnostics.
        usage = result.get('usage', {})
        with account.db() as c:
            c.execute('UPDATE agent_runs SET usage=? WHERE id=?', (json.dumps(usage), rid))
        if choice.get('finish_reason') == 'length':
            raise ValueError(
                'Correction tronquée : limite de sortie atteinte (max_tokens=32768, completion_tokens='
                + str(usage.get('completion_tokens', 'inconnu'))
                + '). Produis uniquement les declarations utilisees et les fichiers necessaires, sans longues listes de constantes inutiles.'
            )
        value = json.loads(choice['message'].get('content') or '')
        seed_adaptation = bool(p.get('source_seed') and p['build']['phase'] == 'Adaptation du socle natif')
        changes = decode_response(value, files, allow_empty=seed_adaptation)
        guard(user, {'action': 'update', 'project': scope['project'], 'files': changes})
        current = store.update(run['owner'], scope['project'], scope['expected_revision'], changes) if changes else p
        updated(user, scope['project'], current['revision'])
        agent_jobs.mark(
            rid,
            'completed',
            result=json.dumps(
                {'summary': value['summary'], 'changed_files': list(changes), 'revision': current['revision']},
                ensure_ascii=False,
            ),
            usage=json.dumps(result.get('usage', {})),
            finished=time.time(),
        )
    except (Exception, asyncio.CancelledError) as error:
        cancelled = isinstance(error, asyncio.CancelledError)
        if not cancelled:
            log.exception('Structured native repair failed')
        agent_jobs.mark(
            rid,
            'cancelled' if cancelled else 'failed',
            result='Correction interrompue' if cancelled else str(error)[:1000],
            finished=time.time(),
        )
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            try:
                await pending
            except asyncio.CancelledError:
                pass
        agent_jobs.live.pop(rid, None)


async def drive(data, project):
    import account_tools as account
    import agent_jobs

    if getattr(agent_jobs, 'stopping', False):
        return
    s = Store(data)
    with s.db() as c:
        flow = c.execute('SELECT * FROM native_flows WHERE project=?', (project,)).fetchone()
        if not flow:
            return
        flow = dict(flow)
        p = dict(c.execute('SELECT * FROM projects WHERE id=?', (project,)).fetchone())
    if flow['state'] not in ACTIVE:
        if flow.get('run'):
            with account.db() as c:
                c.execute(
                    "UPDATE agent_runs SET state='cancel_requested' WHERE id=? AND state IN ('starting','running')",
                    (flow['run'],),
                )
        return
    with account.db() as c:
        if (
            not c.execute('SELECT 1 FROM sessions WHERE id=? AND owner=?', (p['session'], p['owner'])).fetchone()
            or c.execute('SELECT 1 FROM admin_deletions WHERE owner=?', (p['owner'],)).fetchone()
        ):
            s.cancel(p['owner'], project)
            return
    current = s.status(p['owner'], project)
    b = current['build']
    if b and b['state'] == 'succeeded' and b['id'] == flow['last_build']:
        with s.db() as c:
            c.execute(
                "UPDATE native_flows SET state='succeeded',updated=? WHERE project=? AND generation=?",
                (time.time(), project, flow['generation']),
            )
        return
    if flow['deadline'] <= time.time():
        stop(data, p, flow, 'Limite totale de deux heures atteinte.')
        return
    if flow['state'] == 'building':
        if not b or b['state'] in ('queued', 'leased'):
            return
        if b['state'] == 'cancelled':
            s.cancel(p['owner'], project)
            return
        if flow['rounds'] >= flow['max_rounds']:
            stop(data, p, flow, 'Limite de ' + str(flow['max_rounds']) + ' corrections atteinte.')
            return
        with s.db() as c:
            c.execute(
                "UPDATE native_flows SET state='repairing',rounds=rounds+1,run=NULL,baseline_sha=?,expected_revision=?,updated=? WHERE project=? AND generation=? AND state='building'",
                (
                    fingerprint(s.files(p['owner'], project)),
                    current['revision'],
                    time.time(),
                    project,
                    flow['generation'],
                ),
            )
        return
    account_schema()
    if not flow['run']:
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute(
                "SELECT 1 FROM agent_runs WHERE kind='native_repair' AND state IN ('starting','running','cancel_requested','stopping') LIMIT 1"
            ).fetchone():
                return
            key = 'native-repair-' + project + '-' + flow['generation'] + '-' + str(flow['rounds'])
            old = c.execute(
                'SELECT id FROM agent_runs WHERE owner=? AND parent_session=? AND request_key=?',
                (p['owner'], p['session'], key),
            ).fetchone()
            rid = (
                old[0]
                if old
                else agent_jobs.record(
                    c, p['owner'], 'native_repair', p['session'], repair_goal(current, flow, b), key
                )[0]
            )
            c.execute(
                'INSERT OR IGNORE INTO native_repair_scopes VALUES (?,?,?,?,?)',
                (rid, p['owner'], project, flow['generation'], current['revision']),
            )
        with s.db() as c:
            c.execute(
                "UPDATE native_flows SET run=?,updated=? WHERE project=? AND generation=? AND state='repairing'",
                (rid, time.time(), project, flow['generation']),
            )
        phase = 'génération initiale des sources' if not s.files(p['owner'], project) else 'correction automatique'
        notice(
            p,
            flow,
            'attempt-' + str(flow['rounds']),
            '**'
            + p['title']
            + '** : '
            + phase
            + ' '
            + str(flow['rounds'])
            + '/'
            + str(flow['max_rounds'])
            + ' en cours ; compilation et ouverture Windows suivront. Tu peux annuler avec `/native cancel '
            + project
            + '`.',
        )
        r = agent_jobs.get_run(rid)
        if r['state'] == 'starting' and rid not in agent_jobs.live:
            task = asyncio.create_task(execute_repair(rid))
            agent_jobs.live[rid] = task
        return
    run = agent_jobs.get_run(flow['run'])
    if run['state'] in agent_jobs.ACTIVE:
        return
    if current['revision'] != flow['expected_revision']:
        with account.db() as c:
            scope = c.execute(
                'SELECT expected_revision FROM native_repair_scopes WHERE run=?', (flow['run'],)
            ).fetchone()
        if not scope or scope[0] != current['revision']:
            stop(data, p, flow, 'Les sources ont été modifiées pendant la correction.')
            return
    if run['state'] != 'completed':
        feedback = (
            'Correction du modèle interrompue : '
            + str(run.get('result', ''))[:1000]
            + '\nDiagnostic à corriger :\n'
            + (flow.get('reason') or b.get('diagnostic', ''))[-12000:]
        )
        with s.db() as c:
            c.execute(
                "UPDATE native_flows SET state='building',run=NULL,reason=?,updated=? WHERE project=? AND generation=?",
                (feedback, time.time(), project, flow['generation']),
            )
        return
    if fingerprint(s.files(p['owner'], project)) == flow['baseline_sha'] and not (
        current.get('source_seed') and b['phase'] == 'Adaptation du socle natif'
    ):
        stop(data, p, flow, 'Le modèle n’a produit aucune modification des sources ; relance identique interdite.')
        return
    try:
        s.build(p['owner'], project, expected_revision=current['revision'])
    except ValueError as error:
        # The next bounded correction receives server preflight errors as feedback.
        with s.db() as c:
            c.execute(
                "UPDATE native_flows SET state='building',run=NULL,reason=?,updated=? WHERE project=? AND generation=?",
                ('Prévalidation : ' + str(error), time.time(), project, flow['generation']),
            )


async def scheduler(data):
    account_schema()
    import agent_jobs

    while not agent_jobs.stopping:
        try:
            s = Store(data)
            with s.db() as c:
                ids = [
                    r[0]
                    for r in c.execute(
                        "SELECT project FROM native_flows WHERE state IN ('building','repairing','cancelled')"
                    )
                ]
            for project in ids:
                try:
                    await drive(data, project)
                except Exception:
                    log.exception('Automatic native repair cycle failed for %s', project)
        except Exception:
            log.exception('Automatic native repair scheduler failed')
        await asyncio.sleep(3)
