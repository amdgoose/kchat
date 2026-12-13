"""Install verified headless apps and migrate private registries at the next start."""

import hashlib, json, os, py_compile, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')
LIVE = Path('/home/arnaud/HERMES/tools/craft-pilot')
APP = LIVE.parent / 'kchat'
sys.path.insert(0, '/home/arnaud/HERMES/ops/kchat-regression')
from common import config, atomic
from runner import runtime, healthy_idle, Deferred

cfg = config()
app, _ = runtime(cfg)
try:
    healthy_idle(cfg, app)
except Deferred as error:
    print('DEFERRED:', error)
    sys.exit(75)
with app.db() as db:
    assert not db.execute(
        "SELECT 1 FROM agent_runs WHERE state IN ('starting','running','cancel_requested','stopping') LIMIT 1"
    ).fetchone(), 'An account agent is active'
    owners = {
        hashlib.sha256(row['id'].encode()).hexdigest()[:24]: row['id'] for row in db.execute('SELECT id FROM users')
    }
containers = subprocess.check_output(
    ['docker', 'ps', '--filter', 'label=kchat.private-tools=1', '--format', '{{.Names}}'], text=True
).split()
import runtime_state

for container in containers:
    owner = owners.get(container.removeprefix('kchat-box-'))
    assert owner, 'Unknown private runtime; defer deployment'

    def rpc(kind):
        process = subprocess.run(
            ['docker', 'exec', '-i', container, 'python', '-I', '-S', '/opt/worker.py', 'call'],
            input=json.dumps({'kind': kind}).encode(),
            capture_output=True,
            check=True,
            timeout=120,
        )
        return json.loads(process.stdout)

    activity = rpc('native_activity')
    assert not activity.get('running') and not activity.get('error'), 'Private runtime active'
    runtime_state.save(owner, rpc('state_export'))
reports = json.loads((ROOT / 'smoke-results.json').read_text())
validation = json.loads((ROOT / 'output-validation.json').read_text())
assert len(reports) == 17 and all(x['status'] == 'PASS' for x in reports.values()) and len(validation) == 17
prefix = ROOT / 'prefix'
backup = ROOT / 'deployment-backup'
backup.mkdir(exist_ok=True, mode=0o700)
souls = [APP / 'SOUL.md', cfg['profile'] / 'SOUL.md']
guard = APP / 'craft_tools.py'
targets = [
    LIVE / 'bootstrap.py',
    LIVE / 'run_plan.py',
    LIVE / 'apps-manifest.json',
    LIVE / 'tool-schemas.json',
    LIVE / 'release-manifest.json',
    guard,
    *souls,
]
originals = {path: path.read_bytes() if path.exists() else None for path in targets}
for index, (path, data) in enumerate(originals.items()):
    if data is not None:
        (backup / (str(index) + '-' + path.name)).write_bytes(data)
packages = json.loads((ROOT / 'package-manifest.json').read_text())
new_ids = [p['app'] for p in packages]
for app_id in new_ids:
    destination = LIVE / app_id
    assert not destination.exists(), 'Unexpected pre-existing application: ' + app_id
    shutil.copytree(prefix / app_id, destination)
    shutil.copytree(prefix / 'skills' / app_id, LIVE / 'skills' / app_id)
