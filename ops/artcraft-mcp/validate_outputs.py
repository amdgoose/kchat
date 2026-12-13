import hashlib, json, subprocess, tarfile, xml.etree.ElementTree as ET, zipfile
from pathlib import Path
import numpy as np, openpyxl, pymupdf
from PIL import Image

ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')
reports = json.loads((ROOT / 'smoke-results.json').read_text())
out = ROOT / 'verified-fixtures'
out.mkdir(exist_ok=True)
process = subprocess.run(
    ['docker', 'exec', 'kchat-craft-expansion-lab', 'tar', '-C', '/workspace', '-czf', '-', *reports],
    capture_output=True,
    check=True,
)
(ROOT / 'verified-fixtures.tar.gz').write_bytes(process.stdout)
with tarfile.open(ROOT / 'verified-fixtures.tar.gz') as archive:
    archive.extractall(out, filter='data')
checks = {}
for app, row in reports.items():
    assert row['status'] == 'PASS'
    files = []
    for meta in row['files']:
        file = out / Path(meta['path']).relative_to('/workspace')
        assert file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest() == meta['sha256']
        files.append(file)
    for file in files:
        if file.suffix == '.png':
            with Image.open(file) as image:
                image.verify()
        if file.suffix in ('.docx', '.pptx', '.xlsx'):
            with zipfile.ZipFile(file) as archive:
                assert archive.testzip() is None
        if file.suffix == '.svg':
            assert ET.parse(file).getroot().tag.endswith('svg')
    checks[app] = {'status': 'PASS', 'files_verified': len(files)}
workbook = openpyxl.load_workbook(out / 'gridcraft/validation.xlsx', data_only=True)
assert workbook.active['B5'].value == 38
checks['gridcraft']['sum'] = 38
with pymupdf.open(out / 'pdfcraft/validation.pdf') as pdf:
    assert len(pdf) == 1 and pdf[0].rotation == 90 and '12 7 19' in pdf[0].get_text()
    checks['pdfcraft']['rotation'] = 90
audio = out / 'soundcraft/validation.wav'
probe = json.loads(
    subprocess.check_output(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', str(audio)], text=True)
)
duration = float(probe['format']['duration'])
assert 0.9 <= duration <= 1.1
raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(audio), '-f', 'f32le', '-ac', '1', '-'])
samples = np.frombuffer(raw, dtype=np.float32)
assert np.sqrt(np.mean(samples**2)) > 0.001
checks['soundcraft'].update(duration_seconds=duration, signal_nonzero=True)
for app in ['texturecraft', 'materialcraft']:
    assert list((out / app / 'textures').glob('*.png'))
with Image.open(out / 'photocraft/validation.png') as image:
    assert image.size == (64, 48) and image.convert('RGB').getpixel((0, 0)) == (51, 102, 204)
checks['photocraft']['dimensions'] = [64, 48]
(ROOT / 'output-validation.json').write_text(json.dumps(checks, indent=2))
print(
    'Verified outputs for',
    len(checks),
    'apps; SUM=38; PDF rotation=90; audio=',
    duration,
    's, nonzero signal; image pixels correct.',
)
