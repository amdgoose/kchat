"""Avoid compressing an entire private profile after a read-only tool call."""

READ_ONLY_TOOLS = frozenset(
    {'read_file', 'search_files', 'list_directory', 'find_files', 'skill_view', 'skills_list', 'session_search'}
)
CRAFT_DISCOVERY = frozenset(
    {'mcp__kchat_craft__craft_list_apps', 'mcp__kchat_craft__craft_find_tools', 'mcp__kchat_craft__craft_describe_tool'}
)
CRAFT_INSPECT = frozenset({'inspect_document', 'inspect_slide', 'get_text', 'list_commands'})


def needed(kind, args, result):
    if not isinstance(result, dict):
        return True
    if result.get('stale_write_blocked'):
        return False
    if kind == 'file':
        return args.get('action') not in ('read', 'list', 'export')
    if kind == 'native_catalog':
        return False
    if kind in ('native', 'native_original') and args.get('name') in READ_ONLY_TOOLS:
        return False
    if kind in ('native', 'native_original'):
        name = args.get('name')
        parameters = args.get('args', {})
        if name in CRAFT_DISCOVERY:
            return False
        if (
            name == 'mcp__kchat_craft__craft_call_tool'
            and isinstance(parameters, dict)
            and parameters.get('tool') in CRAFT_INSPECT
        ):
            return False
    return True
