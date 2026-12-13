"""Recover only a private regression account left by an interrupted test."""

import hashlib, secrets, time
from common import atomic, read, require
import httpx


def cleanup(cfg, root):
    report = read(root / 'report.json')
    require(report is not None, 'Unknown run')
    owner = report.get('qa_owner')
    require(owner and owner != cfg['operator_owner'], 'Not an isolated regression account')
    from runner import runtime

    app, _ = runtime(cfg)
    with app.db() as db:
        user = db.execute('SELECT email FROM users WHERE id=?', (owner,)).fetchone()
    if user:
        email = 'kchat-regression-' + owner + '@example.invalid'
        require(user['email'] == email, 'Cleanup ownership mismatch')
        token = secrets.token_hex(32)
        hashed = hashlib.sha256(token.encode()).hexdigest()
        headers = {'Origin': cfg['origin'], 'X-KChat-Request': '1'}
        with app.db() as db:
            db.execute('INSERT INTO logins VALUES (?,?,?)', (hashed, owner, time.time() + 90))
        try:
            if report.get('session'):
                with app.db() as db:
                    require(
                        db.execute('SELECT owner FROM sessions WHERE id=?', (report['session'],)).fetchone()[0]
                        == owner,
                        'Wrong session owner',
                    )
                with httpx.Client(
                    base_url=cfg['base_url'],
                    headers=headers,
                    cookies={'kchat_session': token},
                    trust_env=False,
                    timeout=10,
                ) as client:
                    client.post('/api/sessions/' + report['session'] + '/stop').raise_for_status()
        finally:
            with app.db() as db:
                db.execute('DELETE FROM logins WHERE token=?', (hashed,))
        key = (cfg['data'] / 'admin-bridge.key').read_text().strip()
        for _ in range(40):
            response = httpx.post(
                cfg['base_url'] + '/internal/kchat-admin/accounts/' + owner + '/delete',
                headers={**headers, 'X-KChat-Admin-Key': key},
                json={'email': email},
                trust_env=False,
                timeout=150,
            )
            if response.status_code == 200:
                break
            if response.status_code != 409:
                response.raise_for_status()
            time.sleep(0.5)
        else:
            raise RuntimeError('Regression account is still busy')
    with app.db() as db:
        db.execute('DELETE FROM regression_delivery_guards WHERE owner=?', (owner,))
    report['cleanup_complete'] = True
    report['cleanup_resolved_at'] = time.time()
    atomic(root / 'report.json', report)
    versions = read(cfg['state'] / 'versions.json', {})
    if versions.get(report['version'], {}).get('run_id') == report['run_id']:
        versions[report['version']] = report
        atomic(cfg['state'] / 'versions.json', versions)
    return report
