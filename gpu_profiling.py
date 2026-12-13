"""Private, opt-in GPU profiling. No request parameters become commands or PIDs."""

from __future__ import annotations
import csv, collections, concurrent.futures, fcntl, hashlib, html, json, math, os, re, secrets, shutil, subprocess, threading, time, uuid, zipfile
from pathlib import Path
from typing import Literal
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

EMAILS = frozenset(('arnaud.toure@amd.com', 'goose@free.fr', 'arnaud@toure.pro'))
CACHE = Path('/home/arnaud/HERMES/perf-cache/v31-triton/kchat-profiler')
CONTAINER = 'hermes-qwen36'
METRICS = ('4.1.1', '4.1.4', '4.1.5', '4.1.6', '4.1.8')


def full_service_active(identity, recovery=False):
    try:
        state = subprocess.check_output(
            [
                'systemctl',
                '--user',
                'show',
                '-p',
                'ActiveState',
                '--value',
                ('kchat-profiler-recover@' if recovery else 'kchat-profiler-full@') + identity + '.service',
            ],
            text=True,
            timeout=3,
        ).strip()
        return state in ('active', 'activating', 'deactivating')
    except (OSError, subprocess.SubprocessError):
        return False


TERMINAL = {'complete', 'partial', 'failed', 'cancelled', 'expired', 'interrupted'}
MAX_BYTES = 512 * 1024**2


def atomic(path, value):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def installation_ready(cache):
    cache = Path(cache)
    if (
        not (cache / 'ready.json').is_file()
        or (cache / 'unsafe.json').exists()
        or (cache / 'maintenance.json').exists()
    ):
        return False
    try:
        expected = read_json(cache / 'ready.json').get('engine_config_sha256')
        return (
            not expected
            or expected
            == hashlib.sha256(Path('/home/arnaud/HERMES/tools/perf/production-engine.json').read_bytes()).hexdigest()
        )
    except (OSError, ValueError):
        return False


def csv_rows(path):
    with path.open(encoding='utf-8', newline='') as stream:
        yield from csv.DictReader(stream)


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None


def intervals_union(items):
    total = 0
    end = None
    for a, b in sorted(items):
        if b <= a:
            continue
        total += max(0, b - max(a, end if end is not None else a))
        end = max(b, end or b)
    return total


def category(name):
    n = name.lower()
    if any(s in n for s in ('nccl', 'rccl', 'allreduce', 'all_reduce')):
        return 'communication'
    if any(s in n for s in ('delta', 'gated', 'mamba')):
        return 'DeltaNet / recurrent'
    if any(s in n for s in ('attn', 'attention', 'flash')):
        return 'attention'
    if any(s in n for s in ('gemm', 'cijk', 'matmul', 'mfma', 'moe', 'fused_experts')):
        return 'matrix / MoE'
    return 'other'


