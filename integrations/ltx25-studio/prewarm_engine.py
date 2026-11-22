"""Warm the private production worker after every service start, before a user pays the cold load."""
import json
import os
from pathlib import Path
import secrets
import time
import urllib.request

ROOT = Path(__file__).resolve().parent


def main():
    if os.environ.get('LTX_PERSISTENT_ENGINE') != '1' or os.environ.get('LTX_OFFLOAD_MODE') != 'cpu':
        print('LTX startup warmup skipped: persistent CPU cache disabled', flush=True)
        return
    from gradio_client import Client, handle_file
    from PIL import Image
    run = ROOT / 'benchmarks' / 'startup' / (time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(4))
    run.mkdir(parents=True)
    report = {'status': 'warming', 'started': time.time(), 'frames': 161, 'width': 1280, 'height': 768}
    report_path = ROOT / 'benchmarks' / 'startup-latest.json'
    report_path.write_text(json.dumps(report, indent=2))
    try:
        port = int(os.environ.get('LTX_PORT', '7862'))
        url = f'http://127.0.0.1:{port}'
        for attempt in range(90):
            try:
                with urllib.request.urlopen(url+'/config', timeout=2) as response:
                    if response.status == 200:
                        break
            except Exception:
                pass
            time.sleep(1)
        else:
            raise RuntimeError('Private LTX API did not become ready')
        # Synthetic reference only: never read a customer's image for warmup.
        image = run / 'reference.png'
        Image.linear_gradient('L').resize((640, 384)).convert('RGB').save(image)
        seed = secrets.randbelow(2**32)
        prompt = 'A quiet landscape with soft natural light. Gentle camera movement. Startup '+run.name
        started = time.time()
        print('LTX startup: warming HD image-to-video worker and kernels', flush=True)
        client = Client(url, verbose=False)
        client.submit(prompt, handle_file(str(image)), 'HD · 1280 × 768', 161, 24, seed, .8,
                      api_name='/generate').result(timeout=780)
        matches = []
        for path in (ROOT/'outputs').glob('*/parameters.json'):
            if path.stat().st_mtime < started:
                continue
            params = json.loads(path.read_text())
            if params.get('prompt') == prompt and params.get('seed') == seed:
                matches.append((path, params))
        if len(matches) != 1:
            raise RuntimeError('Warmup result could not be identified')
        path, params = matches[0]
        if params.get('exit_code') != 0 or params.get('engine', {}).get('code') != 0:
            raise RuntimeError('Warmup generation failed')
        report.update(status='ready', finished=time.time(), seconds=params['seconds'], engine=params['engine'])
        # Keep diagnostics, but do not list a synthetic startup clip in the user's studio history.
        job = path.parent.resolve()
        if job.parent != (ROOT/'outputs').resolve():
            raise RuntimeError('Unexpected warmup output location')
        job.rename(run/'render')
        print('LTX startup: ready; model cache retained; worker '+str(params['engine']['worker_pid']), flush=True)
    except Exception as exc:
        report.update(status='failed', finished=time.time(), error=type(exc).__name__+': '+str(exc)[:300])
        print('LTX startup warmup failed: '+report['error'], flush=True)
        # Keep the service usable: the next real request can retry a failed worker.
    finally:
        report_path.write_text(json.dumps(report, indent=2))
        (run/'result.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
