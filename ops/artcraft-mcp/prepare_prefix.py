"""Prepare an additive candidate installation; production files are unchanged."""

import json, shutil
from pathlib import Path

ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')
LIVE = Path('/home/arnaud/HERMES/tools/craft-pilot')
prefix = ROOT / 'prefix'
prefix.mkdir(exist_ok=True)
for name in ['bin', 'wordcraft', 'deckcraft', 'skills']:
    shutil.copytree(LIVE / name, prefix / name, dirs_exist_ok=True)
for name in ['bootstrap.py']:
    shutil.copy2(ROOT / name, prefix / name)
shutil.copy2(LIVE / 'run_plan.py', prefix / 'run_plan.py')
text = (
    (prefix / 'run_plan.py')
    .read_text()
    .replace(
        "if app not in ('wordcraft','deckcraft')",
        "if app not in {entry['id'] for entry in json.loads(Path('/opt/craft/apps-manifest.json').read_text())['apps']}",
    )
    .replace('Choose wordcraft/deckcraft and 1-100 steps', 'Choose an installed Craft app and 1-100 steps')
)
(prefix / 'run_plan.py').write_text(text)
packages = json.loads((ROOT / 'package-manifest.json').read_text())
inventory = json.loads((ROOT / 'mcp-inventory.json').read_text())
schemas = json.loads((LIVE / 'tool-schemas.json').read_text())
names = {
    'photocraft': 'PhotoCraft',
    'vectorcraft': 'VectorCraft',
    'filmcraft': 'FilmCraft',
    'lightcraft': 'LightCraft',
    'pdfcraft': 'PdfCraft',
    'effectcraft': 'EffectCraft',
    'anicraft': 'AniCraft',
    'designcraft': 'DesignCraft',
    'figcraft': 'FigCraft',
    'texturecraft': 'TextureCraft',
    'materialcraft': 'MaterialCraft',
    'soundcraft': 'SoundCraft',
    'cadcraft': 'CADCraft',
    'gridcraft': 'GridCraft',
    'craft-anything': 'Craft Anything',
    'wordcraft': 'WordCraft',
    'deckcraft': 'DeckCraft',
}
apps = []
for app in ['wordcraft', 'deckcraft'] + [p['app'] for p in packages]:
    if app in inventory:
        assert inventory[app]['status'] == 'READY'
        source = Path(next(p['binary'] for p in packages if p['app'] == app)).parent.parent
        shutil.copytree(source, prefix / app, dirs_exist_ok=True)
        schemas[app] = inventory[app]
        args = inventory[app]['args']
        args = [part.replace(str(ROOT / 'fixtures' / app), '/workspace') for part in args]
    else:
        args = ['mcp', '--automation-read-root', '/workspace', '--automation-write-root', '/workspace']
    apps.append({'id': app, 'name': names[app], 'command': '/opt/craft/' + app + '/bin/' + app + '-cli', 'args': args})
(prefix / 'apps-manifest.json').write_text(json.dumps({'version': 1, 'apps': apps}, indent=2))
(prefix / 'tool-schemas.json').write_text(json.dumps(schemas, indent=2))
print(
    'Candidate prefix ready:', len(apps), 'apps;', sum(len(i['tools']) for i in schemas.values()), 'discoverable tools'
)
