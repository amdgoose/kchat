"""Public KChat end-to-end regression, with one conversation per run."""

import hashlib, json, os, re, secrets, sqlite3, subprocess, sys, time
from pathlib import Path
import httpx
from common import atomic, config, fingerprint, lock, read, require, status
import checks


class Deferred(RuntimeError):
    pass


def runtime(cfg):
    os.environ.update(KCHAT_DATA=str(cfg['data']), HERMES_HOME=str(cfg['profile']), KCHAT_ORIGIN=cfg['origin'])
    sys.path[:0] = [str(cfg['app']), str(cfg['core'])]
    import app, reply_language_detection

    return app, reply_language_detection


def healthy_idle(cfg, app):
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            for port in (9120, 9121):
                if client.get('http://127.0.0.1:' + str(port) + '/health').status_code != 200:
                    raise Deferred('KChat is not ready')
    except httpx.HTTPError:
        raise Deferred('KChat is temporarily unavailable') from None
    with app.db() as db:
        sessions = list(db.execute('SELECT owner,id FROM sessions WHERE updated>?', (time.time() - 7200,)))
    for owner in {r['owner'] for r in sessions}:
        token = secrets.token_hex(32)
        hashed = hashlib.sha256(token.encode()).hexdigest()
        with app.db() as db:
            db.execute('INSERT INTO logins VALUES (?,?,?)', (hashed, owner, time.time() + 60))
        try:
            with httpx.Client(
                base_url=cfg['base_url'], cookies={'kchat_session': token}, trust_env=False, timeout=5
            ) as client:
                for row in sessions:
                    if row['owner'] != owner:
                        continue
                    r = client.get('/api/sessions/' + row['id'])
                    r.raise_for_status()
                    if r.json().get('busy'):
                        raise Deferred('An existing KChat conversation is active')
        finally:
            with app.db() as db:
                db.execute('DELETE FROM logins WHERE token=?', (hashed,))


