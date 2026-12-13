"""Account-isolated FilmCraft montage, with context handles for audio crossfades."""

import asyncio, json, os
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TICKS_PER_FRAME = 254016000000 // 24


async def main():
    root = Path('/workspace')
    manifest = json.loads((root / 'manifest.json').read_text())
    clips = manifest['segments']
    if not 2 <= len(clips) <= 20:
        raise ValueError('Expected 2–20 seven-second segments')
    media = []
    for i, clip in enumerate(clips):
        # fromItems uses the first source in full; its normalized 168-frame clip
        # prevents the model's extra final frame from shifting every later cut.
        path = (root / clip['canonical'] if i == 0 else root / clip['media']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Missing private segment')
        media.append(str(path))
    trace = []
    env = {
        **os.environ,
        'CRAFT_MCP_DIR': '/tmp/home/.hermes/craft-mcp',
        'XDG_CONFIG_HOME': '/tmp/home/.hermes/craft-preferences',
    }
    params = StdioServerParameters(command='/opt/craft/bin/craft-ai-mcp', args=['--stdio'], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            async def call(tool, arguments):
                raw = await session.call_tool(
                    'craft_call_tool',
                    {
                        'app': 'filmcraft',
                        'tool': tool,
                        'arguments': arguments,
                        'timeoutSeconds': min(600, max(120, len(clips) * 30)),
                    },
                )
                value = json.loads('\n'.join(x.text for x in raw.content if x.type == 'text'))
                if (
                    getattr(raw, 'isError', getattr(raw, 'is_error', False))
                    or isinstance(value, dict)
                    and (value.get('error') or value.get('success') is False)
                ):
                    raise ValueError(str(value))
                trace.append({'tool': tool, 'arguments': arguments, 'result': value})
                (root / 'filmcraft-trace.json').write_text(json.dumps(trace, ensure_ascii=False))
                return value

            async def command(name, args):
                return await call('command_run', {'id': name, 'params': args})

            await command('file.newProject', {'name': 'KChat continuous video'})
            imported = await call('media_import', {'paths': media})
            if imported.get('errors') or len(imported['items']) != len(clips):
                raise ValueError('FilmCraft media import incomplete')
            for item, clip in zip(imported['items'], clips):
                offset = int(clip.get('source_in_frames', clip.get('source_in', -1)))
                if offset not in (0, 25):
                    raise ValueError('Invalid source handles')
                # FilmCraft source Out marks are inclusive; timeline sourceOut is exclusive.
                await command(
                    'project.setMarks',
                    {'item': item, 'in': offset * TICKS_PER_FRAME, 'out': (offset + 167) * TICKS_PER_FRAME},
                )
            await command(
                'file.newSequence',
                {
                    'name': 'Continuous video',
                    'width': 1280,
                    'height': 768,
                    'fps': 24,
                    'sampleRate': 48000,
                    'video': 1,
                    'audio': 1,
                    'fromItems': imported['items'],
                },
            )
            sequence = await call('sequence_inspect', {})
            expected = [(i * 168, (i + 1) * 168) for i in range(len(clips))]
            for kind in ['video', 'audio']:
                actual = [
                    (x['startFrame'], x['endFrame'], x['sourceIn'], x['sourceOut']) for x in sequence[kind][0]['items']
                ]
                if [(x[0], x[1]) for x in actual] != expected:
                    raise ValueError('FilmCraft changed ' + kind + ' alignment: ' + str(actual))
            for clip in sequence['audio'][0]['items'][1:]:
                await command(
                    'sequence.applyAudioTransition',
                    {'clip': clip['clip'], 'effect': 'constant_power', 'frames': 6, 'edge': 'in', 'align': 'end'},
                )
            final = await call('sequence_inspect', {})
            if final['durationFrames'] != len(clips) * 168 or len(final['audio'][0]['transitions']) != len(clips) - 1:
                raise ValueError('Audio crossfades or duration were not preserved')
            await command('file.saveAs', {'path': '/workspace/montage.filmcraft'})
            result = await command(
                'file.exportMedia',
                {
                    'path': '/workspace/assembled.mp4',
                    'format': 'h264',
                    'width': 1280,
                    'height': 768,
                    'fps': 24,
                    'audio': True,
                    'audioCodec': 'aac',
                    'hardwareEncoding': 'off',
                    'bitrateKbps': 7000,
                    'bitrateMode': 'vbr1Pass',
                    'wait': True,
                },
            )
            if result.get('warnings') or result.get('offlineMedia'):
                raise ValueError('FilmCraft export is incomplete')
    (root / 'filmcraft-report.json').write_text(
        json.dumps(
            {'success': True, 'frames': len(clips) * 168, 'audio_crossfades': len(clips) - 1, 'trace': trace},
            ensure_ascii=False,
            indent=2,
        )
    )
    print(json.dumps({'success': True, 'frames': len(clips) * 168, 'audio_crossfades': len(clips) - 1}))


if __name__ == '__main__':
    asyncio.run(main())
