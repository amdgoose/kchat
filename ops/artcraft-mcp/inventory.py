"""Probe each official MCP server in a disposable workspace before deployment."""

import asyncio, json, os, time
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')


async def main():
    packages = json.loads((ROOT / 'package-manifest.json').read_text())
    registry = ROOT / 'registry'
    registry.mkdir(exist_ok=True)
    apps = [
        {'id': p['app'], 'name': p['app'], 'command': p['binary'], 'args': ['mcp']}
        for p in packages
        if p['status'] == 'VERIFIED'
    ]
    (registry / 'apps.json').write_text(json.dumps({'version': 1, 'apps': apps}))
    inventory = {}
    for item in apps:
        app = item['id']
        workspace = ROOT / 'fixtures' / app
        workspace.mkdir(parents=True, exist_ok=True)
        args = ['mcp', '--automation-read-root', str(workspace), '--automation-write-root', str(workspace)]
        if app in {'filmcraft', 'lightcraft', 'cadcraft', 'gridcraft'}:
            args = ['mcp']
        if app == 'craft-anything':
            args = ['mcp', '--restricted']
        home = ROOT / 'isolated-home' / app
        home.mkdir(parents=True, exist_ok=True)
        params = StdioServerParameters(
            command=item['command'],
            args=args,
            cwd=str(workspace),
            env={
                **os.environ,
                'HOME': str(home),
                'CRAFT_MCP_DIR': str(registry),
                'XDG_CONFIG_HOME': str(home / 'config'),
                'XDG_DATA_HOME': str(home / 'data'),
                'XDG_CACHE_HOME': str(home / 'cache'),
                'WORDCRAFT_REGION': 'fr-FR',
            },
        )
        started = time.monotonic()
        try:
            with (ROOT / (app + '-mcp-stderr.log')).open('w') as errors:
                async with asyncio.timeout(25), stdio_client(params, errlog=errors) as (read, write):
                    async with ClientSession(read, write) as session:
                        info = await session.initialize()
                        tools = (await session.list_tools()).tools
                        inventory[app] = {
                            'status': 'READY',
                            'args': args,
                            'server': info.model_dump(mode='json'),
                            'tools': [t.model_dump(mode='json') for t in tools],
                            'seconds': round(time.monotonic() - started, 3),
                        }
                        print(app, 'READY', len(tools), 'tools:', ','.join(t.name for t in tools), flush=True)
        except Exception as e:
            inventory[app] = {
                'status': 'FAILED',
                'error': repr(e),
                'stderr': (ROOT / (app + '-mcp-stderr.log')).read_text()[-1500:],
            }
            print(app, 'FAILED', repr(e), inventory[app]['stderr'][-400:], flush=True)
        (ROOT / 'mcp-inventory.json').write_text(json.dumps(inventory, indent=2))


asyncio.run(main())
