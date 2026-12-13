"""Provision the server-managed Craft pilot inside one private Hermes home."""

import json
import hashlib
from pathlib import Path
import shutil


def provision(home):
    import yaml

    home = Path(home)
    registry = home / 'craft-mcp'
    registry.mkdir(parents=True, exist_ok=True)
    apps = json.loads(Path('/opt/craft/apps-manifest.json').read_text())['apps']
    registry_file = registry / 'apps.json'
    previous = json.loads(registry_file.read_text()) if registry_file.exists() else {'version': 1, 'apps': []}
    managed = {a['id']: a for a in apps}
    merged = []
    for entry in previous['apps']:
        replacement = managed.pop(entry['id'], None)
        merged.append(replacement if replacement and str(entry.get('command', '')).startswith('/opt/craft/') else entry)
    merged.extend(managed.values())
    updated = {'version': 1, 'apps': merged}
    if updated != previous or not registry_file.exists():
        temporary = registry_file.with_suffix('.tmp')
        temporary.write_text(json.dumps(updated))
        temporary.chmod(0o600)
        temporary.replace(registry_file)
    config = home / 'config.yaml'
    cfg = yaml.safe_load(config.read_text()) or {}
    servers = cfg.setdefault('mcp_servers', {})
    if 'kchat-craft' not in servers:
        servers['kchat-craft'] = {
            'command': '/opt/craft/bin/craft-ai-mcp',
            'args': ['--stdio'],
            'env': {
                'CRAFT_MCP_DIR': str(registry),
                'XDG_CONFIG_HOME': str(home / 'craft-preferences'),
                'WORDCRAFT_REGION': 'fr-FR',
            },
            'timeout': 120,
        }
        config.write_text(yaml.safe_dump(cfg, sort_keys=False))
        config.chmod(0o600)
    for source in Path('/opt/craft/skills').rglob('*'):
        if not source.is_file():
            continue
        target = home / 'skills/craft' / source.relative_to('/opt/craft/skills')
        previous = {
            'deckcraft/SKILL.md': {
                'af57d816172fc0ff05b55864879ccac43233ae62d966f5758ed20cf375cd9617',
                '4bea9534b891613f11c696f46ee959af17b174b8d9e9ab8c226f13f6113ba04a',
                '522aee20630daab699a3e709bffa351d5b438b552ae5161a864c86d061c2ea76',
            }
        }
        prior = previous.get(source.relative_to('/opt/craft/skills').as_posix(), set())
        unchanged_managed = target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() in prior
        if not target.exists() or unchanged_managed:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


if __name__ == '__main__':
    provision('/tmp/home/.hermes')
