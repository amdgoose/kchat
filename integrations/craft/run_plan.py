"""Execute a preflighted sequence through the official Craft MCP gateway.

Each invocation owns its document session. Save all desired files in that plan.
"""

import asyncio, json, os, sys
from pathlib import Path
import jsonschema
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def inside(value):
    p = Path(value).resolve()
    if not p.is_relative_to('/workspace'):
        raise ValueError('Plan and output must be inside /workspace')
    return p


def column_arguments(app, tool, args):
    if app != 'deckcraft' or tool != 'add_slide' or not {'body_left', 'body_right'} & set(args):
        return args, None
    if 'body' in args or not all(
        isinstance(args.get(key), str) and args[key].strip() for key in ('body_left', 'body_right')
    ):
        raise ValueError('For a two-column plan slide supply nonempty body_left AND body_right, without body.')
    return {k: v for k, v in args.items() if k not in ('body_left', 'body_right')}, (
        args['body_left'],
        args['body_right'],
    )


def column_targets(slide):
    # Never put content into a small rubric/date/footer placeholder.
    candidates = [
        s
        for s in slide.get('shapes', [])
        if s.get('placeholder') in ('body', 'obj')
        and isinstance(s.get('box'), list)
        and len(s['box']) == 4
        and s['box'][2] > 0
        and s['box'][3] > 80
    ]
    if len(candidates) != 2:
        raise ValueError(
            'The chosen layout must have exactly two large content placeholders. Use inspect_slide and set_text for a different layout.'
        )
    return sorted(candidates, key=lambda s: s['box'][0])


async def run(path):
    path = inside(path)
    if path.stat().st_size > 2_000_000:
        raise ValueError('Plan exceeds 2 MB')
    plan = json.loads(path.read_text())
    if not isinstance(plan, dict) or set(plan) - {'app', 'steps'}:
        raise ValueError('Expected {app,steps}')
    app = plan.get('app')
    steps = plan.get('steps')
    if (
        app not in {entry['id'] for entry in json.loads(Path('/opt/craft/apps-manifest.json').read_text())['apps']}
        or not isinstance(steps, list)
        or not 1 <= len(steps) <= 100
    ):
        raise ValueError('Choose an installed Craft app and 1-100 steps')
    env = {
        **os.environ,
        'CRAFT_MCP_DIR': '/tmp/home/.hermes/craft-mcp',
        'XDG_CONFIG_HOME': '/tmp/home/.hermes/craft-preferences',
        'WORDCRAFT_REGION': 'fr-FR',
    }
    params = StdioServerParameters(command='/opt/craft/bin/craft-ai-mcp', args=['--stdio'], env=env)
    results = []

    def unpack(r):
        text = '\n'.join(c.text for c in r.content if c.type == 'text')
        if getattr(r, 'isError', getattr(r, 'is_error', False)):
            raise ValueError(text)
        try:
            return json.loads(text)
        except ValueError:
            return text

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            schemas = {}
            # Validate the entire plan before its first mutation; never silently drop arguments.
            for step in steps:
                if not isinstance(step, dict) or set(step) - {'tool', 'arguments'}:
                    raise ValueError('Each step contains only tool and arguments')
                tool = step.get('tool')
                args = step.get('arguments', {})
                args, _ = column_arguments(app, tool, args)
                if app == 'deckcraft' and tool == 'render_slide':
                    raise ValueError(
                        'render_slide returns an inline MCP image, not a saved PNG. In a JSON plan use export with arguments={format:"png",path:"/workspace/slide-1.png",slide:0,scale:1}; then inspect the exported image. No plan edits have been applied.'
                    )
                if tool not in schemas:
                    schema = unpack(await s.call_tool('craft_describe_tool', {'app': app, 'tool': tool}))['inputSchema']
                    schemas[tool] = {**schema, 'additionalProperties': False}
                jsonschema.validate(args, schemas[tool])
            for index, step in enumerate(steps):
                try:
                    parameters, columns = column_arguments(app, step['tool'], step.get('arguments', {}))
                    result = unpack(
                        await s.call_tool(
                            'craft_call_tool',
                            {'app': app, 'tool': step['tool'], 'arguments': parameters, 'timeoutSeconds': 60},
                        )
                    )
                    # Some application errors are structured in a successful MCP envelope.
                    if isinstance(result, dict) and (result.get('error') or result.get('success') is False):
                        raise ValueError(str(result))
                    if columns:
                        slide = unpack(
                            await s.call_tool(
                                'craft_call_tool',
                                {
                                    'app': app,
                                    'tool': 'inspect_slide',
                                    'arguments': {'index': result['index']},
                                    'timeoutSeconds': 60,
                                },
                            )
                        )
                        targets = column_targets(slide)
                        for target, content in zip(targets, columns):
                            written = unpack(
                                await s.call_tool(
                                    'craft_call_tool',
                                    {
                                        'app': app,
                                        'tool': 'set_text',
                                        'arguments': {'id': target['id'], 'text': content},
                                        'timeoutSeconds': 60,
                                    },
                                )
                            )
                            if isinstance(written, dict) and (written.get('error') or written.get('success') is False):
                                raise ValueError(str(written))
                        result = {**result, 'columns_filled': 2}
                    results.append({'step': index, 'tool': step['tool'], 'result': result})
                except Exception as e:
                    report = {
                        'success': False,
                        'failed_step': index,
                        'error': str(e),
                        'completed': results,
                        'instruction': 'Inspect saved files; do not replay uncertain edits automatically.',
                    }
                    path.with_suffix('.result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
                    raise
    observations = [r for r in results if r['tool'] in {'get_text', 'inspect_document', 'inspect_slide'}]
    report = {'success': True, 'steps_completed': len(results), 'observations': observations, 'results': results}
    output = path.with_suffix('.result.json')
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    compact = []
    for observation in observations:
        value = observation['result']
        if isinstance(value, dict) and observation['tool'] == 'inspect_slide':
            value = {key: value[key] for key in ('index', 'id', 'title', 'layout') if key in value}
            value['shapes'] = [
                {key: shape[key] for key in ('id', 'name', 'placeholder', 'box', 'text') if key in shape}
                for shape in observation['result'].get('shapes', [])
            ]
        elif app == 'deckcraft' and isinstance(value, dict) and observation['tool'] == 'inspect_document':
            original = value
            value = {
                key: original[key]
                for key in ('title', 'path', 'slideSize', 'size', 'width', 'height', 'theme', 'fonts', 'layouts')
                if key in original
            }
            value['slides'] = [
                {key: slide[key] for key in ('index', 'id', 'title', 'layout') if key in slide}
                for slide in original.get('slides', [])
            ]
        compact.append({'tool': observation['tool'], 'result': value})
    summary = {'success': True, 'steps_completed': len(results), 'report': str(output), 'observations': compact}
    if len(json.dumps(summary, ensure_ascii=False)) > 18000:
        summary['observations'] = []
        summary['observations_in_report'] = True
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    try:
        asyncio.run(run(sys.argv[1]))
    except Exception as e:

        def details(error):
            if isinstance(error, BaseExceptionGroup):
                return '; '.join(details(item) for item in error.exceptions)
            return str(error)

        print(json.dumps({'success': False, 'error': details(e)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
