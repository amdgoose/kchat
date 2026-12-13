"""Fixed-command adapter to the active, pinned vLLM container, never arbitrary PIDs."""

from __future__ import annotations
import concurrent.futures, json, os, re, subprocess, time
from pathlib import Path
import urllib.request
from gpu_profiling import CACHE, CONTAINER, METRICS, atomic

BASE = '/cache/kchat-profiler'
PREFIX = [
    'docker',
    'exec',
    '--privileged',
    '--user',
    '0:1001',
    '-w',
    BASE,
    CONTAINER,
    '/usr/bin/setpriv',
    '--reuid=1001',
    '--regid=1001',
    '--groups=44,109',
    '--inh-caps=+sys_ptrace',
    '--ambient-caps=+sys_ptrace',
    '/usr/bin/env',
    'PATH=/opt/rocm/bin:/usr/bin:/bin',
    'ROCPROF=rocprofv3',
    'PYTHONUNBUFFERED=1',
    'KCHAT_PROFILER_PREPARE=0',
    'ROCP_TOOL_ATTACH=0',
    'LD_PRELOAD=',
    BASE + '/compute-venv/bin/python',
    BASE + '/compute_runner.py',
]
LEGACY_IMAGE = 'vllm/vllm-openai-rocm@sha256:749f6f3f944f12af49966ac523c1f8573e4b229594b541954bd5f879b4496b1f'
QWEN4_IMAGE = 'vllm/vllm-openai-rocm@sha256:2cffe55386c86a93924b65bb33eb200019f336e62b300db4b3a35ce49343be48'
PROFILES = {
    LEGACY_IMAGE: dict(
        model_id='qwen3.6-35b-a3b',
        model='Qwen3.6-35B-A3B · BF16 · TP2 · MI210 GPUs 0/1',
        engine='vLLM 0.31.0+rocm723 · ROCm 7.2.3',
        rocprofv3='1.5.2 · rocm-systems 427bfd460436 · register 0.7.0 + scoped Kineto deferral',
        rocprof_binary=BASE + '/sdk-next/bin/rocprofv3',
        sdk_library=BASE + '/sdk-next/lib/librocprofiler-sdk.so',
        path='/opt/rocm/bin:/usr/local/bin:/usr/bin:/bin',
    ),
    QWEN4_IMAGE: dict(
        model_id='qwen4-35b-a3b',
        model='Qwen4-35B-A3B · BF16 · TP2 · MI210 GPUs 0/1',
        engine='vLLM 0.35.0rc1.dev597+g2ef14f90f · ROCm 10.1.0',
        rocprofv3='1.4.1 · image-native 7da43026e4f2 · register 0.7.0 + scoped Kineto deferral',
        rocprof_binary='/usr/local/lib/python3.14/dist-packages/_rocm_sdk_devel/bin/rocprofv3',
        sdk_library='/usr/local/lib/python3.14/dist-packages/_rocm_sdk_devel/lib/librocprofiler-sdk.so',
        path='/usr/local/lib/python3.14/dist-packages/_rocm_sdk_devel/bin:/usr/local/bin:/usr/bin:/bin',
    ),
}


def runtime_profile(info=None):
    if info is None:
        info = json.loads(command(['docker', 'inspect', CONTAINER]))[0]
    profile = PROFILES.get(info['Config']['Image'])
    if profile is None:
        raise RuntimeError('Image du moteur modifiée : revalider le profilage avant utilisation.')
    args = info['Config'].get('Cmd') or []
    # Compatibility aliases do not change the actual engine identity.
    if '--served-model-name' not in args or args[args.index('--served-model-name') + 1] != profile['model_id']:
        raise RuntimeError('Modèle du moteur différent de la configuration validée.')
    for flag, value in [('--dtype', 'bfloat16'), ('--tensor-parallel-size', '2')]:
        if flag not in args or args[args.index(flag) + 1] != value:
            raise RuntimeError('Format ou parallélisme du moteur non validé.')
    return profile


def collector_prefix(profile=None):
    profile = profile or runtime_profile()
    prefix = PREFIX[:-2]
    return ['PATH=' + profile['path'] if v.startswith('PATH=') else v for v in prefix]


# Device, identity and tool paths are fixed server configuration, never request inputs.
PROBE = """
import os,json,re
from pathlib import Path
result=[]
for p in Path('/proc').iterdir():
 if not p.name.isdigit():continue
 try:
  comm=(p/'comm').read_text().strip()
  if not comm.startswith('VLLM::Worker_TP'):continue
  status=(p/'status').read_text();maps=(p/'maps').read_text();title=(p/'cmdline').read_text();rank=re.search(r'VLLM::Worker_TP([0-9]+)',title)
  if not rank:continue
  if 'Uid:\\t1001\\t1001' not in status or 'libamdhip64' not in maps:continue
  env=dict(v.split('=',1) for v in (p/'environ').read_text().split('\\x00') if '=' in v)
  names=[(t/'comm').read_text().strip() for t in (p/'task').iterdir()]
  result.append({'rank':int(rank.group(1)),'pid':int(p.name),'start_ticks':(p/'stat').read_text().split()[21],'attach_ready':('rocp-bg-attach' in names and 'librocprofiler-register.so' in maps),'comm':comm,'sdk_paths':sorted(set(line.split()[-1] for line in maps.splitlines() if 'librocprofiler-sdk.so' in line))})
 except (OSError,ValueError,ProcessLookupError):pass
print(json.dumps(result))
"""


def command(args, timeout=10):
    return subprocess.check_output(args, text=True, timeout=timeout, stderr=subprocess.PIPE)


