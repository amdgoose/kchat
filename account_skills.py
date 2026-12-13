"""Complete public Hermes catalog; skill loading uses the owner's native runtime."""

from functools import lru_cache
from pathlib import Path
import json
import time
import hermes_yaml as yaml
import account_tools as account

CORE = Path('/home/arnaud/.hermes/hermes-agent')
ROOTS = {
    'bundled': CORE / 'skills',
    'optional': CORE / 'optional-skills',
    'craft': Path('/home/arnaud/HERMES/tools/craft-pilot/skills'),
}
ALIASES = {
    'action-items': 'document-to-action-items',
    'meeting-notes': 'meeting-action-items',
    'weekly-planning': 'weekly-review-planning',
    'citations': 'grounded-citations',
    'research': 'arxiv',
    'web-design': 'popular-web-designs',
    'writing': 'humanizer',
    'debugging': 'systematic-debugging',
    'code-review': 'requesting-code-review',
}


@lru_cache(maxsize=4)
def public_catalog(epoch):
    entries = []
    for source, root in ROOTS.items():
        for file in sorted(root.rglob('SKILL.md')):
            if not file.resolve().is_relative_to(root.resolve()):
                continue
            text = file.read_text(errors='replace')
            info = {}
            if text.startswith('---'):
                try:
                    info = yaml.safe_load(text.split('---', 2)[1]) or {}
                except yaml.YAMLError:
                    pass
            if not isinstance(info, dict):
                info = {}
            relative = str(file.parent.relative_to(root))
            entries.append(
                {
                    'id': source + '/' + relative,
                    'name': str(info.get('name', file.parent.name)),
                    'description': str(info.get('description', '')),
                    'source': source,
                    'category': relative.split('/')[0],
                    'metadata': info.get('metadata') or {},
                    'directory': str(file.parent),
                    'runtime_path': '/tmp/home/.hermes/skills/' + source + '/' + relative,
                }
            )
    return entries


def catalog(owner=None):
    return list(public_catalog(int(time.time() // 300)))


def public_entry(entry):
    return {key: value for key, value in entry.items() if key != 'directory'}


def read(args, native):
    account.identity(native)
    name = args.get('name')
    if name:
        import sandbox_tools

        target = ALIASES.get(str(name), str(name))
        file = str(args.get('file', args.get('file_path', 'SKILL.md')))
        result = sandbox_tools.hermes(
            {'action': 'call', 'name': 'skill_view', 'args': {'name': target, 'file_path': file}}, native
        )
        if result.get('success') is not False and not result.get('error'):
            return result
        matches = [
            entry
            for entry in catalog()
            if entry['name'] == target or entry['id'] == target or entry['id'].split('/', 1)[1] == target
        ]
        if len(matches) != 1:
            return result
        entry = matches[0]
        root = Path(entry['directory']).resolve()
        path = (root / file).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size > 500000:
            raise ValueError('Fichier de skill invalide.')
        return {
            'skill': public_entry(entry),
            'text': path.read_text(),
            'native_prerequisite': result,
            'instruction': 'Guide public complet. Le chargeur natif signale un prérequis ; ne prétends pas exécuter une application absente ou non connectée.',
        }
    entries = catalog()
    query = str(args.get('query', '')).casefold()
    category = args.get('category')
    if category:
        entries = [entry for entry in entries if entry['category'] == category]
    if query:
        entries = [
            entry
            for entry in entries
            if query
            in (
                entry['id'] + ' ' + entry['description'] + ' ' + json.dumps(entry['metadata'], ensure_ascii=False)
            ).casefold()
        ]
    return {
        'total': len(catalog()),
        'matches': len(entries),
        'guides': [public_entry(entry) for entry in entries],
        'instruction': 'Catalogue officiel complet, y compris les skills optionnelles. Charge les instructions et références à la demande. Les scripts existent dans le runtime privé ; les logiciels et comptes externes restent requis quand le guide le prévoit.',
    }
