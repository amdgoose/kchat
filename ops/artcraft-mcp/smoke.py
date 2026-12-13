"""Exercise actual app mutations/exports through the official gateway, CPU only."""

import asyncio, hashlib, json, math, os, struct, time, wave, zlib
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import jsonschema

ROOT = Path('/workspace')
HOME = Path('/tmp/home')
HOME.mkdir(exist_ok=True)
registry = HOME / 'craft-mcp'
registry.mkdir(exist_ok=True)
(registry / 'apps.json').write_bytes(Path('/opt/craft/apps-manifest.json').read_bytes())
os.environ.update(
    HOME=str(HOME),
    XDG_CONFIG_HOME=str(HOME / 'config'),
    XDG_DATA_HOME=str(HOME / 'data'),
    XDG_CACHE_HOME=str(HOME / 'cache'),
    CRAFT_MCP_DIR=str(registry),
    WORDCRAFT_REGION='fr-FR',
)


def fixtures():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)

    (ROOT / 'input.png').write_bytes(
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 64, 48, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress((b'\0' + b'\x33\x66\xcc' * 64) * 48))
        + chunk(b'IEND', b'')
    )
    with wave.open(str(ROOT / 'input.wav'), 'wb') as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(
            b''.join(struct.pack('<h', int(9000 * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(8000))
        )
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ]
    stream = b'BT /F1 18 Tf 20 140 Td (KChat ArtCraft validation 12 7 19) Tj ET'
    objects.append(b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream')
    data = b'%PDF-1.4\n'
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += str(i).encode() + b' 0 obj\n' + obj + b'\nendobj\n'
    xref = len(data)
    data += (
        b'xref\n0 6\n0000000000 65535 f \n'
        + b''.join(f'{off:010d} 00000 n \n'.encode() for off in offsets[1:])
        + b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'
        + str(xref).encode()
        + b'\n%%EOF\n'
    )
    (ROOT / 'input.pdf').write_bytes(data)


fixtures()
schemas = json.loads(Path('/opt/craft/tool-schemas.json').read_text())
reports = {}


async def main():
    params = StdioServerParameters(
        command='/opt/craft/bin/craft-ai-mcp', args=['--stdio'], env=dict(os.environ), cwd='/workspace'
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            async def call(app, tool, **args):
                schema = next(t['inputSchema'] for t in schemas[app]['tools'] if t['name'] == tool)
                jsonschema.validate(args, schema)
                start = time.monotonic()
                r = await session.call_tool(
                    'craft_call_tool', {'app': app, 'tool': tool, 'arguments': args, 'timeoutSeconds': 45}
                )
                text = '\n'.join(c.text for c in r.content if c.type == 'text')
                value = json.loads(text) if text.lstrip().startswith(('{', '[')) else text
                reports[app]['calls'].append(
                    {'tool': tool, 'arguments': args, 'seconds': round(time.monotonic() - start, 3), 'result': value}
                )
                if getattr(r, 'isError', getattr(r, 'is_error', False)):
                    raise RuntimeError(text[:800])
                for data in [value, value.get('result') if isinstance(value, dict) else None]:
                    if isinstance(data, dict) and (
                        data.get('error') or data.get('success') is False or data.get('ok') is False
                    ):
                        raise RuntimeError(str(data)[:800])
                return value.get('result', value) if isinstance(value, dict) else value

            for app in [a['id'] for a in json.loads(Path('/opt/craft/apps-manifest.json').read_text())['apps']]:
                reports[app] = {'status': 'RUNNING', 'calls': []}
                start = time.monotonic()
                folder = ROOT / app
                folder.mkdir(exist_ok=True)
                try:
                    if app == 'wordcraft':
                        await call(app, 'new_document', template='blank')
                        await call(app, 'type_text', text='Validation KChat : été, 12, 7, 19.', paragraphs=True)
                        await call(app, 'save_document', path=str(folder / 'validation.docx'))
                        assert '12' in str(await call(app, 'get_text'))
                    elif app == 'deckcraft':
                        await call(app, 'new_presentation', blank=True, theme='Harbor')
                        await call(app, 'add_slide', layout='title', title='Validation KChat', body='12, 7, 19')
                        await call(app, 'save_presentation', path=str(folder / 'validation.pptx'))
                    elif app == 'photocraft':
                        await call(app, 'doc_new', name='KChat', width=64, height=48, background='#3366cc')
                        await call(app, 'doc_export', path=str(folder / 'validation.png'))
                        await call(app, 'doc_inspect')
                    elif app == 'vectorcraft':
                        await call(
                            app, 'draw_shape', shape='rectangle', x=10, y=10, width=100, height=60, fill='#3366cc'
                        )
                        await call(app, 'export', path=str(folder / 'validation.svg'), format='svg')
                        assert '<svg' in (folder / 'validation.svg').read_text()
                    elif app == 'filmcraft':
                        await call(app, 'command_run', id='file.newProject', params={'name': 'KChat'})
                        await call(
                            app,
                            'command_run',
                            id='file.newSequence',
                            params={'name': 'Validation', 'width': 64, 'height': 48, 'fps': 24},
                        )
                        await call(app, 'command_run', id='file.newBin', params={'name': 'Validation KChat'})
                        await call(
                            app, 'command_run', id='file.saveAs', params={'path': str(folder / 'validation.fcproj')}
                        )
                        assert 'Validation' in str(await call(app, 'project_inspect'))
                    elif app == 'lightcraft':
                        await call(app, 'import', paths=[str(ROOT / 'input.png')], mode='add')
                        await call(app, 'set_develop', values={'light.exposure': 0.25})
                        await call(app, 'export', path=str(folder / 'validation.png'), format='png', longEdge=64)
                    elif app == 'pdfcraft':
                        opened = await call(app, 'doc_open', path=str(ROOT / 'input.pdf'))
                        doc = opened.get('doc', opened.get('id'))
                        assert isinstance(doc, int), opened
                        assert '12 7 19' in str(await call(app, 'text_extract', doc=doc))
                        await call(app, 'page_rotate', doc=doc, degrees=90, pages=[1])
                        await call(app, 'doc_save', doc=doc, path=str(folder / 'validation.pdf'))
                    elif app == 'effectcraft':
                        await call(
                            app,
                            'execute_command',
                            command='comp.new',
                            params={
                                'name': 'KChat',
                                'width': 64,
                                'height': 48,
                                'duration': 1,
                                'frameRate': 24,
                                'background': '#3366cc',
                            },
                        )
                        await call(app, 'save_project', path=str(folder / 'validation.ecraft'))
                        await call(app, 'render_frame', path=str(folder / 'validation.png'), time=0, max_side=64)
                    elif app == 'anicraft':
                        await call(
                            app,
                            'anicraft_run',
                            command='draw.rect',
                            params={'x': 10, 'y': 10, 'w': 100, 'h': 60, 'fill': '#3366cc'},
                        )
                        await call(
                            app,
                            'anicraft_run',
                            command='file.save_as',
                            params={'path': str(folder / 'validation.acraft'), 'confirm': True},
                        )
                        assert (await call(app, 'anicraft_document'))['layers'][0]['keyframes'][0]['elements'] == 1
                    elif app == 'designcraft':
                        await call(app, 'new_document', preset='A4', pages=1, title='KChat')
                        await call(
                            app,
                            'execute',
                            command='frame.create',
                            params={'rect': [20, 20, 300, 100], 'content': 'text', 'text': 'KChat : 12, 7, 19.'},
                        )
                        await call(app, 'save_document', path=str(folder / 'validation.designcraft'))
                        await call(app, 'export_png', path=str(folder / 'validation.png'), page=0, scale=0.25)
                    elif app == 'figcraft':
                        await call(
                            app,
                            'create_node',
                            type='rectangle',
                            name='KChat',
                            x=10,
                            y=10,
                            width=100,
                            height=60,
                            props={'fill': '#3366cc'},
                        )
                        await call(app, 'save_file', path=str(folder / 'validation.figcraft'))
                        await call(app, 'export', path=str(folder / 'validation.svg'), format='svg')
                        assert '<svg' in (folder / 'validation.svg').read_text()
                    elif app == 'texturecraft':
                        await call(app, 'project_new', name='KChat', mesh='cube', resolution=128)
                        await call(app, 'project_save', path='texturecraft/validation.tcraft')
                        await call(app, 'textures_export', dir='texturecraft/textures', format='png', size=128)
                    elif app == 'materialcraft':
                        await call(app, 'graph_new', name='KChat', size=32, template='pbr')
                        await call(app, 'package_save', path='materialcraft/validation.mcraft')
                        await call(app, 'outputs_export', dir='materialcraft/textures', format='png', size=32)
                    elif app == 'soundcraft':
                        await call(app, 'new_session', name='KChat', template='blank', sample_rate=48000)
                        await call(app, 'import_audio', path=str(ROOT / 'input.wav'))
                        await call(app, 'save_session', path=str(folder / 'validation.scraft'), replace=True)
                        await call(
                            app, 'bounce_mix', path=str(folder / 'validation.wav'), format='wav', start=0, end=48000
                        )
                    elif app == 'cadcraft':
                        await call(app, 'new_drawing', metric=True)
                        await call(app, 'execute', command='line', params={'points': [[0, 0], [10, 20]]})
                        await call(app, 'save', path=str(folder / 'validation.dxf'))
                        assert 'LINE' in (folder / 'validation.dxf').read_text()
                    elif app == 'gridcraft':
                        await call(app, 'new_workbook')
                        await call(
                            app,
                            'write_range',
                            range='A1',
                            values=[['Etape', 'Documents'], ['Creation', 12], ['Retouche', 7], ['Export', 19]],
                        )
                        await call(app, 'set_cell', cell='B5', input='=SUM(B2:B4)')
                        assert '38' in str(await call(app, 'evaluate_formula', formula='SUM(B2:B4)'))
                        await call(app, 'save_workbook', path=str(folder / 'validation.xlsx'))
                    elif app == 'craft-anything':
                        await call(
                            app,
                            'core_report_save',
                            path=str(folder / 'validation.md'),
                            text='# Validation KChat\n\nValeurs fictives : 12, 7, 19.\n',
                        )
                        assert '12, 7, 19' in (folder / 'validation.md').read_text()
                    files = [
                        {
                            'path': str(p),
                            'bytes': p.stat().st_size,
                            'sha256': hashlib.sha256(p.read_bytes()).hexdigest(),
                        }
                        for p in folder.rglob('*')
                        if p.is_file()
                    ]
                    assert files and all(f['bytes'] > 0 for f in files), 'No actual output file'
                    reports[app].update(status='PASS', files=files)
                except Exception as error:
                    reports[app].update(status='FAIL', error=str(error)[:1200])
                reports[app]['seconds'] = round(time.monotonic() - start, 3)
                (ROOT / 'smoke-results.json').write_text(json.dumps(reports, indent=2))
                print(app, reports[app]['status'], reports[app].get('error', ''), flush=True)


asyncio.run(main())