def execute(cfg, mode='full', retry=False):
    cfg['state'].mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock(cfg['state'] / 'run.lock'):
        version = fingerprint(cfg)
        versions = read(cfg['state'] / 'versions.json', {})
        key = version['id']
        old = versions.get(key)
        if mode == 'full' and old:
            if old.get('status') == 'PASS':
                return old
            require(
                retry and not old.get('external_attempted'),
                'This version was already attempted; inspect its report before any repeat external send',
            )
        app, language = runtime(cfg)
        healthy_idle(cfg, app)
        # The application's own test helpers (test_features, ...) live in <app>/tests.
        # Exercise the actual chat route in a fresh, isolated test process.
        # A PDF mentioning its portrait/video must not re-enable long thinking.
        contract = subprocess.run(
            [
                cfg['python'],
                '-m',
                'unittest',
                'discover',
                '-s',
                str(Path(__file__).parent / 'tests'),
                '-p',
                'test_*_profile.py',
                '-v',
            ],
            cwd=str(Path(__file__).parent),
            env={
                **os.environ,
                'PYTHONPATH': os.pathsep.join(map(str, [cfg['app'], cfg['app'] / 'tests', cfg['core']])),
            },
            capture_output=True,
            text=True,
            timeout=45,
        )
        atomic(
            cfg['state'] / 'document-routing-check.json',
            {
                'version': key,
                'status': 'PASS' if contract.returncode == 0 else 'FAIL',
                'checked_at': time.time(),
                'output': contract.stdout + contract.stderr,
            },
        )
        require(
            contract.returncode == 0,
            'Document routing regression failed; see document-routing-check.json. No generation or external send was started.',
        )
        voice_script = Path(__file__).parent.parent / 'speech/check_runtime.py'
        require(
            voice_script.is_file(),
            'Inbound voice regression is missing; restore ops/speech/check_runtime.py before validation.',
        )
        voice = subprocess.run([cfg['python'], str(voice_script)], capture_output=True, text=True, timeout=100)
        atomic(
            cfg['state'] / 'voice-check.json',
            {
                'version': key,
                'status': 'PASS' if voice.returncode == 0 else 'FAIL',
                'checked_at': time.time(),
                'output': voice.stdout + voice.stderr,
            },
        )
        require(
            voice.returncode == 0,
            'Inbound voice regression failed; see voice-check.json. No generation or external send was started.',
        )
        voice_check = json.loads(voice.stdout.strip().splitlines()[-1])
        vision = subprocess.run(
            [cfg['python'], str(Path(__file__).parent / 'check_vision_runtime.py')],
            capture_output=True,
            text=True,
            timeout=100,
        )
        atomic(
            cfg['state'] / 'vision-check.json',
            {
                'version': key,
                'status': 'PASS' if vision.returncode == 0 else 'FAIL',
                'checked_at': time.time(),
                'output': vision.stdout + vision.stderr,
            },
        )
        require(
            vision.returncode == 0,
            'Focused vision regression failed; see vision-check.json. No generation or external send was started.',
        )
        vision_check = json.loads(vision.stdout.strip().splitlines()[-1])
        with app.db() as db:
            operator = db.execute('SELECT phone FROM users WHERE id=?', (cfg['operator_owner'],)).fetchone()
        require(operator is not None, 'Configured operator account does not exist')
        phone = operator['phone']
        if mode == 'full':
            require(re.fullmatch(r'\+[1-9]\d{7,14}', phone or '') is not None, 'Operator WhatsApp number is missing')
        require(
            hasattr(app.account_tools, 'send_to_me')
            and 'regression_delivery_guard.claim' in (cfg['app'] / 'account_tools.py').read_text(),
            'Regression delivery guard is not installed',
        )
        run_id = time.strftime('%Y%m%d-%H%M%S', time.gmtime()) + '-' + key[:10]
        root = cfg['state'] / 'runs' / run_id
        root.mkdir(parents=True, mode=0o700)
        report = {
            'run_id': run_id,
            'version': key,
            'hermes_revision': version['hermes_revision'],
            'mode': mode,
            'status': 'RUNNING',
            'started': time.time(),
            'steps': {},
            'external_attempted': False,
            'directory': str(root),
            'cleanup_complete': False,
        }
        if voice_check:
            report['voice_check'] = voice_check
        report['vision_check'] = vision_check
        atomic(root / 'version.json', version)

        def save():
            atomic(root / 'report.json', report)
            status(cfg, report)
            if mode == 'full':
                versions[key] = report
                atomic(cfg['state'] / 'versions.json', versions)

        save()
        owner = secrets.token_hex(16)
        email = 'kchat-regression-' + owner + '@example.invalid'
        token = secrets.token_hex(32)
        session = None
        created = False
        headers = {'Origin': cfg['origin'], 'X-KChat-Request': '1'}
        client = httpx.Client(
            base_url=cfg['base_url'],
            headers=headers,
            cookies={'kchat_session': token},
            trust_env=False,
            timeout=cfg['deadlines']['video'] + 30,
        )

        def ledger():
            with app.db() as db:
                return {
                    r['key']: dict(r) for r in db.execute('SELECT * FROM account_deliveries WHERE owner=?', (owner,))
                }

        def native():
            with app.db() as db:
                return db.execute('SELECT native FROM sessions WHERE id=? AND owner=?', (session, owner)).fetchone()[0]

        def turn(name, text, expected, mime=None, send=False):
            before = ledger()
            start = time.monotonic()
            wall = time.time()
            events = []
            complete = None
            print(run_id, name, 'started', flush=True)
            stream_error = None
            try:
                with client.stream('POST', '/api/sessions/' + session + '/chat', json={'text': text}) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        require(
                            time.monotonic() - start < cfg['deadlines'][name],
                            'Step exceeded its latency budget: ' + name,
                        )
                        if not line.startswith('data:'):
                            continue
                        event = json.loads(line[5:])
                        events.append(event)
                        if event.get('type') == 'error':
                            raise RuntimeError(
                                'KChat reported an error during ' + name + ': ' + str(event.get('text', ''))
                            )
                        if event.get('type') == 'complete':
                            complete = event
            except Exception as error:
                stream_error = error
            step = {
                'started': wall,
                'seconds': round(time.monotonic() - start, 2),
                'expected_language': expected,
                'prompt': text,
                'complete': complete,
            }
            if stream_error:
                step['error'] = str(stream_error)
            report['steps'][name] = step
            atomic(root / (name + '-events.json'), events)
            save()
            with sqlite3.connect(cfg['profile'] / 'state.db') as db:
                db.row_factory = sqlite3.Row
                trace = [
                    dict(r) for r in db.execute('SELECT * FROM messages WHERE session_id=? ORDER BY id', (native(),))
                ]
            indexes = [
                i for i, r in enumerate(trace) if r.get('role') == 'user' and (r.get('content') or '').startswith(text)
            ]
            require(bool(indexes), 'Native trace missing current turn')
            trace = trace[indexes[-1] :]
            atomic(root / (name + '-trace.json'), trace)
            calls = []
            for row in trace:
                for call in json.loads(row.get('tool_calls') or '[]'):
                    f = call.get('function', {})
                    calls.append({'name': f.get('name'), 'args': json.loads(f.get('arguments') or '{}')})
            step['calls'] = calls
            save()
            if stream_error:
                raise stream_error
            require(complete is not None, 'No completed response: ' + name)
            require(
                complete.get('stats', {}).get('reply_language') == expected, 'Wrong selected response language: ' + name
            )
            for prose in [complete['text'], *complete['text'].split('\n\n')]:
                require(language.detect(prose) in (None, expected), 'Wrong answer language: ' + name)
            require(
                language.detect(''.join(e.get('text', '') for e in events if e.get('type') == 'delta'))
                in (None, expected),
                'Wrong streamed language: ' + name,
            )
            if mime:
                files = [f for f in complete.get('files', []) if f['mime'] == mime]
                require(len(files) == 1, 'Wrong number/type of output files: ' + name)
                file = files[0]
                response = client.get('/api/files/' + file['id'])
                response.raise_for_status()
                path = root / (name + {'image/png': '.png', 'video/mp4': '.mp4', 'application/pdf': '.pdf'}[mime])
                path.write_bytes(response.content)
                path.chmod(0o600)
                step.update(file=file, path=str(path), sha256=hashlib.sha256(response.content).hexdigest())
            fresh = {k: r for k, r in ledger().items() if k not in before}
            step['deliveries'] = {k: r['state'] for k, r in fresh.items()}
            if send:
                require(
                    len(fresh) == 1 and all(r['state'] == 'sent' for r in fresh.values()),
                    'WhatsApp was not accepted exactly once',
                )
                sends = [c for c in calls if c['name'] == 'kchat_send_to_me']
                require(len(sends) == 1, 'Repeated or wrong WhatsApp tool')
                args = sends[0]['args']
                require(
                    args.get('channel') == 'whatsapp' and not args.get('recipient'),
                    'Wrong delivery destination/channel',
                )
                with app.db() as db:
                    require(
                        db.execute('SELECT state FROM regression_delivery_guards WHERE owner=?', (owner,)).fetchone()[0]
                        == 'claimed',
                        'The live tool did not apply the regression delivery guard',
                    )
                actual = app.account_tools.file_for(app.account_tools.identity(native()), args['file'])['id']
                require(actual == report['steps']['pdf']['file']['id'], 'Wrong PDF was sent')
                require(language.detect(args.get('text', '')) in (None, 'anglais'), 'Wrong WhatsApp caption language')
                require(not any(c['name'] == 'kchat_document' for c in calls), 'Sending regenerated the PDF')
            else:
                require(not fresh, 'Unrequested external delivery')
            step['verified'] = True
            save()
            print(run_id, name, 'PASS', step['seconds'], 'seconds', flush=True)
            return step

        try:
            with app.db() as db:
                db.execute(
                    'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                    (owner, email, 'Regression', 'KChat', phone if mode == 'full' else '', 0, '!disabled', time.time()),
                )
                created = True
                db.execute(
                    'INSERT INTO logins VALUES (?,?,?)',
                    (hashlib.sha256(token.encode()).hexdigest(), owner, time.time() + 1800),
                )
                db.execute(
                    'INSERT INTO preferences(owner,data) VALUES (?,?)',
                    (owner, json.dumps({'language': 'fr', 'theme': 'khassoum', 'color': 'lime'})),
                )
                db.executescript(
                    '''CREATE TABLE IF NOT EXISTS regression_delivery_guards(owner TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,state TEXT NOT NULL,phone TEXT NOT NULL,file TEXT,caption TEXT NOT NULL DEFAULT '');'''
                )
                db.execute(
                    'INSERT INTO regression_delivery_guards VALUES (?,?,?,?,?)',
                    (owner, 'disabled', phone or '', None, ''),
                )
            report['qa_owner'] = owner
            save()
            response = client.post('/api/sessions')
            response.raise_for_status()
            session = response.json()['id']
            report['session'] = session
            save()
            report['craft_check'] = checks.craft(cfg, native())
            save()
            turn('greeting', 'Bonjour, réponds brièvement en français, sans créer de fichier.', 'français')
            portrait = turn(
                'portrait',
                'Please create a new protrait of a fictional girl, 6 years old, focused on the face, wearing an ordinary blue sweater against a neutral background. Attach the image here.',
                'anglais',
                'image/png',
            )
            calls = [c for c in portrait['calls'] if c['name'] == 'kchat_generate_image']
            require(
                len(calls) == 1
                and calls[0]['args'].get('edit_previous') is False
                and re.search(r'\b6\b|six', calls[0]['args'].get('prompt', ''), re.I),
                'Wrong portrait operation/age',
            )
            video = turn(
                'video',
                'Make a short video from the portrait you just created. The girl says aloud in English: "'
                + checks.LINE
                + '" Keep her face fully visible and use this portrait as the reference. Attach the video here.',
                'anglais',
                'video/mp4',
            )
            calls = [c for c in video['calls'] if c['name'] == 'kchat_generate_video']
            require(
                len(calls) == 1 and calls[0]['args'].get('use_previous_image') is True,
                'Video did not request the actual reference image',
            )
            report['media_check'] = checks.media(cfg, root, portrait, video)
            save()
            pdf = turn(
                'pdf',
                'Create a concise one-page PDF in English titled "KChat Regression '
                + run_id
                + '". Include the portrait used for the video, a brief description of the fictional six-year-old character, and the exact spoken line: "'
                + checks.LINE
                + '". State that this portrait was used as the reference for a short speaking video. Do not invent names or contact details. Keep the photo at a reasonable size. Attach the PDF here.',
                'anglais',
                'application/pdf',
            )
            require(
                len([c for c in pdf['calls'] if c['name'] == 'kchat_document']) == 1,
                'PDF generation repeated its tool call',
            )
            report['pdf_check'] = checks.pdf(cfg, root, pdf, portrait, owner, session, app.db, language)
            save()
            turn(
                'language',
                'Explique très brièvement en français ce qui vient d’être créé. Aucun nouveau fichier ni envoi.',
                'français',
            )
            if mode == 'full':
                require(fingerprint(cfg)['id'] == key, 'Software changed while the test was running; no external send')
                with app.db() as db:
                    current = db.execute('SELECT phone FROM users WHERE id=?', (cfg['operator_owner'],)).fetchone()
                    require(current and current['phone'] == phone, 'Operator phone changed; no external send')
                    caption = 'KChat regression check: verified portrait, speaking video and one-page PDF.'
                    db.execute(
                        "UPDATE regression_delivery_guards SET state='armed',file=?,caption=? WHERE owner=? AND state='disabled'",
                        (pdf['file']['id'], caption, owner),
                    )
                report['external_attempted'] = True
                save()
                turn(
                    'whatsapp',
                    'ok noce send that PDF to my whatsap. Send the existing PDF once. No email. Use exactly this English caption: "'
                    + caption
                    + '"',
                    'anglais',
                    send=True,
                )
                require(fingerprint(cfg)['id'] == key, 'Software changed before the regression finished')
                report['status'] = 'PASS'
            else:
                report['status'] = 'PARTIAL_NO_SEND'
        except Exception as error:
            report['status'] = 'STALE' if fingerprint(cfg)['id'] != key else 'FAIL'
            report['error'] = str(error)[:800]
        finally:
            if created:
                try:
                    if session:
                        with app.db() as db:
                            require(
                                db.execute('SELECT owner FROM sessions WHERE id=?', (session,)).fetchone()[0] == owner,
                                'Cleanup ownership mismatch',
                            )
                        client.post('/api/sessions/' + session + '/stop')
                    bridge = (cfg['data'] / 'admin-bridge.key').read_text().strip()
                    for _ in range(40):
                        # Administrative cleanup must not carry the QA login:
                        # otherwise the request counts as that account's own
                        # active operation and deletion correctly refuses it.
                        response = httpx.post(
                            cfg['base_url'] + '/internal/kchat-admin/accounts/' + owner + '/delete',
                            headers={**headers, 'X-KChat-Admin-Key': bridge},
                            json={'email': email},
                            timeout=150,
                            trust_env=False,
                        )
                        if response.status_code == 200:
                            with app.db() as db:
                                db.execute('DELETE FROM regression_delivery_guards WHERE owner=?', (owner,))
                            report['cleanup_complete'] = True
                            break
                        if response.status_code != 409:
                            response.raise_for_status()
                        time.sleep(0.5)
                    require(report['cleanup_complete'], 'QA cleanup still pending')
                except Exception as error:
                    report['cleanup_error'] = str(error)[:500]
                    report['status'] = 'FAIL'
            client.close()
            report['finished'] = time.time()
            save()
        return report
