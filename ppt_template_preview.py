import asyncio, json, os
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    config = json.loads(Path('/input/params.json').read_text())
    params = StdioServerParameters(
        command='/opt/craft/deckcraft/bin/deckcraft-cli',
        args=['mcp', '--automation-read-root', '/input', '--automation-write-root', '/output'],
        env={**os.environ, 'XDG_CONFIG_HOME': '/tmp/craft', 'HOME': '/tmp'},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            async def call(tool, args):
                result = await session.call_tool(tool, args)
                if getattr(result, 'isError', getattr(result, 'is_error', False)):
                    raise ValueError('Preview tool failed')

            await call('open_presentation', {'path': config['file']})
            if not config['slides']:
                await call('add_slide', {'layout': config['layout'], 'title': config['reference'], 'body': ''})
            await call('export', {'format': 'png', 'path': '/output/preview.png', 'slide': 0, 'scale': 0.7})


asyncio.run(main())
