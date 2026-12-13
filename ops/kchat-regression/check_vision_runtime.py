"""Check useful layout verdicts through Hermes' actual managed vision runtime."""

import asyncio, json, os, re, subprocess, sys, time
from pathlib import Path

CORE = Path('/home/arnaud/.hermes/hermes-agent')
APP = Path('/home/arnaud/HERMES/tools/kchat')
FIXTURES = Path('/home/arnaud/HERMES/kchat-data/regression/vision-fixtures')


async def worker():
    sys.path.insert(0, str(APP))
    from focused_vision import analyze

    rows = []
    for name, expected in [('readable.png', True), ('overlap.png', False)]:
        started = time.monotonic()
        envelope = json.loads(await analyze(FIXTURES / name, 'Check readability, overlapping or clipped text.'))
        assert envelope.get('success'), envelope
        match = re.search(r'\{[\s\S]*\}', envelope.get('analysis', ''))
        assert match, envelope
        answer = json.loads(match.group())
        assert answer.get('layout_ok') is expected, (name, answer)
        rows.append({'fixture': name, 'seconds': round(time.monotonic() - started, 3), 'verdict': answer})
    print(json.dumps({'status': 'PASS', 'gateway_python': sys.version.split()[0], 'results': rows}))


def main():
    if '--worker' in sys.argv:
        asyncio.run(worker())
        return
    from PIL import Image, ImageDraw, ImageFont

    FIXTURES.mkdir(parents=True, exist_ok=True, mode=0o700)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 34)
    good = Image.new('RGB', (960, 540), 'white')
    draw = ImageDraw.Draw(good)
    for y, text in [
        (45, 'KChat regression check'),
        (150, 'Portrait, speaking video and PDF'),
        (225, 'One verified WhatsApp delivery'),
        (300, 'Keep the requested language'),
    ]:
        draw.text((45, y), text, font=font, fill='black')
    good.save(FIXTURES / 'readable.png')
    bad = Image.new('RGB', (960, 540), 'white')
    draw = ImageDraw.Draw(bad)
    for i, text in enumerate(
        [
            'Quarterly comparison - confidential',
            'Text overlaps the same heading',
            'An unreadable clipped paragraph that goes off the right edge of the page',
        ]
    ):
        draw.text((15, 45 + i * 7), text, font=font, fill=['black', 'blue', 'red'][i])
    bad.save(FIXTURES / 'overlap.png')
    sys.path.insert(0, str(CORE))
    from hermes_cli._launchers import runtime_command

    code = 'import runpy;runpy.run_path(' + repr(str(Path(__file__).resolve())) + ",run_name='__main__')"
    result = subprocess.run(
        runtime_command(CORE, code=code, args=['--worker']),
        env={**os.environ, 'HERMES_HOME': '/home/arnaud/HERMES/.hermes-web/profiles/kchat'},
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode:
        raise RuntimeError('Managed vision check failed: ' + result.stderr[-1600:])
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report['status'] == 'PASS'
    print(json.dumps(report))


if __name__ == '__main__':
    main()
