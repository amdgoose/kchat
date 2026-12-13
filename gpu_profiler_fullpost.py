"""Offline multi-pass joining using ROCm Compute Profiler's native converters.
Runs in its isolated Python environment, after collection is detached.
"""

import argparse, collections, csv, json, math, sys, types
from pathlib import Path

sys.path.insert(0, '/opt/rocm/libexec/rocprofiler-compute')
import rocprof_compute_base  # vendor import order avoids its circular imports
import pandas as pd
from utils.utils import v3_counter_csv_to_v2_csv
from utils.specs import generate_machine_specs
from rocprof_compute_profile.profiler_base import RocProfCompute_Base


def run(root, ranks=(0, 1)):
    root = Path(root)
    plan = json.loads((root / 'plan.json').read_text())
    required = set(sum(plan['passes'], []))
    receipts = []
    points = []
    specs = generate_machine_specs(None)
    specdf = specs.get_class_members()
    specdf['workload_name'] = 'kchat_model_full_roofline'
    specdf['command'] = 'fixed vLLM request, 8 output tokens, seed 123'
    specdf['ip_blocks'] = 'SQ|LDS|SQC|TA|TD|TCP|TCC|SPI|CPC|CPF|roofline'
    for rank in ranks:
        out = root / 'joined' / f'worker-{rank}'
        out.mkdir(parents=True, exist_ok=True)
        frames = []
        files = []
        counts = []
        for n in range(3):
            raw = root / f'pass-{n}' / f'worker-{rank}' / 'raw'
            counter = next(raw.glob('*counter_collection.csv'))
            agent = next(raw.glob('*agent_info.csv'))
            copy = out / f'counter_{n}.csv'
            data = pd.read_csv(counter)
            data['Agent_Id'] = data['Agent_Id'].astype(str).str.replace('Agent ', '', regex=False).astype('int64')
            data.to_csv(copy, index=False)
            dst = out / f'pmc_perf_{n}.csv'
            v3_counter_csv_to_v2_csv(str(copy), str(agent), str(dst))
            frame = pd.read_csv(dst)
            assert set(frame.GPU_ID.unique()) == {rank}, 'Worker/GPU rank mismatch'
            frames.append(frame)
            files.append(str(dst))
            keys = frame.groupby(['Kernel_Name', 'Grid_Size', 'GPU_ID', 'Workgroup_Size']).size()
            counts.append({str(k): int(v) for k, v in keys.items()})
        # Native tool joins each kernel/grid occurrence. Record mismatches explicitly.
        args = argparse.Namespace(
            path=files, join_type='grid', format_rocprof_output='csv', hip_trace=False, kokkos_trace=False, verbose=1
        )
        joined = RocProfCompute_Base.join_prof(types.SimpleNamespace(get_args=lambda: args))
        joined.to_csv(out / 'pmc_perf.csv', index=False)
        complete = (
            counts[0] == counts[1] == counts[2]
            and all(c in joined.columns for c in required)
            and not joined[list(required)].isna().any().any()
        )
        receipts.append(
            {
                'rank': rank,
                'rows_per_pass': [len(f) for f in frames],
                'joined_rows': len(joined),
                'matching_occurrences': complete,
                'counter_columns': sorted(required.intersection(joined.columns)),
            }
        )
        specdf.to_csv(out / 'sysinfo.csv', index=False)
        (out / 'profiling_config.yaml').write_text('format_rocprof_output: csv\njoin_type: grid\nroof_only: true\n')
        __import__('shutil').copy2(root / 'peaks' / 'roofline.csv', out / 'roofline.csv')
        usable = joined.dropna(subset=list(required)) if required.issubset(joined.columns) else joined.iloc[0:0]
        for name, group in usable.groupby('Kernel_Name'):
            ns = float((group.End_Timestamp - group.Start_Timestamp).sum())
            if ns <= 0:
                continue
            c = {key: float(group[key].sum()) for key in required}
            ops = {}
            for dt in ('16', '32', '64'):
                ops['FP' + dt] = (
                    64
                    * (
                        c['SQ_INSTS_VALU_ADD_F' + dt]
                        + c['SQ_INSTS_VALU_MUL_F' + dt]
                        + 2 * c['SQ_INSTS_VALU_FMA_F' + dt]
                        + c['SQ_INSTS_VALU_TRANS_F' + dt]
                    )
                    + 512 * c['SQ_INSTS_VALU_MFMA_MOPS_F' + dt]
                )
            ops['BF16'] = 512 * c['SQ_INSTS_VALU_MFMA_MOPS_BF16']
            ops['I8'] = 512 * c['SQ_INSTS_VALU_MFMA_MOPS_I8']
            traffic = {
                'HBM': 32 * c['TCC_EA_RDREQ_32B_sum']
                + 64 * (c['TCC_EA_RDREQ_sum'] - c['TCC_EA_RDREQ_32B_sum'])
                + 64 * c['TCC_EA_WRREQ_64B_sum']
                + 32 * (c['TCC_EA_WRREQ_sum'] - c['TCC_EA_WRREQ_64B_sum']),
                'L2': 64
                * sum(
                    c[k]
                    for k in (
                        'TCP_TCC_WRITE_REQ_sum',
                        'TCP_TCC_ATOMIC_WITH_RET_REQ_sum',
                        'TCP_TCC_ATOMIC_WITHOUT_RET_REQ_sum',
                        'TCP_TCC_READ_REQ_sum',
                    )
                ),
                'L1': 64 * c['TCP_TOTAL_CACHE_ACCESSES_sum'],
                'LDS': 128 * (c['SQ_LDS_IDX_ACTIVE'] - c['SQ_LDS_BANK_CONFLICT']),
            }
            if any(not math.isfinite(v) or v < 0 for v in [*ops.values(), *traffic.values()]):
                continue
            points.append(
                {
                    'gpu': rank,
                    'name': name,
                    'calls': len(group),
                    'total_ms': ns / 1e6,
                    'ops': ops,
                    'traffic': traffic,
                    'duration_ns': ns,
                }
            )
    peaks = {}
    for rank in ranks:
        rows = list(csv.DictReader((root / 'peaks' / f'gpu-{rank}.csv').open()))
        values = rows[0]
        peaks[str(rank)] = {
            k: float(v) for k, v in values.items() if k and k not in ('', 'devID', 'device') and v and _numeric(v)
        }
    insights = []
    for rank in ranks:
        candidates = [p for p in points if p['gpu'] == rank and any(p['ops'].values())]
        if not candidates:
            continue
        point = max(candidates, key=lambda p: p['total_ms'])
        dtype = max(point['ops'], key=point['ops'].get)
        operations = point['ops'][dtype]
        traffic = point['traffic']['HBM']
        measured = operations / point['duration_ns']
        peak = peaks[str(rank)]
        suffix = 'Ops' if dtype == 'I8' else 'Flops'
        matrix = 'MFMA' + (dtype if dtype in ('I8', 'BF16') else 'F' + dtype[2:]) + suffix
        compute = max(peak.get(matrix, 0), peak.get(dtype + suffix, 0))
        memory = peak.get('HBMBw', 0) * operations / traffic if traffic > 0 else None
        reference = min(compute, memory) if memory is not None else compute
        insights.append(
            {
                'code': 'empirical_roofline',
                'gpu': rank,
                'name': point['name'],
                'dtype': dtype,
                'observed_gops': measured,
                'reference_gops': reference,
                'reference_ratio_pct': 100 * measured / reference if reference > 0 else None,
                'reference_regime': 'HBM' if memory is not None and memory < compute else 'compute',
                'meaning': 'Comparaison à des microbenchmarks AMD, pas une efficacité globale du moteur. Une valeur supérieure à 100 % peut dépasser ce microbenchmark particulier sans dépasser le plafond architectural.',
            }
        )
    result = {
        'joins': receipts,
        'complete': all(x['matching_occurrences'] for x in receipts),
        'points': sorted(points, key=lambda x: x['total_ms'], reverse=True),
        'peaks': peaks,
        'analysis': insights,
        'formula_source': 'ROCm Compute Profiler 3.4.0 utils/roofline_calc.py · gfx90a',
        'join_method': 'Native kernel name + grid + occurrence, matching counts checked per GPU and workgroup; durations averaged over passes.',
    }
    (root / 'full-counters.json').write_text(json.dumps(result, indent=2))
    return result


def _numeric(s):
    try:
        return math.isfinite(float(s))
    except (ValueError, TypeError):
        return False


if __name__ == '__main__':
    result = run(sys.argv[1])
    print(json.dumps({'complete': result['complete'], 'joins': result['joins'], 'kernels': len(result['points'])}))
