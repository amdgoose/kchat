"""On-demand, supervised three-pass roofline. Always restore the normal engine.
Launched by kchat-profiler-full@.service; ExecStopPost independently restores it.
"""

from __future__ import annotations
import concurrent.futures, csv, fcntl, hashlib, json, os, re, signal, subprocess, sys, time
from pathlib import Path
import httpx, yaml
from gpu_profiling import CACHE, CONTAINER, EMAILS, atomic, read_json, analyze, markdown, archive_capture
from gpu_profiler_runtime import collector_prefix, runtime_profile, engine_metrics, workers

APP = Path(__file__).parent
SERVICE = 'hermes-qwen36-vllm.service'
CONFIG = Path('/home/arnaud/HERMES/tools/perf/production-engine.json')
PINNED = 'vllm/vllm-openai-rocm@sha256:749f6f3f944f12af49966ac523c1f8573e4b229594b541954bd5f879b4496b1f'
PY = '/home/arnaud/HERMES/.venv/bin/python'
COMPUTE_PY = '/home/arnaud/HERMES/.profilers/compute-7.2/bin/python'
PROMPT = (
    'Describe CPUs, GPUs, memory bandwidth, caches and instruction scheduling. ' * 32
) + 'Write a long numbered list of hardware concepts.'


class Cancelled(Exception):
    pass


def jobpath(identity):
    if not re.fullmatch('[a-f0-9]{32}', identity):
        raise ValueError('Invalid job identity')
    return CACHE / 'jobs' / identity


def update(root, **values):
    p = root / 'job.json'
    j = read_json(p)
    j.update(values)
    atomic(p, j)


def check_cancel(root):
    if (root / 'cancel.request').exists():
        raise Cancelled('Annulation demandée ; restauration du moteur.')


def control(action):
    subprocess.run(['systemctl', '--user', action, SERVICE], check=True, timeout=45, stdout=subprocess.DEVNULL)