def analyze(directory):
    """Use measured dispatches; never infer missing counters from model parameters."""
    kernels = {}
    gpu_intervals = collections.defaultdict(list)
    hips = collections.defaultdict(lambda: [0, 0])
    agents = {}
    counter_dispatch = {}
    for path in directory.glob('worker-*/raw/*agent_info.csv'):
        for row in csv_rows(path):
            if row.get('Agent_Type') == 'GPU':
                agents[row['Node_Id']] = {
                    k: row.get(k) for k in ('Name', 'Drm_Render_Minor', 'Cu_Count', 'Max_Engine_Clk_Fcompute')
                }
    for path in directory.glob('worker-*/raw/*kernel_trace.csv'):
        for row in csv_rows(path):
            start = number(row.get('Start_Timestamp'))
            end = number(row.get('End_Timestamp'))
            if start is None or end is None or end <= start:
                continue
            gpu = str(row.get('Agent_Id', '?')).replace('Agent ', '')
            name = row.get('Kernel_Name', 'unknown')
            key = (gpu, name)
            item = kernels.setdefault(key, {'gpu': gpu, 'name': name, 'category': category(name), 'durations': []})
            item['durations'].append(end - start)
            gpu_intervals[gpu].append((start, end))
    for path in directory.glob('worker-*/raw/*hip_api_trace.csv'):
        for row in csv_rows(path):
            start = number(row.get('Start_Timestamp'))
            end = number(row.get('End_Timestamp'))
            name = row.get('Function', row.get('Function_Name', row.get('Name', 'unknown')))
            if start is not None and end is not None and end >= start:
                hips[name][0] += 1
                hips[name][1] += end - start
    for path in directory.glob('worker-*/raw/*counter_collection.csv'):
        for row in csv_rows(path):
            value = number(row.get('Counter_Value'))
            if value is None:
                continue
            gpu = str(row.get('Agent_Id', '?')).replace('Agent ', '')
            key = (path.parent.parent.name, row.get('Process_Id'), row.get('Dispatch_Id'), gpu)
            d = counter_dispatch.setdefault(
                key,
                {
                    'gpu': gpu,
                    'name': row.get('Kernel_Name', 'unknown'),
                    'start': number(row.get('Start_Timestamp')),
                    'end': number(row.get('End_Timestamp')),
                    'c': {},
                },
            )
            # SDK may emit instances; sum actual rows, not a missing value of zero.
            cn = row.get('Counter_Name', '')
            d['c'][cn] = d['c'].get(cn, 0) + value
    required = {
        'SQ_INSTS_VALU_ADD_F32',
        'SQ_INSTS_VALU_MUL_F32',
        'SQ_INSTS_VALU_FMA_F32',
        'SQ_INSTS_VALU_TRANS_F32',
        'SQ_INSTS_VALU_MFMA_MOPS_F32',
        'SQ_INSTS_VALU_MFMA_MOPS_F16',
        'SQ_INSTS_VALU_MFMA_MOPS_BF16',
        'TCC_EA_RDREQ_32B_sum',
        'TCC_EA_RDREQ_sum',
        'TCC_EA_WRREQ_64B_sum',
        'TCC_EA_WRREQ_sum',
    }
    points = {}
    missing = 0
    for d in counter_dispatch.values():
        c = d['c']
        dt = (d['end'] - d['start']) if d['start'] is not None and d['end'] is not None else 0
        if not required.issubset(c) or dt <= 0:
            missing += 1
            continue
        fp32 = (
            64
            * (
                c['SQ_INSTS_VALU_ADD_F32']
                + c['SQ_INSTS_VALU_MUL_F32']
                + 2 * c['SQ_INSTS_VALU_FMA_F32']
                + c['SQ_INSTS_VALU_TRANS_F32']
            )
            + 512 * c['SQ_INSTS_VALU_MFMA_MOPS_F32']
        )
        bf16 = 512 * c['SQ_INSTS_VALU_MFMA_MOPS_BF16']
        fp16 = 512 * c['SQ_INSTS_VALU_MFMA_MOPS_F16']
        read = 32 * c['TCC_EA_RDREQ_32B_sum'] + 64 * (c['TCC_EA_RDREQ_sum'] - c['TCC_EA_RDREQ_32B_sum'])
        write = 64 * c['TCC_EA_WRREQ_64B_sum'] + 32 * (c['TCC_EA_WRREQ_sum'] - c['TCC_EA_WRREQ_64B_sum'])
        if min(read, write, fp32, bf16, fp16) < 0:
            missing += 1
            continue
        p = points.setdefault(
            (d['gpu'], d['name']), dict(gpu=d['gpu'], name=d['name'], calls=0, ns=0, bytes=0, fp32=0, bf16=0, fp16=0)
        )
        for k, v in {'calls': 1, 'ns': dt, 'bytes': read + write, 'fp32': fp32, 'bf16': bf16, 'fp16': fp16}.items():
            p[k] += v
    rows = []
    for item in kernels.values():
        ds = sorted(item.pop('durations'))
        item.update(
            calls=len(ds),
            total_ms=sum(ds) / 1e6,
            mean_us=sum(ds) / len(ds) / 1e3,
            p50_us=ds[len(ds) // 2] / 1e3,
            p95_us=ds[min(len(ds) - 1, math.ceil(0.95 * len(ds)) - 1)] / 1e3,
        )
        rows.append(item)
    rows.sort(key=lambda x: x['total_ms'], reverse=True)
    roof = []
    for p in points.values():
        flops = p['fp32'] + p['bf16'] + p['fp16']
        p.update(total_ms=p.pop('ns') / 1e6, covered_flops=flops)
        p['gflops'] = flops / (p['total_ms'] * 1e6)
        p['hbm_gbs'] = p['bytes'] / (p['total_ms'] * 1e6)
        p['intensity'] = flops / p['bytes'] if p['bytes'] > 0 else None
        p['precision'] = (
            'BF16 matrix'
            if p['bf16'] > p['fp32'] + p['fp16']
            else ('FP16 matrix' if p['fp16'] > p['fp32'] else 'FP32 / mixed')
        )
        roof.append(p)
    roof.sort(key=lambda x: x['total_ms'], reverse=True)
    gpus = []
    for gpu, intervals in sorted(gpu_intervals.items()):
        span = max(b for a, b in intervals) - min(a for a, b in intervals)
        active = intervals_union(intervals)
        gpus.append(
            {
                'agent': gpu,
                'hardware': agents.get(gpu, {}),
                'dispatches': len(intervals),
                'span_ms': span / 1e6,
                'active_union_ms': active / 1e6,
                'activity_in_recorded_span_pct': 100 * active / span if span else 0,
            }
        )
    analysis = []
    if rows:
        total = sum(x['total_ms'] for x in rows)
        cats = collections.defaultdict(float)
        for r in rows:
            cats[r['category']] += r['total_ms']
        winner = max(cats, key=cats.get)
        analysis.append(
            {
                'code': 'dominant_category',
                'category': winner,
                'kernel_sum_pct': 100 * cats[winner] / total,
                'meaning': 'Part du temps cumulé des noyaux enregistrés, tous GPU confondus. Ce cumul peut dépasser le temps mural.',
            }
        )
        analysis.append(
            {
                'code': 'top_kernel',
                'name': rows[0]['name'],
                'kernel_sum_pct': 100 * rows[0]['total_ms'] / total,
                'suggestion': 'Commencer par ce noyau pour comparer les moteurs, les fusions et les formats de calcul, à charge identique.',
            }
        )
        if (
            sum(r['calls'] for r in rows) > 1000
            and sum(r['total_ms'] for r in rows) / sum(r['calls'] for r in rows) < 0.05
        ):
            analysis.append(
                {
                    'code': 'small_kernels',
                    'suggestion': 'Beaucoup de noyaux courts : étudier graphes, fusions et coûts de lancement. Cette trace ne mesure pas à elle seule le coût des lancements CPU.',
                }
            )
    return {
        'kernels': rows[:200],
        'kernel_count': len(rows),
        'dispatches': sum(r['calls'] for r in rows),
        'gpus': gpus,
        'hip_apis': [
            {'name': n, 'calls': v[0], 'cpu_sum_ms': v[1] / 1e6}
            for n, v in sorted(hips.items(), key=lambda x: x[1][1], reverse=True)[:30]
        ],
        'roofline': roof[:200],
        'counter_dispatches': len(counter_dispatch),
        'incomplete_counter_dispatches': missing,
        'analysis': analysis,
        'limits': [
            'Capture instrumentée : les compteurs peuvent sérialiser les noyaux et ralentir la génération. Ces temps ne représentent pas un débit normal sans profilage.',
            'Moteur partagé : la capture peut inclure plusieurs requêtes et ne permet pas de les attribuer individuellement. Aucun prompt ni texte de conversation n’est inclus.',
            'Roofline HBM ciblé : VALU FP32 + MFMA FP32/FP16/BF16. FP64, VALU FP16 et opérations entières non couvertes ; absence de FLOPs couverts ne signifie pas absence de calcul.',
            'Noyaux NCCL/RCCL exclus des compteurs pour éviter la sérialisation des collectifs ; leur coût GPU complet ne peut pas être conclu de ce rapport.',
            'Le roofline complet MI210 exige trois passes ; cette capture live effectue une passe. Les plafonds du graphique sont des spécifications constructeur, pas des plafonds mesurés.',
            'Les timestamps sont ceux du SDK. Activité = union des intervalles observés / leur étendue, pas utilisation moyenne sur toute la durée demandée.',
        ],
    }


def svg_roof(report):
    # Theoretical *per GPU* MI210 limits. Do not mix sum across TP ranks with one GPU ceiling.
    w, h = 900, 450
    x0, y0 = 85, 365
    pw, ph = 740, 285

    def x(v):
        return x0 + (math.log10(max(0.01, v)) + 2) / 7 * pw

    def y(v):
        return y0 - (math.log10(max(0.1, v)) + 1) / 7 * ph

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="Targeted HBM roofline per GPU"><rect width="900" height="450" fill="#101510"/><g fill="#dce4da" font-family="sans-serif" font-size="13"><text x="85" y="25">MI210 · HBM roofline · per GPU · covered operations only</text>'
    ]
    for z in range(-2, 6):
        px = x(10**z)
        out.append(f'<path d="M {px} 80 V 365" stroke="#344334"/><text x="{px}" y="388">10^{z}</text>')
    for z in range(0, 7):
        py = y(10**z)
        out.append(f'<path d="M 85 {py} H 825" stroke="#344334"/><text x="10" y="{py + 4}">10^{z}</text>')
    for peak, color, label, yy in (
        (181000, '#c5ed76', 'BF16/FP16 matrix: 181 TFLOP/s', 47),
        (45300, '#d7acf1', 'FP32 matrix: 45.3 TFLOP/s', 63),
        (22600, '#71c6e8', 'FP32 vector: 22.6 TFLOP/s', 79),
    ):
        values = [0.01 * 10 ** (i * 7 / 100) for i in range(101)]
        coords = ' '.join(f'{x(v):.2f},{y(min(1600 * v, peak)):.2f}' for v in values)
        out.append(
            f'<polyline points="{coords}" fill="none" stroke="{color}"/><text x="85" y="{yy}" fill="{color}">{label} · HBM: 1600 GB/s (vendor)</text>'
        )
    for p in report.get('roofline', []):
        if not p['intensity'] or p['gflops'] <= 0:
            continue
        xx = x(p['intensity'])
        yy = y(p['gflops'])
        if not (x0 <= xx <= 825 and 80 <= yy <= 365):
            continue
        out.append(
            f'<circle cx="{xx:.2f}" cy="{yy:.2f}" r="4" fill="'
            + ('#c5ed76' if p['precision'] != 'FP32 / mixed' else '#71c6e8')
            + '"><title>'
            + html.escape(f"Agent {p['gpu']} | {p['name']} | {p['intensity']:.2f} FLOP/B | {p['gflops']:.2f} GFLOP/s")
            + '</title></circle>'
        )
    out.append(
        '<text x="340" y="425">Arithmetic intensity (covered FLOP / HBM byte)</text><text x="10" y="445">Y: covered GFLOP/s · log axes · points aggregate repeated dispatches of the same kernel and GPU</text></g></svg>'
    )
    return ''.join(out)


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Enable(Strict):
    enabled: bool


