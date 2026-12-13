"""Bounded views of the private runtime catalogue; full schemas only on describe."""

import re


def parameters(payload):
    action = payload.get('action', 'call')
    nested = payload.get('args', {})
    if not isinstance(nested, dict):
        nested = {}
    query = payload.get('query', nested.get('query', ''))
    if not isinstance(query, str) or len(query) > 300:
        raise ValueError('Recherche de catalogue : query doit être un texte de 1 à 300 caractères.')
    if action == 'search' and not query.strip():
        raise ValueError(
            'Pour search, fournis query au premier niveau, par exemple {action: search, query: image download}. Utilise catalog pour parcourir tous les outils.'
        )
    names = payload.get('names', nested.get('names', []))
    if action == 'describe' and (
        not isinstance(names, list) or not 1 <= len(names) <= 10 or any(not isinstance(n, str) for n in names)
    ):
        raise ValueError('describe attend names : 1 à 10 noms exacts.')
    offset = payload.get('offset', 0)
    limit = payload.get('limit', 20 if action == 'search' else 40)
    if not isinstance(offset, int) or offset < 0 or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError('Pagination : offset >= 0 et limit entre 1 et 50.')
    return action, query.strip(), names, offset, limit


def view(raw, payload):
    action, query, names, offset, limit = parameters(payload)
    tools = raw.get('tools', [])
    if action == 'describe':
        selected = [t for t in tools if t['name'] in names]
        return {
            'tools': selected,
            'not_found': [n for n in names if n not in {t['name'] for t in selected}],
            'scope': 'private_account_runtime',
        }
    terms = set(re.findall(r'\w+', query.lower().replace('_', ' ')))

    def score(tool):
        schema = tool.get('schema', {})
        name = tool['name'].lower()
        words = set(re.findall(r'\w+', (name + ' ' + schema.get('description', '')).lower().replace('_', ' ')))
        return 100 * int(name == query.lower()) + len(terms & words)

    selected = [t for t in tools if not terms or score(t) > 0]
    selected.sort(key=lambda t: (-score(t), t['name']))
    page = []
    for tool in selected[offset : offset + limit]:
        schema = tool.get('schema', {})
        page.append(
            {
                'name': tool['name'],
                'toolset': tool.get('toolset'),
                'available': tool.get('available', False),
                'description': schema.get('description', '')[:240],
                'required': schema.get('parameters', {}).get('required', []),
            }
        )
    return {
        'tools': page,
        'total': len(selected),
        'offset': offset,
        'next_offset': offset + len(page) if offset + len(page) < len(selected) else None,
        'scope': 'private_account_runtime',
        'instruction': 'Catalogue compact. Pour les schémas complets : action=describe avec names. available=false signale des prérequis manquants ; ne prétends pas que ces outils sont prêts. Un ancien échec ne diagnostique pas le présent tour.',
    }
