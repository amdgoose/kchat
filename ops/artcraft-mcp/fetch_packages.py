"""Fetch verified official packages into staging; never execute installers."""

import concurrent.futures, hashlib, json, os, subprocess, tarfile, time, urllib.request
from pathlib import Path

ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')
HEADERS = {'User-Agent': 'KChat-Craft-expansion'}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=120)


def fetch(info):
    app = info['app']
    started = time.monotonic()
    try:
        assert 'error' not in info, info
        asset = next(
            a for a in info['assets'] if a['name'] == app + '-' + info['version'].lstrip('v') + '-linux-x86_64.tar.gz'
        )
        checksum = next(a for a in info['assets'] if a['name'] == 'SHA256SUMS.txt')
        with get(checksum['url']) as source:
            sums = source.read().decode()
        expected = next(line.split()[0] for line in sums.splitlines() if line.split()[-1].lstrip('*') == asset['name'])
        assert asset.get('digest') in (None, 'sha256:' + expected), 'Release metadata mismatch'
        packages = ROOT / 'packages'
        packages.mkdir(exist_ok=True)
        archive = packages / asset['name']
        if not archive.exists():
            partial = archive.with_suffix('.part')
            with get(asset['url']) as source, partial.open('wb') as target:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
            partial.replace(archive)
        with archive.open('rb') as source:
            actual = hashlib.file_digest(source, 'sha256').hexdigest()
        assert actual == expected, 'Checksum mismatch'
        destination = ROOT / 'unpacked' / app
        destination.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as package:
            package.extractall(destination, filter='data')
        binaries = [p for p in destination.rglob(app + '-cli') if p.is_file() and p.parent.name == 'bin']
        assert len(binaries) == 1, ('CLI not unique', [str(p) for p in binaries])
        binary = binaries[0]
        binary.chmod(binary.stat().st_mode | 0o111)
        result = subprocess.run(
            [str(binary), '--help'],
            capture_output=True,
            text=True,
            timeout=15,
            env={**os.environ, 'XDG_CONFIG_HOME': str(ROOT / 'preferences')},
        )
        (ROOT / (app + '-help.txt')).write_text(result.stdout + result.stderr)
        assert result.returncode == 0, ('CLI startup failed', result.stderr[-800:])
        report = {
            **info,
            'binary': str(binary),
            'sha256': actual,
            'package': asset['name'],
            'seconds': round(time.monotonic() - started, 2),
            'status': 'VERIFIED',
        }
    except Exception as error:
        report = {**info, 'status': 'FAILED', 'error': str(error)}
    (ROOT / (app + '-package.json')).write_text(json.dumps(report, indent=2))
    print(app, report['status'], report.get('error', ''), flush=True)
    return report


with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    results = list(pool.map(fetch, json.loads((ROOT / 'releases.json').read_text())))
(ROOT / 'package-manifest.json').write_text(json.dumps(results, indent=2))
print('Verified', sum(r['status'] == 'VERIFIED' for r in results), '/', len(results), flush=True)
