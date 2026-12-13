import asyncio, json, os, time
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path('/workspace')
home = Path('/tmp/home')
home.mkdir(exist_ok=True)
registry = home / 'craft-mcp'
registry.mkdir(exist_ok=True)
(registry / 'apps.json').write_bytes(Path('/opt/craft/apps-manifest.json').read_bytes())
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / 'config'),
    XDG_DATA_HOME=str(home / 'data'),
    XDG_CACHE_HOME=str(home / 'cache'),
    CRAFT_MCP_DIR=str(registry),
)


async def main():
    queries = [
        ('filmcraft', 'command_list', {'filter': 'file.new'}),
        ('filmcraft', 'command_list', {'filter': 'save'}),
        ('effectcraft', 'list_commands', {'filter': 'comp.new', 'schemas': True}),
        ('anicraft', 'anicraft_commands', {'query': 'draw.rect'}),
        ('anicraft', 'anicraft_commands', {'query': 'file.save'}),
        ('designcraft', 'list_commands', {'filter': 'frame'}),
        ('cadcraft', 'list_commands', {'filter': 'line'}),
        ('craft-anything', 'core_session_show', {}),
    ]
    params = StdioServerParameters(
        command='/opt/craft/bin/craft-ai-mcp', args=['--stdio'], env=dict(os.environ), cwd='/workspace'
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for app, tool, args in queries:
                try:
                    r = await session.call_tool(
                        'craft_call_tool', {'app': app, 'tool': tool, 'arguments': args, 'timeoutSeconds': 30}
                    )
                    value = '\n'.join(c.text for c in r.content if c.type == 'text')
                    (ROOT / (app + '-' + tool + '.json')).write_text(value)
                    print(app, tool, value[:4500], flush=True)
                except Exception as e:
                    print(app, tool, 'ERROR', str(e)[:600], flush=True)


asyncio.run(main())
