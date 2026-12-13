"""SVG renderer for native three-pass counters and measured AMD ceilings."""

import html, math

DTYPES = ('BF16', 'FP16', 'FP32', 'FP64', 'I8')
LEVELS = ('ALL', 'HBM', 'L2', 'L1', 'LDS')


def roofline_svg(report, gpu=0, dtype='BF16', memory='ALL'):
    if gpu not in (0, 1) or dtype not in DTYPES or memory not in LEVELS:
        raise ValueError('Invalid plot selection')
    full = report['full_roofline']
    peak = full['peaks'][str(gpu)]
    ops = 'Ops' if dtype == 'I8' else 'Flops'
    matrix = 'MFMA' + (dtype if dtype in ('I8', 'BF16') else 'F' + dtype[2:]) + ops
    vector = dtype + ops
    ceilings = [v for v in (peak.get(matrix), peak.get(vector)) if v and v > 0]
    if not ceilings:
        raise ValueError('Measured precision ceiling unavailable')
    bound = max(ceilings)
    points = [
        (i, p)
        for i, p in enumerate(full['points'])
        if p['gpu'] == gpu and p['ops'].get(dtype, 0) > 0 and p['duration_ns'] > 0 and p.get('calls', 0) > 0
    ]
    levels = ('HBM', 'L2', 'L1', 'LDS') if memory == 'ALL' else (memory,)
    colors = {'HBM': '#efaa75', 'L2': '#82c4ef', 'L1': '#c5ed76', 'LDS': '#cda3ec'}
    xlo, xhi = -3, 5
    ylo, yhi = -1, 6
    px0, py0 = 95, 390
    pw, ph = 740, 285

    def x(v):
        return px0 + (math.log10(max(10**xlo, v)) - xlo) / (xhi - xlo) * pw

    def y(v):
        return py0 - (math.log10(max(10**ylo, v)) - ylo) / (yhi - ylo) * ph

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 470" role="img" aria-label="Measured multi-level roofline"><rect width="920" height="470" fill="#101510"/><g fill="#dce4da" font-family="sans-serif" font-size="13">',
        f'<text x="95" y="25">MI210 · GPU {gpu} · {dtype} · three-pass counters · AMD empirical ceilings</text>',
        f'<text x="95" y="47">Microbenchmark: {bound / 1000:.2f} T{ops}/s · times instrumented and averaged across replayed passes</text>',
    ]
    for z in range(xlo, xhi + 1):
        xx = x(10**z)
        out.append(f'<path d="M {xx:.2f} 100 V 390" stroke="#344334"/><text x="{xx:.2f}" y="412">10^{z}</text>')
    for z in range(0, yhi + 1):
        yy = y(10**z)
        out.append(f'<path d="M 95 {yy:.2f} H 835" stroke="#344334"/><text x="10" y="{yy + 4:.2f}">10^{z}</text>')
    for i, level in enumerate(levels):
        bw = peak.get(level + 'Bw')
        if not bw or bw <= 0:
            continue
        xxvalues = [10 ** (xlo + k * (xhi - xlo) / 100) for k in range(101)]
        coords = ' '.join(f'{x(v):.2f},{y(min(bw * v, bound)):.2f}' for v in xxvalues)
        out.append(
            f'<polyline points="{coords}" fill="none" stroke="{colors[level]}" stroke-width="2"/><text x="{95 + i * 185}" y="75" fill="{colors[level]}">{level}: {bw:.0f} GB/s</text>'
        )
        for index, p in points[:200]:
            traffic = p['traffic'].get(level, 0)
            count = p['ops'][dtype]
            if traffic <= 0:
                continue
            intensity = count / traffic
            rate = count / p['duration_ns']
            xx = x(intensity)
            yy = y(rate)
            if not (px0 <= xx <= 835 and 100 <= yy <= 390):
                continue
            title = html.escape(
                f"GPU {gpu} · {p['name']} · {level} · {intensity:.3f} {ops}/B · {rate:.3f} G{ops}/s · {p['calls']} calls · total {p['duration_ns'] / 1e6:.3f} ms · mean {p['duration_ns'] / p['calls'] / 1e3:.3f} us · {traffic:.0f} bytes · {traffic / p['duration_ns']:.3f} GB/s"
            )
            out.append(
                f'<circle cx="{xx:.2f}" cy="{yy:.2f}" r="4" fill="{colors[level]}" class="gpu-plot-point" data-point-index="{index}" data-memory="{level}" tabindex="0" role="button" aria-label="{title}"><title>{title}</title></circle>'
            )
    out += [
        '<text x="285" y="445">Arithmetic intensity (selected operations / byte at selected memory level)</text>',
        f'<text x="10" y="465">Y: G{ops}/s · logarithmic axes · each point = kernel/GPU · collectives excluded from counters</text></g></svg>',
    ]
    return ''.join(out)