class Start(Strict):
    lease: str
    mode: Literal['trace', 'roofline']
    seconds: Literal[3, 5, 10] = 5
    session: str = ''
    maintenance: bool = False


class Manager:
    def __init__(self, a, cache=CACHE):
        self.a = a
        self.cache = Path(cache)
        self.root = self.cache / 'jobs'
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.guard = threading.RLock()
        self.leases = {}
        self.events = {}
        self.started = time.time()
        for path in self.root.glob('*/job.json'):
            try:
                j = read_json(path)
                if j.get('state') not in TERMINAL and not (
                    (j.get('mode') == 'roofline' or j.get('state') == 'restoring')
                    and full_service_active(j['id'], j.get('mode') == 'trace')
                ):
                    if j.get('mode') == 'trace' and j.get('state') == 'capturing':
                        atomic(
                            self.cache / 'maintenance.json',
                            {
                                'job': j['id'],
                                'started': time.time(),
                                'engine_touched': True,
                                'expires': time.time() + 1000,
                            },
                        )
                        atomic(
                            self.cache / 'unsafe.json',
                            {'job': j['id'], 'reason': 'Web restarted during attachment', 'at': time.time()},
                        )
                    j.update(
                        state='interrupted',
                        message='Le service a redémarré ; réarmer manuellement après la restauration éventuelle.',
                        finished=time.time(),
                    )
                    atomic(path, j)
            except (OSError, ValueError):
                pass
        marker = self.cache / 'maintenance.json'
        if marker.is_file():
            try:
                previous = read_json(marker)
                identity = previous.get('job', '')
                job = read_json(self.root / identity / 'job.json')
                if (
                    re.fullmatch('[a-f0-9]{32}', identity)
                    and job.get('state') in TERMINAL
                    and not full_service_active(identity)
                ):
                    if previous.get('engine_touched'):
                        subprocess.run(
                            [
                                'systemctl',
                                '--user',
                                'start',
                                '--no-block',
                                'kchat-profiler-recover@' + identity + '.service',
                            ],
                            check=True,
                            capture_output=True,
                            timeout=10,
                        )
                    else:
                        marker.unlink()
            except (OSError, ValueError, subprocess.SubprocessError):
                pass

    def authorize(self, request):
        u = self.a.user(request)
        if u.get('email', '').strip().lower() not in EMAILS:
            raise HTTPException(403, 'Profilage réservé aux comptes autorisés.')
        return u

    def key(self, r):
        return self.a.digest(r.cookies.get(self.a.COOKIE, ''))

    def capabilities(self, r):
        u = self.a.user(r)
        allowed = u.get('email', '').strip().lower() in EMAILS
        if not allowed:
            return {'allowed': False}
        return {
            'allowed': True,
            'enabled': False,
            'ready': installation_ready(self.cache),
            'durations': [3, 5, 10],
            'lease_ttl': 300,
            'retention_days': None,
            'retention_policy': 'until_user_deletion',
            'versions': read_json(self.cache / 'ready.json') if (self.cache / 'ready.json').is_file() else {},
            'common_capture': False,
            'roofline_maintenance': True,
            'active_responses': len(self.a.running),
        }

    def enable(self, r, p):
        self.authorize(r)
        key = self.key(r)
        with self.guard:
            self.leases = {k: v for k, v in self.leases.items() if v[1] > time.time()}
            self.leases.pop(key, None)
            if not p.enabled:
                return {'enabled': False}
            if not installation_ready(self.cache):
                raise HTTPException(409, 'Installation ou détachement à vérifier.')
            token = secrets.token_urlsafe(32)
            self.leases[key] = (token, time.time() + 300)
            return {'enabled': True, 'lease': token, 'expires': time.time() + 300}

    def job(self, identity, owner):
        if not re.fullmatch('[a-f0-9]{32}', identity):
            raise HTTPException(404, 'Capture introuvable.')
        path = self.root / identity / 'job.json'
        try:
            j = read_json(path)
        except (OSError, ValueError):
            raise HTTPException(404, 'Capture introuvable.')
        if j.get('owner') != owner:
            raise HTTPException(404, 'Capture introuvable.')
        return j

    @staticmethod
    def public(j):
        return {k: v for k, v in j.items() if k not in ('owner', 'login', 'session')}

    def list(self, r):
        u = self.authorize(r)
        jobs = []
        for path in self.root.glob('*/job.json'):
            try:
                j = read_json(path)
                if j.get('owner') == u['id']:
                    jobs.append(self.public(j))
            except (OSError, ValueError):
                pass
        return {'jobs': sorted(jobs, key=lambda x: x['created'], reverse=True)}

    def start(self, r, p):
        u = self.authorize(r)
        if (
            p.mode == 'trace'
            and (self.cache / 'ready.json').is_file()
            and not read_json(self.cache / 'ready.json').get('trace_ready', True)
        ):
            raise HTTPException(409, 'Validation de l’attachement live encore en cours.')
        if p.mode == 'roofline' and not p.maintenance:
            raise HTTPException(422, 'Le bouton roofline doit autoriser la maintenance automatique.')
        if p.session:
            self.a.owned_session(p.session, u['id'])
        if not installation_ready(self.cache):
            raise HTTPException(409, 'Profilage indisponible.')
        with self.guard:
            entry = self.leases.get(self.key(r))
            if not entry or entry[1] < time.time() or not secrets.compare_digest(entry[0], p.lease):
                raise HTTPException(403, 'Réactiver le profilage pour cette capture.')
            lock = (self.cache / 'capture.lock').open('a+')
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.close()
                raise HTTPException(409, 'Une capture est déjà en cours sur le moteur.')
            try:
                if any(read_json(f).get('state') not in TERMINAL for f in self.root.glob('*/job.json')):
                    raise HTTPException(409, 'Une capture est déjà en cours.')
                if sum(f.stat().st_size for f in self.root.rglob('*') if f.is_file()) > MAX_BYTES:
                    raise HTTPException(507, 'Supprimer des rapports avant une nouvelle capture (512 Mio).')
                identity = uuid.uuid4().hex
                directory = self.root / identity
                directory.mkdir(mode=0o700)
                j = dict(
                    id=identity,
                    owner=u['id'],
                    session=p.session,
                    created=time.time(),
                    state='armed',
                    mode=p.mode,
                    seconds=p.seconds,
                    maintenance=p.maintenance,
                    message='En attente d’une génération de ce compte (60 s maximum).',
                )
                atomic(directory / 'job.json', j)
                event = threading.Event()
                self.events[identity] = event
                self.leases.pop(self.key(r), None)
                threading.Thread(
                    target=self.worker, args=(j, event, lock), daemon=True, name='kchat-gpu-profiler'
                ).start()
            except BaseException:
                lock.close()
                raise
        return self.public(j)

    def active_own(self, j):
        for sid in list(self.a.running):
            if j['session'] and sid != j['session']:
                continue
            with self.a.db() as c:
                row = c.execute('SELECT owner FROM sessions WHERE id=?', (sid,)).fetchone()
            if row and row['owner'] == j['owner']:
                return True
        return False

    def update(self, j, **changes):
        with self.guard:
            j.update(changes)
            atomic(self.root / j['id'] / 'job.json', j)

    def worker(self, j, event, lock):
        launched = False
        try:
            if j['mode'] == 'roofline':
                atomic(
                    self.cache / 'maintenance.json',
                    {'job': j['id'], 'started': time.time(), 'engine_touched': False, 'expires': time.time() + 3000},
                )
                self.update(
                    j,
                    state='waiting_idle',
                    message='Roofline complet demandé : attente de la fin des réponses en cours avant maintenance automatique.',
                )
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline and not event.is_set():
                    if not self.a.running:
                        break
                    event.wait(0.5)
                else:
                    self.update(
                        j,
                        state='cancelled' if event.is_set() else 'expired',
                        message='Aucune interruption effectuée.',
                        finished=time.time(),
                    )
                    return
                result = subprocess.run(
                    ['systemctl', '--user', 'start', '--no-block', 'kchat-profiler-full@' + j['id'] + '.service'],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if result.returncode:
                    raise RuntimeError('Impossible de démarrer la tâche roofline supervisée.')
                launched = True
                return
            deadline = time.monotonic() + 60
            from gpu_profiler_runtime import engine_metrics, collect

            while not event.is_set() and time.monotonic() < deadline:
                if self.active_own(j) and engine_metrics().get('running', 0) > 0:
                    break
                event.wait(0.25)
            else:
                self.update(
                    j,
                    state='cancelled' if event.is_set() else 'expired',
                    message='Capture annulée.'
                    if event.is_set()
                    else 'Aucune génération détectée. Réactiver puis lancer un message.',
                    finished=time.time(),
                )
                return
            self.update(
                j, state='capturing', message='Capture en cours ; détachement automatique à la fin de la fenêtre.'
            )
            collect(self.root / j['id'], j['seconds'], lambda s: self.update(j, message=s))
            if event.is_set():
                self.update(j, state='cancelled', message='Capture détachée et annulée.', finished=time.time())
                return
            self.update(j, state='analyzing', message='Analyse des traces HIP et des noyaux GPU.')
            report = analyze(self.root / j['id'])
            report['limits'] = [
                'Traces HIP et noyaux GPU sur les deux workers réels ; aucun compteur matériel ni estimation FLOP/HBM dans ce mode.',
                'Moteur partagé : plusieurs requêtes peuvent apparaître dans la capture, sans attribution individuelle. Aucun prompt ni texte de conversation n’est inclus.',
                'Les appels HIP sont des durées CPU, pas des durées GPU. Les sommes de noyaux de plusieurs GPU peuvent dépasser le temps mural.',
                'L’activité est l’union des intervalles enregistrés divisée par leur étendue, pas une utilisation sur toute la fenêtre demandée.',
                'Les traces instrumentent le moteur : mesurer le débit normal séparément, sans capture active.',
            ]
            metadata = read_json(self.root / j['id'] / 'capture.json')
            report['capture'] = metadata
            report['job'] = self.public(j)
            if not report['dispatches']:
                raise RuntimeError('Aucun noyau enregistré ; aucun résultat de performance ne sera annoncé.')
            atomic(self.root / j['id'] / 'report.json', report)
            (self.root / j['id'] / 'report.md').write_text(markdown(report), encoding='utf-8')
            archive_capture(self.root / j['id'])
            state = 'complete' if metadata['complete'] else 'partial'
            self.update(
                j,
                state=state,
                message='Rapport disponible.'
                if state == 'complete'
                else 'Rapport partiel : consulter les limites et les journaux.',
                dispatches=report['dispatches'],
                finished=time.time(),
            )
        except Exception as e:
            self.update(j, state='failed', message=str(e)[:800], finished=time.time())
            if j['mode'] == 'trace':
                from gpu_profiler_runtime import engine_metrics

                if (self.cache / 'unsafe.json').exists() or 'running' not in engine_metrics():
                    atomic(
                        self.cache / 'maintenance.json',
                        {'job': j['id'], 'started': time.time(), 'engine_touched': True, 'expires': time.time() + 1000},
                    )
                    self.update(
                        j,
                        state='restoring',
                        message='Capture interrompue ; restauration automatique du modèle en cours.',
                    )
                    subprocess.run(
                        [
                            'systemctl',
                            '--user',
                            'start',
                            '--no-block',
                            'kchat-profiler-recover@' + j['id'] + '.service',
                        ],
                        check=True,
                        capture_output=True,
                        timeout=10,
                    )
        finally:
            if j['mode'] == 'roofline' and not launched:
                marker = self.cache / 'maintenance.json'
                if marker.exists() and read_json(marker).get('job') == j['id']:
                    marker.unlink()
            lock.close()
            with self.guard:
                self.events.pop(j['id'], None)

    def cancel(self, r, identity):
        u = self.authorize(r)
        j = self.job(identity, u['id'])
        with self.guard:
            event = self.events.get(identity)
            if j['state'] in TERMINAL:
                return self.public(j)
            (self.root / identity / 'cancel.request').touch(mode=0o600)
            if event:
                event.set()
            self.update(
                j,
                cancel_requested=True,
                message='Annulation demandée ; attendre le détachement ou la restauration automatique du moteur.',
            )
        return self.public(j)

    def result(self, r, identity):
        u = self.authorize(r)
        j = self.job(identity, u['id'])
        p = self.root / identity / 'report.json'
        if not p.is_file():
            raise HTTPException(409, 'Rapport non disponible.')
        return read_json(p)

    def download(self, r, identity, kind):
        u = self.authorize(r)
        j = self.job(identity, u['id'])
        if j['state'] not in TERMINAL:
            raise HTTPException(409, 'Attendre la fin de la capture.')
        directory = self.root / identity
        if kind == 'raw':
            dest = directory / 'raw.zip'
            with self.guard:
                if not dest.exists():
                    archive_capture(directory)
            return FileResponse(dest, filename='kchat-profile-' + identity + '.zip')
        filenames = {'json': 'report.json', 'markdown': 'report.md', 'roofline': 'roofline.svg'}
        if kind not in filenames:
            raise HTTPException(404)
        p = directory / filenames[kind]
        if not p.is_file():
            raise HTTPException(404)
        return FileResponse(
            p,
            filename=p.name,
            media_type='image/svg+xml' if kind == 'roofline' else None,
            content_disposition_type='inline' if kind == 'roofline' else 'attachment',
        )

    def delete(self, r, identity):
        u = self.authorize(r)
        j = self.job(identity, u['id'])
        if j['state'] not in TERMINAL:
            raise HTTPException(409, 'Annuler et attendre le détachement avant de supprimer.')
        with self.guard:
            shutil.rmtree(self.root / identity)
        return {'ok': True}


def archive_capture(directory):
    directory = Path(directory)
    target = directory / 'raw.zip'
    temporary = directory / 'raw.pending.zip'
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        for path in directory.rglob('*'):
            if (
                path.is_file()
                and not path.is_symlink()
                and path.name not in ('raw.zip', 'raw.pending.zip', 'job.json')
                and not path.name.endswith('.tmp')
                and not path.name.startswith('engine-pass-')
                and path.name != 'maintenance.log'
            ):
                archive.write(path, str(path.relative_to(directory)))
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip() is not None:
            raise RuntimeError('Archive CRC verification failed; raw files retained.')
    temporary.replace(target)
    target.chmod(0o600)
    # Preserve the verified ZIP and report; remove only known generated CSV trees.
    for child in list(directory.iterdir()):
        if (
            child.is_dir()
            and not child.is_symlink()
            and (child.name.startswith(('worker-', 'pass-')) or child.name == 'joined')
        ):
            shutil.rmtree(child)


def markdown(r):
    c = r['capture']
    lines = [
        '# KChat · GPU profiling',
        f"Model: {c.get('model')} · {c.get('seconds')} s requested · {r['dispatches']} GPU dispatches",
        '',
        '## Scope and limitations',
    ] + ['- ' + v for v in r['limits']]
    lines += ['', '## GPU activity', 'Agent | Dispatches | Recorded span ms | Active union ms', '---|---:|---:|---:']
    for g in r['gpus']:
        lines.append(f"{g['agent']} | {g['dispatches']} | {g['span_ms']:.3f} | {g['active_union_ms']:.3f}")
    lines += [
        '',
        '## Top GPU kernels',
        'Agent | Kernel | Calls | Sum ms | p50 us | p95 us',
        '---|---|---:|---:|---:|---:',
    ]
    for k in r['kernels'][:30]:
        lines.append(
            f"{k['gpu']} | {k['name'].replace('|', '/')} | {k['calls']} | {k['total_ms']:.3f} | {k['p50_us']:.3f} | {k['p95_us']:.3f}"
        )
    lines += [
        '',
        '## Targeted HBM roofline',
        'Agent | Kernel | Covered GFLOP/s | HBM GB/s | Covered FLOP/B',
        '---|---|---:|---:|---:',
    ]
    for p in r['roofline'][:30]:
        lines.append(
            f"{p['gpu']} | {p['name'].replace('|', '/')} | {p['gflops']:.3f} | {p['hbm_gbs']:.3f} | {p['intensity'] if p['intensity'] is not None else 'unavailable'}"
        )
    lines += ['', '## Analysis'] + [json.dumps(x, ensure_ascii=False) for x in r['analysis']]
    if r.get('full_roofline'):
        full = r['full_roofline']
        lines += [
            '',
            '## Full three-pass empirical roofline',
            'Native kernel/grid/occurrence join; instrumented durations averaged across passes.',
            'GPU | Per-pass dispatch counts | Joined dispatches | Matching counts',
            '---|---|---:|---',
        ]
        for j in full['joins']:
            lines.append(f"{j['rank']} | {j['rows_per_pass']} | {j['joined_rows']} | {j['matching_occurrences']}")
        lines += [
            '',
            'GPU | Kernel | BF16 GFLOP/s | FP32 GFLOP/s | HBM GB/s | BF16 FLOP/HBM byte',
            '---|---|---:|---:|---:|---:',
        ]
        for p in full['points'][:40]:
            ns = p['duration_ns']
            traffic = p['traffic']['HBM']
            lines.append(
                f"{p['gpu']} | {p['name'].replace('|', '/')} | {p['ops']['BF16'] / ns:.3f} | {p['ops']['FP32'] / ns:.3f} | {traffic / ns:.3f} | {p['ops']['BF16'] / traffic if traffic > 0 else 'unavailable'}"
            )
        lines += [
            '',
            '## Measured AMD microbenchmark references',
            '```json',
            json.dumps(full['peaks'], indent=2),
            '```',
            'The microbenchmark is an empirical reference, not an absolute architectural limit.',
        ]
        lines += [json.dumps(x, ensure_ascii=False) for x in full.get('analysis', [])]
    return '\n'.join(lines) + '\n'


def register(a):
    m = Manager(a)
    a.gpu_profiler = m

    @a.app.middleware('http')
    async def maintenance_gate(request, call_next):
        if (
            request.method == 'POST'
            and re.fullmatch('/api/sessions/[^/]+/chat', request.url.path)
            and (m.cache / 'maintenance.json').exists()
        ):
            from fastapi.responses import JSONResponse

            return JSONResponse(
                {
                    'detail': 'Analyse roofline en maintenance. Le modèle sera remis en service automatiquement ; patienter avant une nouvelle réponse.'
                },
                status_code=503,
                headers={'Retry-After': '60', 'Cache-Control': 'no-store'},
            )
        return await call_next(request)

    @a.app.get('/api/profiling/capabilities')
    def cap(request: Request):
        return m.capabilities(request)

    @a.app.post('/api/profiling/enable')
    def enable(p: Enable, request: Request):
        return m.enable(request, p)

    @a.app.get('/api/profiling/jobs')
    def listing(request: Request):
        return m.list(request)

    @a.app.post('/api/profiling/jobs')
    def start(p: Start, request: Request):
        return m.start(request, p)

    @a.app.get('/api/profiling/jobs/{identity}')
    def status(identity: str, request: Request):
        return m.public(m.job(identity, m.authorize(request)['id']))

    @a.app.post('/api/profiling/jobs/{identity}/cancel')
    def cancel(identity: str, request: Request):
        return m.cancel(request, identity)

    @a.app.get('/api/profiling/jobs/{identity}/report')
    def report(identity: str, request: Request):
        return m.result(request, identity)

    @a.app.get('/api/profiling/jobs/{identity}/roofline')
    def roofline(identity: str, request: Request, gpu: int = 0, dtype: str = 'BF16', memory: str = 'ALL'):
        report = m.result(request, identity)
        from gpu_profiler_charts import roofline_svg
        from fastapi.responses import Response

        try:
            return Response(
                roofline_svg(report, gpu, dtype, memory),
                media_type='image/svg+xml',
                headers={'Cache-Control': 'no-store'},
            )
        except (ValueError, KeyError):
            raise HTTPException(422, 'Graphique non disponible pour cette sélection.')

    @a.app.get('/api/profiling/jobs/{identity}/download/{kind}')
    def download(identity: str, kind: str, request: Request):
        return m.download(request, identity, kind)

    @a.app.delete('/api/profiling/jobs/{identity}')
    def delete(identity: str, request: Request):
        return m.delete(request, identity)