def healthy():
    try:
        return httpx.get('http://127.0.0.1:8009/health', timeout=2, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def await_health(root=None):
    end = time.monotonic() + 660
    while time.monotonic() < end:
        if healthy():
            return
        if root:
            check_cancel(root)
        time.sleep(2)
    raise RuntimeError('Le moteur ne répond pas après 11 minutes de chargement.')


def restore(identity):
    root = jobpath(identity)
    marker = CACHE / 'maintenance.json'
    if not marker.exists() or read_json(marker).get('job') != identity:
        return
    if not read_json(marker).get('engine_touched', False):
        marker.unlink(missing_ok=True)
        return
    for gpu in (0, 1):
        subprocess.run(
            ['docker', 'rm', '-f', 'kchat-roof-' + identity[:12] + '-' + str(gpu)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    update(
        root,
        state='restoring',
        message='Remise en service du modèle habituel ; chargement des poids et vérification /health.',
    )
    control('restart')
    await_health()
    ready, _ = workers()
    if len(ready) != 2 or not all(w['attach_ready'] for w in ready):
        raise RuntimeError('Moteur restauré mais support de traces non prêt.')
    (CACHE / 'unsafe.json').unlink(missing_ok=True)
    marker.unlink(missing_ok=True)
    atomic(
        root / 'restoration.json',
        {
            'at': time.time(),
            'health': True,
            'workers': ready,
            'config_sha256': hashlib.sha256(CONFIG.read_bytes()).hexdigest(),
        },
    )


def request(tokens):
    cfg = yaml.safe_load(Path('/home/arnaud/HERMES/.hermes-web/profiles/kchat/config.yaml').read_text())['model']
    start = time.time()
    response = httpx.post(
        'http://127.0.0.1:8009/v1/completions',
        headers={'Authorization': 'Bearer ' + cfg['api_key']},
        json={
            'model': cfg['default'],
            'prompt': PROMPT,
            'max_tokens': tokens,
            'ignore_eos': True,
            'temperature': 0,
            'seed': 123,
        },
        timeout=90,
        trust_env=False,
    )
    response.raise_for_status()
    return {
        'started': start,
        'finished': time.time(),
        'usage': response.json()['usage'],
        'seed': 123,
        'temperature': 0,
        'prompt_sha256': hashlib.sha256(PROMPT.encode()).hexdigest(),
    }


def benchmark_peaks(root):
    (root / 'peaks').mkdir(mode=0o700)
    for gpu in (0, 1):
        check_cancel(root)
        update(
            root,
            state='maintenance',
            message=f'Plafonds empiriques Compute Profiler : microbenchmark GPU {gpu + 1}/2, moteur de chat arrêté.',
        )
        name = 'kchat-roof-' + root.name[:12] + '-' + str(gpu)
        remote = '/cache/kchat-profiler/jobs/' + root.name + '/peaks/gpu-' + str(gpu) + '.csv'
        args = [
            'docker',
            'run',
            '--rm',
            '--name',
            name,
            '--user',
            '1001:1001',
            '--group-add',
            '44',
            '--group-add',
            '109',
            '--device',
            '/dev/kfd',
            '--device',
            '/dev/dri/renderD128',
            '--device',
            '/dev/dri/renderD129',
            '--cap-drop',
            'ALL',
            '--security-opt',
            'no-new-privileges',
            '-v',
            str(CACHE.parent) + ':/cache',
            '--entrypoint',
            '/cache/kchat-profiler/compute-prefix/bin/roofline-ubuntu22_04-rocm7',
            PINNED,
            '-d',
            str(gpu),
            '-o',
            remote,
        ]
        with (root / 'peaks' / f'gpu-{gpu}.log').open('w') as log:
            try:
                subprocess.run(args, stdout=log, stderr=log, check=True, timeout=300)
            finally:
                subprocess.run(
                    ['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15
                )
        if not (root / 'peaks' / f'gpu-{gpu}.csv').is_file():
            raise RuntimeError('Microbenchmark sans résultats ; aucun plafond inventé.')


def merge_peaks(root):
    rows = []
    headers = None
    for rank in (0, 1):
        with (root / 'peaks' / f'gpu-{rank}.csv').open() as stream:
            reader = csv.DictReader(stream)
            headers = reader.fieldnames
            rows.extend(list(reader))
    with (root / 'peaks' / 'roofline.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def pass_capture(root, index, seconds, counters):
    check_cancel(root)
    update(
        root, state='maintenance', message=f'Passe {index + 1}/3 : chargement du modèle identique, BF16 / TP2 / MI210.'
    )
    control('start')
    # Persist startup/target diagnostics even though the engine container is --rm.
    engine_log = (root / f'engine-pass-{index}.log').open('w')
    until = time.monotonic() + 20
    while time.monotonic() < until:
        if subprocess.run(['docker', 'inspect', CONTAINER], capture_output=True).returncode == 0:
            break
        time.sleep(0.25)
    follower = subprocess.Popen(['docker', 'logs', '--follow', CONTAINER], stdout=engine_log, stderr=engine_log)
    engine_log.close()
    await_health(root)
    ranks, meta = workers()
    request(32)
    before = engine_metrics()
    output = root / f'pass-{index}'
    output.mkdir(mode=0o700)
    jobs = []
    for rank, w in enumerate(ranks):
        local = output / f'worker-{rank}'
        (local / 'raw').mkdir(parents=True, mode=0o700)
        remote = '/cache/kchat-profiler/jobs/' + root.name + '/' + str(local.relative_to(root)) + '/raw'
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
            '--kernel-exclude-regex',
            'nccl|rccl|NCCL|RCCL',
            '--pmc',
            *counters,
            '--output-format',
            'csv',
            '-d',
            remote,
            '-o',
            'profile',
        ]
        log = (local / 'collector.log').open('w')
        process = subprocess.Popen(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        jobs.append((w, local, process, log))
    try:
        until = time.monotonic() + 180
        attached = {}
        while time.monotonic() < until:
            logs = [(local / 'collector.log').read_text(errors='replace') for w, local, p, log in jobs]
            for rank, text in enumerate(logs):
                if 'Attaching for ' in text and rank not in attached:
                    attached[rank] = time.time()
            if len(attached) == 2:
                break
            if any(p.poll() is not None for w, local, p, log in jobs):
                raise RuntimeError('Attachement roofline refusé. Voir les journaux privés.')
            time.sleep(0.05)
        else:
            raise RuntimeError('Confirmation d’attachement absente.')
        update(
            root,
            state='capturing',
            message=f'Passe {index + 1}/3 : capture des compteurs et rejeu du même échantillon de génération (préfill + décodage, seed 123).',
        )
        sample = request(8)
        results = []
        for w, local, p, log in jobs:
            try:
                code = p.wait(timeout=120)
            except subprocess.TimeoutExpired:
                raise RuntimeError('Collecteur bloqué ; la procédure de restauration va relancer le moteur.')
            text = (local / 'collector.log').read_text(errors='replace')
            detached = (
                'Detaching from PID ' + str(w['pid']) in text
                and ':: success' in text.rsplit('Detaching from PID ' + str(w['pid']), 1)[-1]
            )
            if code or not detached or not any((local / 'raw').glob('*counter_collection.csv')):
                raise RuntimeError('Passe incomplète ; résultat non annoncé comme roofline complet.')
            results.append({'rank': len(results), 'pid': w['pid'], 'detached': detached, 'returncode': code})
        after = engine_metrics()
        sample['inside_capture_window'] = sample['finished'] < min(attached.values()) + seconds - 0.1
        sample['window_timing_note'] = 'Parent observation of attach log; 100 ms conservative margin.'
        sample['uncontended'] = (
            after.get('completed_requests', -100) - before.get('completed_requests', 0) == 1
            and after.get('generation_tokens', -100) - before.get('generation_tokens', 0) == 8
            and after.get('running') == 0
            and after.get('waiting') == 0
        )
        receipt = dict(
            meta,
            pass_index=index,
            workers=ranks,
            before=before,
            after=after,
            sample=sample,
            collectors=results,
            counters=counters,
        )
        atomic(output / 'capture.json', receipt)
        return receipt
    finally:
        # The duration is finite. Cleanup only collector clients; never target model PIDs.
        for w, local, p, log in jobs:
            log.close()


def run(identity):
    root = jobpath(identity)
    job = read_json(root / 'job.json')
    if job.get('mode') != 'roofline' or job.get('maintenance') is not True:
        raise RuntimeError('Explicit roofline maintenance authorization missing.')
    import sqlite3

    with sqlite3.connect('/home/arnaud/HERMES/kchat-data/accounts.sqlite3') as c:
        row = c.execute('SELECT email FROM users WHERE id=?', (job['owner'],)).fetchone()
    if not row or row[0].strip().lower() not in EMAILS:
        raise RuntimeError('Account no longer authorized.')
    lock = (CACHE / 'capture.lock').open('a+')
    fcntl.flock(lock, fcntl.LOCK_EX)
    atomic(
        CACHE / 'maintenance.json',
        {'job': identity, 'started': time.time(), 'expires': time.time() + 3000, 'engine_touched': False},
    )
    profile = runtime_profile()
    config_hash = hashlib.sha256(CONFIG.read_bytes()).hexdigest()
    plan = read_json(APP / 'profiling/roofline-gfx90a.json')
    atomic(root / 'plan.json', plan)
    status = 'failed'
    message = 'La procédure n’a pas abouti.'
    error = None
    try:
        update(root, state='maintenance', message='Attente de repos du moteur avant la maintenance automatique.')
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            check_cancel(root)
            m = engine_metrics()
            if m.get('running') == 0 and m.get('waiting') == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Moteur occupé : aucune interruption effectuée.')
        atomic(
            CACHE / 'maintenance.json',
            {'job': identity, 'started': time.time(), 'engine_touched': True, 'expires': time.time() + 3000},
        )
        control('stop')
        benchmark_peaks(root)
        merge_peaks(root)
        receipts = []
        for index, counters in enumerate(plan['passes']):
            if hashlib.sha256(CONFIG.read_bytes()).hexdigest() != config_hash:
                raise RuntimeError('Configuration modifiée pendant le profilage ; arrêter les passes.')
            receipts.append(pass_capture(root, index, job['seconds'], counters))
            control('stop')
        update(
            root,
            state='analyzing',
            message='Jointure des trois passes, analyse Compute Profiler et préparation des graphiques HBM/L2/L1/LDS.',
        )
        with (root / 'postprocess.log').open('w') as log:
            subprocess.run(
                [COMPUTE_PY, str(APP / 'gpu_profiler_fullpost.py'), str(root)],
                check=True,
                stdout=log,
                stderr=log,
                timeout=120,
            )
        for rank in (0, 1):
            path = root / 'joined' / f'worker-{rank}'
            with (path / 'compute.log').open('w') as log:
                subprocess.run(
                    [
                        COMPUTE_PY,
                        str(APP / 'gpu_profiler_native_analyze.py'),
                        'analyze',
                        '-p',
                        str(path),
                        '-b',
                        '4',
                        '--gpu-id',
                        str(rank),
                        '--output-format',
                        'txt',
                        '--output-name',
                        'compute-analysis',
                        '-R',
                        'BF16',
                        'FP16',
                        'FP32',
                        'FP64',
                        'I8',
                    ],
                    cwd=path,
                    stdout=log,
                    stderr=log,
                    check=True,
                    timeout=120,
                )
        full = read_json(root / 'full-counters.json')
        report = analyze(root / 'pass-0')
        report['full_roofline'] = full
        complete = full['complete'] and all(
            p['sample']['usage']['completion_tokens'] == 8
            and p['sample']['inside_capture_window']
            and p['sample']['uncontended']
            for p in receipts
        )
        meta = {
            **{k: profile[k] for k in ('model_id', 'model', 'engine', 'rocprofv3')},
            'compute_profiler': '3.4.0',
            'seconds': job['seconds'],
            'passes': 3,
            'complete': complete,
            'started': job['created'],
            'finished': time.time(),
            'pass_receipts': receipts,
            'shared_engine': True,
            'sample': 'Controlled replay of the same request after warm-up; prefill plus 8 generated tokens, seed 123; cache reuse is not assumed; live user admission paused.',
        }
        atomic(root / 'capture.json', meta)
        report['capture'] = meta
        report['job'] = {k: v for k, v in job.items() if k not in ('owner', 'session')}
        report['limits'] = [
            'Roofline complet standard Compute Profiler gfx90a : trois passes de compteurs, sur une génération contrôlée du même modèle et moteur, préfill et décodage inclus. Ce résultat ne représente pas automatiquement toutes les conversations.',
            'Les passes rejouent le même prompt, le même seed et 8 tokens de sortie après échauffement. La réutilisation du cache de préfixe n’est pas supposée ; les compteurs couvrent le préfill et le décodage. Jointure native par nom de noyau, grille et occurrence ; toute différence de cardinalité est signalée comme résultat partiel.',
            'Temps instrumentés et moyennés entre passes : la collecte peut sérialiser les noyaux. Les plafonds HBM/L2/L1/LDS et calcul sont réellement mesurés avec le microbenchmark AMD, séparément par GPU.',
            'Les compteurs des collectifs NCCL/RCCL sont exclus pour éviter un interblocage en TP2. Leurs noyaux restent dans les traces ; aucune intensité arithmétique ne leur est attribuée.',
            'Couverture arithmétique : VALU FP16/FP32/FP64 ; MFMA BF16/FP16/FP32/FP64 et INT8. Ce roofline n’est pas une collecte de tous les centaines de compteurs GPU, ni un profilage PC/thread-trace.',
            'Une opération non couverte ou une donnée absente n’est jamais présentée comme zéro mesuré. Les résultats par GPU ne sont pas additionnés pour les comparer au plafond d’un seul GPU.',
        ]
        from gpu_profiler_charts import roofline_svg

        (root / 'roofline.svg').write_text(roofline_svg(report), encoding='utf-8')
        atomic(root / 'report.json', report)
        (root / 'report.md').write_text(
            markdown(report)
            + '\nFull roofline details: full-counters.json; native analysis and raw CSVs are in the ZIP.\n'
        )
        archive_capture(root)
        status = 'complete' if complete else 'partial'
        message = (
            'Roofline complet et analyse disponibles.'
            if complete
            else 'Roofline disponible avec différences entre passes ; consulter la couverture de jointure.'
        )
    except Cancelled as e:
        status = 'cancelled'
        message = str(e)
    except Exception as e:
        error = type(e).__name__ + ': ' + str(e)
        message = error[:700]
        atomic(root / 'error.json', {'at': time.time(), 'error': error})
    finally:
        try:
            restore(identity)
        except Exception as e:
            atomic(
                CACHE / 'unsafe.json',
                {'job': identity, 'reason': 'Engine restoration requires attention', 'at': time.time()},
            )
            update(root, state='failed', message='Restauration à vérifier : ' + str(e)[:600], finished=time.time())
            raise
        update(root, state=status, message=message, finished=time.time(), error=error)
        lock.close()


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] not in ('run', 'restore'):
        raise SystemExit(2)
    if sys.argv[1] == 'run':
        run(sys.argv[2])
    else:
        restore(sys.argv[2])
        root = jobpath(sys.argv[2])
        j = read_json(root / 'job.json')
        if j.get('state') not in ('complete', 'partial', 'failed', 'cancelled', 'expired'):
            update(
                root,
                state='interrupted',
                message='Tâche interrompue ; restauration automatique du moteur terminée.',
                finished=time.time(),
            )
