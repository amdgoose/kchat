"""Exercise two new applications via real KChat, in a disposable guarded account."""

import hashlib, json, secrets, sqlite3, sys, time
from pathlib import Path
import httpx, openpyxl, pymupdf

sys.path.insert(0, '/home/arnaud/HERMES/ops/kchat-regression')
from common import config, atomic
from runner import runtime

cfg = config()
app, language = runtime(cfg)
ROOT = Path('/home/arnaud/HERMES/experiments/artcraft-expansion-20261120')
owner = secrets.token_hex(16)
email = 'craft-expansion-' + owner + '@example.invalid'
token = secrets.token_hex(32)
sessions = []
result = {'status': 'RUNNING', 'owner': owner, 'cases': []}
atomic(ROOT / 'qa-account.json', {'owner': owner, 'email': email})
atomic(ROOT / 'live-results.json', result)
headers = {'Origin': cfg['origin'], 'X-KChat-Request': '1'}
with app.db() as db:
    db.execute(
        'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)', (owner, email, 'Test', 'Craft', '', 0, '!disabled', time.time())
    )
    db.execute(
        'INSERT INTO logins VALUES (?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), owner, time.time() + 1800)
    )
    db.execute(
        'INSERT INTO preferences VALUES (?,?)',
        (owner, json.dumps({'language': 'fr', 'theme': 'khassoum', 'color': 'lime'})),
    )
    db.execute('INSERT INTO regression_delivery_guards VALUES (?,?,?,?,?)', (owner, 'disabled', '', None, ''))
client = httpx.Client(
    base_url=cfg['base_url'], cookies={'kchat_session': token}, headers=headers, trust_env=False, timeout=600
)


def turn(sid, name, prompt, files=()):
    started = time.monotonic()
    events = []
    complete = None
    print(name, 'started', flush=True)
    with client.stream(
        'POST', '/api/sessions/' + sid + '/chat', json={'text': prompt, 'files': list(files)}
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith('data:'):
                continue
            item = json.loads(line[5:])
            events.append(item)
            if item.get('type') == 'error':
                raise RuntimeError(str(item))
            if item.get('type') == 'complete':
                complete = item
    assert complete and complete['stats']['reply_language'] == 'français', (name, complete)
    assert language.detect(complete['text']) in (None, 'français')
    folder = ROOT / 'live' / name
    folder.mkdir(parents=True, exist_ok=True)
    for file in complete.get('files', []):
        content = client.get('/api/files/' + file['id'])
        content.raise_for_status()
        (folder / Path(file['name']).name).write_bytes(content.content)
    with app.db() as db:
        native = db.execute('SELECT native FROM sessions WHERE id=?', (sid,)).fetchone()[0]
    with sqlite3.connect(cfg['profile'] / 'state.db') as db:
        db.row_factory = sqlite3.Row
        trace = [dict(row) for row in db.execute('SELECT * FROM messages WHERE session_id=? ORDER BY id', (native,))]
    atomic(folder / 'trace.json', trace)
    atomic(folder / 'events.json', events)
    record = {'case': name, 'seconds': round(time.monotonic() - started, 2), 'complete': complete, 'native': native}
    result['cases'].append(record)
    atomic(ROOT / 'live-results.json', result)
    return folder, complete


try:
    caps = client.get('/api/capabilities')
    caps.raise_for_status()
    craft = {s['name'] for s in caps.json()['skills'] if s['source'] == 'craft'}
    assert len(craft) == 17, craft
    result['craft_guides'] = sorted(craft)
    response = client.post('/api/sessions')
    response.raise_for_status()
    sid = response.json()['id']
    sessions.append(sid)
    folder, complete = turn(
        sid,
        'grid',
        'Avec GridCraft, crée un fichier Excel en français : colonnes Étape et Documents, lignes Création=12, Retouche=7, Export=19. Ajoute une ligne Total avec une vraie formule de somme. Vérifie que le total calculé vaut 38, puis joins le XLSX ici. Pas de PDF, pas de recherche web et aucun envoi externe.',
    )
    xlsx = list(folder.glob('*.xlsx'))
    assert len(xlsx) == 1, complete
    values = openpyxl.load_workbook(xlsx[0], data_only=True)
    assert any(c.value == 38 for sheet in values for row in sheet for c in row), 'Cached total missing'
    formulas = openpyxl.load_workbook(xlsx[0])
    assert any(
        isinstance(c.value, str) and c.value.upper().startswith('=SUM(')
        for sheet in formulas
        for row in sheet
        for c in row
    ), 'Real SUM formula missing'
    trace = (folder / 'trace.json').read_text()
    assert 'gridcraft' in trace and ('craft_call_tool' in trace or '/opt/craft/run_plan.py' in trace), (
        'No actual Craft execution'
    )
    response = client.post(
        '/api/files?name=validation-source.pdf',
        content=(ROOT / 'verified-fixtures/pdfcraft/validation.pdf').read_bytes(),
        headers={'Content-Type': 'application/pdf'},
    )
    response.raise_for_status()
    fid = response.json()['id']
    folder, complete = turn(
        sid,
        'pdf',
        'Avec PdfCraft, remets cette page PDF à l’endroit : la page jointe est tournée de 90 degrés. Fais une rotation de moins 90 degrés sur la première page, préserve intégralement le texte, puis joins le PDF corrigé ici. Aucun envoi externe.',
        [fid],
    )
    pdfs = list(folder.glob('*.pdf'))
    assert len(pdfs) == 1, complete
    with pymupdf.open(pdfs[0]) as pdf:
        assert len(pdf) == 1 and pdf[0].rotation == 0 and '12 7 19' in pdf[0].get_text()
    trace = (folder / 'trace.json').read_text()
    assert 'pdfcraft' in trace and ('craft_call_tool' in trace or '/opt/craft/run_plan.py' in trace), (
        'No actual PdfCraft execution'
    )
    with app.db() as db:
        assert db.execute('SELECT count(*) FROM account_deliveries WHERE owner=?', (owner,)).fetchone()[0] == 0
    result.update(status='PASS', xlsx_sum=38, xlsx_formula_verified=True, pdf_rotation=0, external_deliveries=0)
except BaseException as error:
    result.update(status='FAIL', error=str(error)[:1500])
    raise
finally:
    for sid in sessions:
        client.post('/api/sessions/' + sid + '/stop')
    bridge = (cfg['data'] / 'admin-bridge.key').read_text().strip()
    for attempt in range(40):
        response = httpx.post(
            cfg['base_url'] + '/internal/kchat-admin/accounts/' + owner + '/delete',
            headers={**headers, 'X-KChat-Admin-Key': bridge},
            json={'email': email},
            timeout=150,
            trust_env=False,
        )
        if response.status_code == 200:
            break
        if response.status_code != 409:
            response.raise_for_status()
        time.sleep(0.5)
    response.raise_for_status()
    with app.db() as db:
        db.execute('DELETE FROM regression_delivery_guards WHERE owner=?', (owner,))
    result['cleanup_complete'] = True
    atomic(ROOT / 'live-results.json', result)
    (ROOT / 'qa-account.json').unlink()
    client.close()
    print(result['status'], [(r['case'], r['seconds']) for r in result['cases']], flush=True)
