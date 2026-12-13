import hashlib, json, os, signal, sqlite3, subprocess, sys, time
from pathlib import Path
import httpx

r = Path(__file__).parent
base = Path('/home/arnaud/HERMES')
manifest = r / 'lab-receipt.json'
UNITS = {
    'khassoum-flux.service': (8011, '/health'),
    'hermes-vision.service': (8013, '/openapi.json'),
    'khassoum-stt.service': (8018, '/health'),
    'khassoum-cml-tts.service': (8765, '/health'),
    'helpdesk-asr.service': (8767, '/health'),
}


def command(*args, timeout=45):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def active(unit):
    return subprocess.run(
        ['systemctl', '--user', 'is-active', unit], text=True, capture_output=True, timeout=10
    ).stdout.strip()


def save(data):
    tmp = manifest.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2))
    tmp.chmod(0o600)
    tmp.replace(manifest)


def idle():
    with sqlite3.connect(base / 'kchat-data/accounts.sqlite3') as db:
        for table in ('agent_runs', 'document_jobs', 'application_jobs', 'video_sequence_jobs'):
            if db.execute(
                'SELECT 1 FROM '
                + table
                + " WHERE state IN ('starting','running','queued','generating','merging','validating','cancel_requested') LIMIT 1"
            ).fetchone():
                return False
        owners = db.execute('SELECT DISTINCT owner FROM sessions WHERE updated>?', (time.time() - 7200,)).fetchall()
        for (owner,) in owners:
            token = os.urandom(32).hex()
            hashed = hashlib.sha256(token.encode()).hexdigest()
            db.execute('INSERT INTO logins VALUES (?,?,?)', (hashed, owner, time.time() + 120))
            db.commit()
            try:
                with httpx.Client(
                    base_url='http://127.0.0.1:9120', cookies={'kchat_session': token}, trust_env=False, timeout=10
                ) as c:
                    for (sid,) in db.execute(
                        'SELECT id FROM sessions WHERE owner=? AND updated>?', (owner, time.time() - 7200)
                    ):
                        response = c.get('/api/sessions/' + sid)
                        response.raise_for_status()
                        if response.json().get('busy'):
                            return False
            finally:
                db.execute('DELETE FROM logins WHERE token=?', (hashed,))
                db.commit()
    gpu = json.loads(command('rocm-smi', '--device', '3', '--showuse', '--json'))['card3']
    return int(gpu['GPU use (%)']) == 0


def restore():
    if not manifest.exists():
        return
    data = json.loads(manifest.read_text())
    wanted = [n for n, state in data['media_before'].items() if state == 'active']
    subprocess.run(['systemctl', '--user', 'start', *wanted], check=True, timeout=120)
    deadline = time.monotonic() + 150
    health = {}
    while time.monotonic() < deadline:
        with httpx.Client(trust_env=False, timeout=3) as client:
            for unit in wanted:
                port, path = UNITS[unit]
                try:
                    health[unit] = (
                        active(unit) == 'active'
                        and client.get('http://127.0.0.1:' + str(port) + path).status_code == 200
                    )
                except Exception:
                    health[unit] = False
        if all(health.values()):
            break
        time.sleep(3)
    data.update(restored=all(health.values()), media_health=health, restore_finished=time.time())
    save(data)
    print('RESTORED', json.dumps(health), flush=True)
    assert all(health.values()), 'A media service failed to recover'
    assert (
        hashlib.sha256((base / 'tools/perf/production-engine.json').read_bytes()).hexdigest()
        == data['qwen_config_sha256']
    )
    assert command('docker', 'inspect', '--format', '{{.Id}}', 'hermes-qwen36') == data['qwen_container_id']


def run():
    assert not manifest.exists(), 'Inspect the previous lab receipt before retrying'
    assert idle(), 'Production work active; no service was stopped'
    data = {
        'media_before': {n: active(n) for n in UNITS},
        'qwen_container_id': command('docker', 'inspect', '--format', '{{.Id}}', 'hermes-qwen36'),
        'qwen_config_sha256': hashlib.sha256((base / 'tools/perf/production-engine.json').read_bytes()).hexdigest(),
        'started': time.time(),
        'restored': False,
    }
    save(data)
    child = None
    try:
        subprocess.run(
            ['systemctl', '--user', 'stop', *[n for n, s in data['media_before'].items() if s == 'active']],
            check=True,
            timeout=90,
        )
        env = {k: v for k, v in os.environ.items() if k not in ('CUDA_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES')}
        env.update(
            HIP_VISIBLE_DEVICES='3',
            OMP_NUM_THREADS='8',
            LD_LIBRARY_PATH='/opt/rocm/lib:' + os.environ.get('LD_LIBRARY_PATH', ''),
        )
        args = [
            str(r / 'llama-build/bin/llama-server'),
            '-m',
            str(r / 'weights/Inkling-2-Mini-IQ4_NL.gguf'),
            '--alias',
            'inkling-2-mini-lab',
            '--host',
            '127.0.0.1',
            '--port',
            '18137',
            '-c',
            '16384',
            '-np',
            '1',
            '-ngl',
            '99',
            '-b',
            '512',
            '-ub',
            '128',
            '-fa',
            'on',
            '--jinja',
            '--chat-template-kwargs',
            '{"reasoning_effort":"none"}',
            '--threads',
            '8',
        ]
        with (r / 'engine.log').open('w') as log:
            child = subprocess.Popen(args, env=env, stdout=log, stderr=log, start_new_session=True)
        data.update(engine_pid=child.pid, command=args)
        save(data)
        deadline = time.monotonic() + 240
        with httpx.Client(trust_env=False, timeout=3) as c:
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError((r / 'engine.log').read_text()[-2500:])
                try:
                    if c.get('http://127.0.0.1:18137/health').status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(2)
            else:
                raise TimeoutError('Inkling startup failed')
        data['ready'] = time.time()
        data['gpu_loaded'] = json.loads(command('rocm-smi', '--device', '3', '--showmeminfo', 'vram', '--json'))
        save(data)
        print('INKLING_READY', flush=True)
        with httpx.Client(trust_env=False, timeout=45) as c:
            response = c.post(
                'http://127.0.0.1:18137/v1/chat/completions',
                json={
                    'model': 'inkling-2-mini-lab',
                    'messages': [{'role': 'user', 'content': 'Reply with exactly the word Hello.'}],
                    'max_tokens': 256,
                    'temperature': 0,
                    'cache_prompt': False,
                    'reasoning_budget_tokens': -1,
                    'chat_template_kwargs': {'reasoning_effort': 'none'},
                },
            )
            response.raise_for_status()
            proof = response.json()
            (r / 'canary.json').write_text(json.dumps(proof, indent=2))
            assert (
                'Hello' in (proof['choices'][0]['message'].get('content') or '')
                and proof['choices'][0]['finish_reason'] == 'stop'
            ), 'Inkling canary failed: inspect the runtime before benchmarking'
        import benchmark

        benchmark.run()
    finally:
        if child is not None and child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        restore()


if __name__ == '__main__':
    restore() if sys.argv[1] == 'restore' else run()