def workers():
    info = json.loads(command(['docker', 'inspect', CONTAINER]))[0]
    if not info['State']['Running']:
        raise RuntimeError('Le moteur est arrêté.')
    profile = runtime_profile(info)
    startup = dict(v.split('=', 1) for v in info['Config']['Env'] if '=' in v)
    if (
        any(
            startup.get(k) != '1'
            for k in (
                'ROCP_TOOL_ATTACH',
                'ROCPROFILER_REGISTER_ENABLED',
                'ROCPROFILER_QUEUE_INTERPOSITION',
                'KCHAT_ROCP_DEFER_KINETO',
            )
        )
        or startup.get('ROCPROFILER_SET_ROCPROFILER_REGISTER_LIBRARY') != '0'
    ):
        raise RuntimeError('Infrastructure de profilage absente du moteur.')
    found = json.loads(command(['docker', 'exec', CONTAINER, 'python', '-c', PROBE]))
    if (
        len(found) != 2
        or {w['rank'] for w in found} != {0, 1}
        or not all(
            w['attach_ready'] and any(p.startswith(profile['sdk_library']) for p in w['sdk_paths']) for w in found
        )
    ):
        raise RuntimeError(
            'Les deux workers du modèle ne sont pas prêts pour le profilage. Ne pas attacher un autre processus.'
        )
    metadata = {k: profile[k] for k in ('model_id', 'model', 'engine', 'rocprofv3')}
    metadata.update(
        container_id=info['Id'],
        image=info['Config']['Image'],
        compute_profiler='3.4.0',
        gpu_vendor_source='https://www.amd.com/en/products/accelerators/instinct/mi200/mi210.html',
    )
    return sorted(found, key=lambda w: w['rank']), metadata


def engine_metrics():
    result = {'at': time.time()}
    try:
        text = urllib.request.urlopen('http://127.0.0.1:8009/metrics', timeout=2).read().decode()
        for key, metric in [
            ('running', 'vllm:num_requests_running'),
            ('waiting', 'vllm:num_requests_waiting'),
            ('generation_tokens', 'vllm:generation_tokens_total'),
            ('prompt_tokens', 'vllm:prompt_tokens_total'),
            ('completed_requests', 'vllm:request_success_total'),
        ]:
            values = []
            for line in text.splitlines():
                if line.startswith(metric + '{') or line.startswith(metric + ' '):
                    values.append(float(line.rsplit(' ', 1)[1]))
            if values:
                result[key] = sum(values)
    except (OSError, ValueError):
        pass
    return result


def collect(directory, seconds, progress=lambda _: None):
    if seconds not in (3, 5, 10):
        raise ValueError('Invalid duration')
    directory = Path(directory).resolve()
    root = (CACHE / 'jobs').resolve()
    if directory.parent != root or not re.fullmatch('[a-f0-9]{32}', directory.name):
        raise ValueError('Invalid capture directory')
    if (CACHE / 'unsafe.json').exists():
        raise RuntimeError('Capture précédente incomplètement détachée : vérification administrateur requise.')
    ranks, metadata = workers()
    metadata.update(
        seconds=seconds,
        started=time.time(),
        workers=ranks,
        before=engine_metrics(),
        capture_type='live HIP/kernel trace without hardware counters',
        shared_engine=True,
    )
    container_directory = BASE + '/jobs/' + directory.name

    def capture(w):
        target = directory / f"worker-{w['pid']}"
        target.mkdir(mode=0o700)
        remote = container_directory + '/' + target.name + '/raw'
        (target / 'raw').mkdir(mode=0o700)
        args = collector_prefix() + [
            runtime_profile()['rocprof_binary'],
            '--pid',
            str(w['pid']),
            '--attach-duration-msec',
            str(seconds * 1000),
            '--attach-children=false',
            '--attach-sync-output',
            '--kernel-trace',
            '--hip-trace',
            '--output-format',
            'csv',
            '-d',
            remote,
            '-o',
            'trace',
        ]
        with (target / 'collector.log').open('w') as log:
            process = subprocess.Popen(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            try:
                code = process.wait(timeout=120)
            except subprocess.TimeoutExpired:
                atomic(
                    CACHE / 'unsafe.json',
                    {
                        'at': time.time(),
                        'job': directory.name,
                        'reason': 'Collector exceeded 120 s; inspect SDK detach before clearing.',
                    },
                )
                raise RuntimeError(
                    'Le collecteur dépasse son délai. Nouveau profilage bloqué ; le moteur n’a pas été arrêté.'
                )
        text = (target / 'collector.log').read_text(errors='replace')
        detached = (
            'Detaching from PID ' + str(w['pid']) in text
            and ':: success' in text.rsplit('Detaching from PID ' + str(w['pid']), 1)[-1]
        )
        if not detached:
            atomic(
                CACHE / 'unsafe.json',
                {'at': time.time(), 'job': directory.name, 'reason': 'No successful detach confirmation.'},
            )
        return {
            'pid': w['pid'],
            'collector_returncode': code,
            'detached': detached,
            'trace_csv': any((target / 'raw').glob('*kernel_trace.csv')),
        }

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        out = list(pool.map(capture, ranks))
    current, _ = workers()
    metadata.update(finished=time.time(), after=engine_metrics(), results=out, workers_unchanged=current == ranks)
    metadata['complete'] = (
        all(r['collector_returncode'] == 0 and r['detached'] and r['trace_csv'] for r in out)
        and metadata['workers_unchanged']
    )
    atomic(directory / 'capture.json', metadata)
    if (CACHE / 'unsafe.json').exists():
        raise RuntimeError('Détachement incomplet ; restauration automatique requise.')
    return metadata
