"""Reject malformed Craft envelopes before they become silent no-op MCP calls."""

import json
from functools import lru_cache
from pathlib import Path
import jsonschema

PREFIX = 'mcp__kchat_craft__'


@lru_cache(maxsize=1)
def schemas():
    data = json.loads(Path('/home/arnaud/HERMES/tools/craft-pilot/tool-schemas.json').read_text())
    return {app: {tool['name']: tool['inputSchema'] for tool in info['tools']} for app, info in data.items()}


def validate(name, args):
    if not name.startswith(PREFIX):
        return
    tool = name.removeprefix(PREFIX)
    fields = {
        'craft_list_apps': set(),
        'craft_find_tools': {'app', 'query', 'limit'},
        'craft_describe_tool': {'app', 'tool'},
        'craft_call_tool': {'app', 'tool', 'arguments', 'timeoutSeconds'},
    }
    if tool not in fields or not isinstance(args, dict):
        raise ValueError('Outil Craft ou paramètres invalides.')
    unexpected = set(args) - fields[tool]
    if unexpected:
        raise ValueError(
            'Paramètres Craft mal imbriqués : '
            + ', '.join(sorted(unexpected))
            + '. Pour appeler un outil : args={app:"wordcraft",tool:"type_text",arguments:{text:"...",paragraphs:true}}. Tous les paramètres de l’application, y compris doc/query, vont dans arguments.'
        )
    if tool == 'craft_list_apps':
        return
    app = args.get('app')
    if app not in schemas():
        raise ValueError('Application Craft absente : consulte craft_list_apps puis utilise son identifiant exact.')
    if tool == 'craft_find_tools':
        if not isinstance(args.get('query'), str):
            raise ValueError('craft_find_tools attend query texte.')
        return
    target = args.get('tool')
    if target not in schemas()[app]:
        raise ValueError('Outil absent de cette version : cherche avec craft_find_tools en précisant app.')
    if tool == 'craft_describe_tool':
        return
    if target.startswith('ui_') or target in {
        'screenshot',
        'click',
        'key',
        'pointer',
        'select_tool',
        'call_app',
        'inspect_ui',
        'pointer_gesture',
        'press_key',
        'answer_dialog',
        'invoke_menu',
        'open_panel',
        'drag',
        'menu_list',
        'dialog_set',
        'dialog_confirm',
        'dialog_cancel',
        'wait_for_changes',
    }:
        raise ValueError(
            'Cet outil attend une fenêtre native. Sur ce serveur utilise inspect, render ou export headless.'
        )
    parameters = args.get('arguments', {})
    schema = {**schemas()[app][target], 'additionalProperties': False}
    try:
        jsonschema.validate(parameters, schema)
    except jsonschema.ValidationError as e:
        raise ValueError(
            'Paramètres '
            + target
            + ' invalides : '
            + e.message
            + '. Lis craft_describe_tool ; tous ces paramètres vont dans arguments.'
        ) from None
    if target == 'list_commands':
        query = parameters.get('query' if app == 'wordcraft' else 'filter', parameters.get('search', ''))
        if not isinstance(query, str) or not query.strip():
            raise ValueError(
                'list_commands exige une recherche ciblée pour éviter un catalogue énorme : arguments={query:"table"} pour WordCraft, ou arguments={filter:"chart"} pour DeckCraft.'
            )