schemas = json.loads((LIVE / 'tool-schemas.json').read_text())
candidate = json.loads((prefix / 'tool-schemas.json').read_text())
schemas.update({app_id: candidate[app_id] for app_id in new_ids})
releases = json.loads((LIVE / 'release-manifest.json').read_text())
releases.extend(
    {
        'repo': p['app'],
        'version': p['version'],
        'package': p['package'],
        'sha256': p['sha256'],
        'release_url': p['release_url'],
    }
    for p in packages
)
addition = """## Suite Craft : applications headless
La suite Craft est disponible dans le runtime privé : WordCraft, DeckCraft, PhotoCraft, VectorCraft, FilmCraft, LightCraft, PdfCraft, EffectCraft, AniCraft, DesignCraft, FigCraft, TextureCraft, MaterialCraft, SoundCraft, CADCraft, GridCraft et Craft Anything.
Pour une demande explicite de l’une de ces applications, charge sa skill avec kchat_skills (identifiant en minuscules : photocraft, gridcraft, pdfcraft, craft-anything, etc.). Le guide donne la recette vérifiée et les particularités de ses chemins. Utilise kchat_hermes search query=craft puis la passerelle MCP privée : craft_list_apps, craft_find_tools, craft_describe_tool, craft_call_tool. Tous les paramètres métier sont dans arguments ; limite les recherches à l’application pertinente et à 8 outils. Il n’y a que quatre outils de passerelle à découvrir : ne charge pas tout le catalogue des applications.
Une demande explicite de Craft choisit ce moteur pour le livrable et ses corrections, y compris PDF ; les autres demandes de PDF gardent kchat_document. Préserve les modèles PowerPoint nommés (AMD1, etc.) avec la skill deckcraft. Les outils de fenêtre ne sont pas disponibles : utilise les outils de contenu, inspect, render et export headless. Travaille dans /workspace et joins les vrais fichiers par kchat_workspace export. Les formats et canaux de livraison restent ceux demandés. Les applications s’exécutent dans le conteneur privé, sans GPU ni réseau direct. Craft Anything est en mode restricted ; aucun moteur IA externe ou contrôle d’appareil n’est ajouté. Ne prétends pas avoir exécuté une fonction indisponible.
"""
try:
    for path in targets:
        assert (path.read_bytes() if path.exists() else None) == originals[path], 'Concurrent source change'
    shutil.copy2(prefix / 'bootstrap.py', LIVE / 'bootstrap.py')
    shutil.copy2(prefix / 'run_plan.py', LIVE / 'run_plan.py')
    shutil.copy2(prefix / 'apps-manifest.json', LIVE / 'apps-manifest.json')
    (LIVE / 'tool-schemas.json').write_text(json.dumps(schemas, indent=2))
    (LIVE / 'release-manifest.json').write_text(json.dumps(releases, indent=2))
    source = guard.read_text()
    old_error = "Choisis app=wordcraft ou deckcraft pour ce pilote."
    assert old_error in source
    source = source.replace(
        old_error, 'Application Craft absente : consulte craft_list_apps puis utilise son identifiant exact.'
    )
    source = source.replace(
        "if target in {'screenshot','click','key','ui_inspect','pointer','select_tool','call_app'}:",
        "if target.startswith('ui_') or target in {'screenshot','click','key','pointer','select_tool','call_app','inspect_ui','pointer_gesture','press_key','answer_dialog','invoke_menu','open_panel','drag','menu_list','dialog_set','dialog_confirm','dialog_cancel','wait_for_changes'}:",
    )
    source = source.replace(
        "parameters.get('query' if app=='wordcraft' else 'filter','')",
        "parameters.get('query' if app=='wordcraft' else 'filter',parameters.get('search',''))",
    )
    guard.write_text(source)
    for soul in souls:
        text = soul.read_text()
        marker = '## Pilote Craft : documents et présentations'
        assert text.count(marker) == 1
        start = text.index(marker)
        end = text.find('\n## ', start + len(marker))
        soul.write_text(text[:start] + addition + (text[end:] if end >= 0 else ''))
    for path in [LIVE / 'bootstrap.py', LIVE / 'run_plan.py', guard]:
        py_compile.compile(str(path), doraise=True)
    subprocess.run(
        ['systemctl', '--user', 'restart', 'kchat-tools.service', 'kchat-web.service'], check=True, timeout=90
    )
    import httpx

    for _ in range(30):
        try:
            assert all(
                httpx.get('http://127.0.0.1:' + str(port) + '/health', timeout=3, trust_env=False).status_code == 200
                for port in [9120, 9121]
            )
            break
        except Exception:
            time.sleep(0.5)
    else:
        raise RuntimeError('KChat services did not become healthy')
except BaseException:
    for path, data in originals.items():
        if data is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(data)
    subprocess.run(['systemctl', '--user', 'restart', 'kchat-tools.service', 'kchat-web.service'], timeout=90)
    raise
atomic(
    ROOT / 'deployment.json',
    {
        'status': 'DEPLOYED',
        'apps': 17,
        'new_apps': new_ids,
        'native_tools_discoverable': sum(len(x['tools']) for x in schemas.values()),
        'top_level_gateway_tools': 4,
        'saved_private_runtimes': len(containers),
        'restarted_services': ['kchat-tools.service', 'kchat-web.service'],
        'models_restarted': False,
        'deployed_at': time.time(),
        'changed_sha256': {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in targets},
    },
)
print('Deployed 17 headless Craft applications with private MCP discovery; KChat services healthy; models unchanged.')
