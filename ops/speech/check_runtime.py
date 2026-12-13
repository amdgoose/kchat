"""Regression for inbound voice in Hermes' actual managed Python generation."""

import asyncio, json, os, subprocess, sys, time, unicodedata
from pathlib import Path

CORE = Path('/home/arnaud/.hermes/hermes-agent')
HOME = Path('/home/arnaud/HERMES/.hermes-web')
FIXTURES = Path('/home/arnaud/HERMES/kchat-data/regression/voice-fixtures')


def normalize(text):
    return unicodedata.normalize('NFKD', text.lower()).encode('ascii', 'ignore').decode()


async def worker():
    from tools import transcription_tools as stt
    from gateway.run_inbound_transcription import transcribe_one_clip

    provider = stt._get_provider(stt._load_stt_config())
    assert provider == 'khassoum_cpu', ('Unexpected voice provider', provider)
    rows = []
    for name, words in [('fr.ogg', ['bonjour', 'test', 'francais']), ('en.wav', ['amd', 'nvidia'])]:
        start = time.monotonic()
        text, note = await transcribe_one_clip(str(FIXTURES / name))
        assert text and all(word in normalize(text) for word in words), (name, text, note)
        rows.append(
            {
                'fixture': name,
                'seconds': round(time.monotonic() - start, 2),
                'transcript': text,
                'gateway_inbound_verified': True,
            }
        )
    silence = await asyncio.to_thread(stt.transcribe_audio, str(FIXTURES / 'silence.wav'), None, 'gateway')
    assert not silence.get('success'), 'Silence must not become an invented request'
    return {
        'status': 'PASS',
        'gateway_python': sys.version.split()[0],
        'provider': provider,
        'clips': rows,
        'silence_rejected': True,
        'cloud_calls': 0,
    }


def main():
    if '--worker' in sys.argv:
        print(json.dumps(asyncio.run(worker()), ensure_ascii=False))
        return
    sys.path.insert(0, str(CORE))
    from hermes_cli._launchers import runtime_command

    code = 'import runpy;runpy.run_path(' + repr(str(Path(__file__).resolve())) + ",run_name='__main__')"
    result = subprocess.run(
        runtime_command(CORE, code=code, args=['--worker']),
        env={**os.environ, 'HERMES_HOME': str(HOME)},
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode:
        raise RuntimeError('Managed Hermes voice regression failed: ' + result.stderr[-1600:])
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report['status'] == 'PASS'
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
