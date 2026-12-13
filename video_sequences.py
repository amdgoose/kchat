"""Durable, owner-scoped long videos; no model-controlled host paths or sends."""

import asyncio, base64, contextlib, hashlib, json, os, re, secrets, shutil, signal, subprocess, sys, threading, time
from pathlib import Path
import account_tools as account
import personal_tools as personal
import video_requests
import video_audio
import video_dialogue

BASE = Path(__file__).resolve().parent
STUDIO = Path('/home/arnaud/Arnaud/AI/ltx25-studio')
ACTIVE = ('queued', 'generating', 'merging', 'validating', 'cancel_requested')
worker_lock = threading.Lock()


class WorkerStopped(Exception):
    pass


def cpu_stage(command, row, stop, stream, timeout, *, input_text=None, env=None):
    """Keep cancellation responsive during a long montage or speech check."""
    child = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=stream,
        stderr=stream,
        text=True,
        env=env,
        start_new_session=True,
    )
    try:
        if input_text is not None:
            child.stdin.write(input_text)
            child.stdin.close()
        deadline = time.monotonic() + timeout
        while child.poll() is None:
            if (folder(row['id']) / 'cancel').exists():
                raise InterruptedError('Cancelled')
            if stop.is_set():
                raise WorkerStopped()
            if time.monotonic() > deadline:
                raise TimeoutError('Video CPU stage exceeded its time budget')
            time.sleep(0.5)
        return child.returncode
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=5)
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


def root():
    return account.DATA / 'video-sequences'


def folder(jid):
    if not re.fullmatch(r'[a-f0-9]{32}', jid):
        raise ValueError('Vidéo introuvable.')
    return root() / jid


def atomic(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False))
    temp.chmod(0o600)
    temp.replace(path)


def init():
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with account.db() as db:
        db.executescript('''
      CREATE TABLE IF NOT EXISTS video_sequence_jobs(
        id TEXT PRIMARY KEY,owner TEXT NOT NULL,session TEXT NOT NULL,turn_id INTEGER NOT NULL,
        duration INTEGER NOT NULL,prompt TEXT NOT NULL,segment_prompts TEXT NOT NULL,seed INTEGER NOT NULL,
        reference_file TEXT,language TEXT NOT NULL,state TEXT NOT NULL,completed INTEGER NOT NULL DEFAULT 0,
        created REAL NOT NULL,updated REAL NOT NULL,error TEXT NOT NULL DEFAULT '',file_id TEXT,message_id INTEGER,
        report TEXT NOT NULL DEFAULT '{}',UNIQUE(owner,session,turn_id));
      CREATE INDEX IF NOT EXISTS video_sequences_queue ON video_sequence_jobs(state,created);
        ''')
        db.execute('BEGIN IMMEDIATE')
        if 'audio_required' not in {r[1] for r in db.execute('PRAGMA table_info(video_sequence_jobs)')}:
            db.execute('ALTER TABLE video_sequence_jobs ADD COLUMN audio_required INTEGER NOT NULL DEFAULT 1')
        columns = {r[1] for r in db.execute('PRAGMA table_info(video_sequence_jobs)')}
        if 'dialogue_text' not in columns:
            db.execute("ALTER TABLE video_sequence_jobs ADD COLUMN dialogue_text TEXT NOT NULL DEFAULT ''")
        if 'dialogue_language' not in columns:
            db.execute("ALTER TABLE video_sequence_jobs ADD COLUMN dialogue_language TEXT NOT NULL DEFAULT 'fr'")


def owned(db, owner, jid, sid=None):
    row = db.execute(
        'SELECT j.* FROM video_sequence_jobs j JOIN sessions s ON s.id=j.session AND s.owner=j.owner WHERE j.id=? AND j.owner=?',
        (jid, owner),
    ).fetchone()
    if not row or sid is not None and row['session'] != sid:
        raise ValueError('Vidéo introuvable dans cette conversation.')
    return dict(row)


def get(jid):
    with account.db() as db:
        row = db.execute('SELECT * FROM video_sequence_jobs WHERE id=?', (jid,)).fetchone()
    if not row:
        raise ValueError('Vidéo supprimée.')
    return dict(row)


def change(jid, **fields):
    if set(fields) - {'state', 'completed', 'error', 'report', 'language'}:
        raise ValueError('Invalid video state fields')
    with account.db() as db:
        db.execute(
            'UPDATE video_sequence_jobs SET ' + ','.join(k + '=?' for k in fields) + ',updated=? WHERE id=?',
            (*fields.values(), time.time(), jid),
        )


def public(row):
    result = {key: row[key] for key in ['id', 'duration', 'state', 'completed', 'created', 'updated']}
    result.update(
        segments=row['duration'] // 7,
        width=1280,
        height=768,
        fps=24,
        active=row['state'] in ACTIVE,
        resumable=row['state'] in ('failed', 'interrupted', 'cancelled'),
    )
    if row['state'] == 'completed':
        report = json.loads(row['report'])
        result['quality_warnings'] = report.get('quality_warnings', [])
        for key in ('width', 'height', 'fps'):
            if type(report.get(key)) is int and report[key] > 0:
                result[key] = report[key]
    result['phase'] = phase(row)
    if row['error']:
        result['error'] = (
            'L’ancien contrôle qualité a interrompu la génération. Utilise Reprendre pour terminer et afficher le résultat.'
            if row['error'].startswith(('AUDIO_SILENT:', 'DIALOGUE_MISMATCH:'))
            else 'La vidéo n’a pas été terminée. Les segments terminés sont conservés pour une reprise.'
        )
    if row['file_id']:
        with account.db() as db:
            f = db.execute(
                'SELECT id,name,mime,size FROM files WHERE id=? AND owner=?', (row['file_id'], row['owner'])
            ).fetchone()
        if f:
            result['file'] = dict(f)
    return result


def phase(row):
    state = row['state']
    n = row['duration'] // 7
    done = row['completed']
    if state == 'queued':
        return f'Vidéo {row["duration"]} s · en attente'
    if state == 'generating':
        return f'Vidéo {row["duration"]} s · génération du tronçon {min(done + 1, n)}/{n}'
    return {
        'merging': 'Raccords audio et assemblage vidéo…',
        'validating': 'Vérification de la vidéo…',
        'cancel_requested': 'Arrêt du tronçon en cours…',
        'completed': 'Vidéo prête',
        'failed': 'Vidéo interrompue · reprise possible',
        'interrupted': 'Vidéo interrompue · reprise possible',
        'cancelled': 'Vidéo arrêtée · reprise possible',
    }.get(state, state)


def message(row, kind):
    n = row['duration']
    fr = row['language'] == 'français'
    texts = {
        'queued': (
            f'La vidéo de {n} secondes est lancée. Son avancement apparaît dans cette conversation ; le fichier y sera joint dès le montage terminé.',
            f'Your {n}-second video is generating. Progress appears in this chat; the finished video will be attached here for your review.',
        ),
        'completed': (
            f'La vidéo de {n} secondes est prête et jointe à cette conversation.',
            f'Your {n}-second video is ready and attached to this conversation.',
        ),
        'failed': (
            'La vidéo n’a pas pu être terminée. Les tronçons déjà terminés sont conservés ; tu peux utiliser Reprendre.',
            'The video could not be completed. Finished segments were saved; use Resume to try again.',
        ),
        'cancelled': (
            'La vidéo a été arrêtée. Les tronçons terminés sont conservés pour une reprise.',
            'The video was stopped. Finished segments were saved for resuming.',
        ),
    }
    text = texts[kind][0 if fr else 1]
    if kind == 'failed' and row['error'].startswith('AUDIO_SILENT:'):
        text = (
            'L’ancien contrôle du son a interrompu cette vidéo. Utilise Reprendre pour terminer et afficher le résultat.'
            if fr
            else 'The old audio check interrupted this video. Use Resume to finish it and view the result.'
        )
    if kind == 'completed':
        warnings = json.loads(row.get('report') or '{}').get('quality_warnings', [])
        if warnings:
            text += ' À toi de juger le résultat.' if fr else ' Please review the result yourself.'
        if 'audio_inaudible' in warnings:
            text += (
                ' La piste sonore paraît muette ou très faible sur au moins un passage.'
                if fr
                else ' The soundtrack appears silent or very quiet in at least one section.'
            )
    if kind == 'failed' and row['error'].startswith('DIALOGUE_MISMATCH:'):
        text = (
            'L’ancien contrôle des paroles a interrompu cette vidéo. Utilise Reprendre pour terminer et afficher le résultat.'
            if fr
            else 'The old speech check interrupted this video. Use Resume to finish it and view the result.'
        )
    if row['language'] not in ('français', 'anglais'):
        import reply_language_guard

        text = asyncio.run(reply_language_guard.enforce(text, row['language']))
    return text


def latest(owner, sid):
    with account.db() as db:
        row = db.execute(
            'SELECT * FROM video_sequence_jobs WHERE owner=? AND session=? ORDER BY created DESC LIMIT 1', (owner, sid)
        ).fetchone()
    return dict(row) if row else None


def foreground_artifacts(owner, sid, files):
    # Background delivery owns its own message, even if another reply is running.
    with account.db() as db:
        attached = {
            r[0]
            for r in db.execute(
                'SELECT file_id FROM video_sequence_jobs WHERE owner=? AND session=? AND file_id IS NOT NULL',
                (owner, sid),
            )
        }
    return [f for f in files if f['id'] not in attached]


def busy(sid):
    with account.db() as db:
        return bool(
            db.execute(
                "SELECT 1 FROM video_sequence_jobs WHERE session=? AND state IN ('queued','generating','merging','validating','cancel_requested')",
                (sid,),
            ).fetchone()
        )


def context(owner, sid, text):
    row = latest(owner, sid)
    try:
        duration = video_requests.duration(text)
    except ValueError as error:
        return '\n[VIDÉO LTX]\n' + str(error) + ' Demande la durée avant de générer.\n'
    if not row and duration not in video_requests.LONG_DURATIONS:
        return ''
    info = {
        'available_durations': list(video_requests.LONG_DURATIONS),
        'format': 'Same KChat LTX HD 1280x768, 24 fps; preserve reference-image crop',
        'latest_job': public(row) if row else None,
        'verbatim_script_available': bool(video_dialogue.requested_script(text)),
    }
    return (
        '\n[VIDÉOS LONGUES LTX DANS KCHAT]\n'
        + json.dumps(info, ensure_ascii=False)
        + '\nPour demander un multiple de 7 secondes, de 14 à 140 secondes : appelle kchat_video_sequence action=start, duration_seconds=durée demandée, prompt détaillé en anglais, use_previous_image=true pour animer la photo de cette conversation, false pour un nouveau texte-vers-vidéo. Le serveur reprend les images, le mouvement ET le son du dernier tronçon, puis monte avec FilmCraft ; ne génère pas des clips indépendants et ne demande pas à l’utilisateur de les monter. '
        'Pour une vidéo parlante ou un texte à dire mot pour mot, fournis obligatoirement dialogue_text : le script COMPLET dans la langue demandée, accents conservés, sans le découper aux raccords. Si verbatim_script_available=true, le serveur a déjà extrait le texte humain et tu peux omettre dialogue_text sans le recopier ; indique sa langue dans dialogue_language. Fournis dialogue_language avec le code de la langue à prononcer, par exemple fr ou en ; respecte la langue demandée. Si le texte est fourni par l’utilisateur, recopie exactement ses mots ; sinon rédige un script concis : environ 17 à 19 mots par tranche de 7 secondes, débit posé de 150 à 170 mots/minute et petites pauses. Ne fais pas accélérer la fin pour caser trop de mots. LTX génère ensemble la voix et les mouvements ; le serveur distingue le contexte déjà prononcé des nouveaux mots à dire après ce contexte et vérifie les paroles après montage. N’utilise pas seulement des répliques dans segment_prompts pour une vidéo parlante. segment_prompts reste facultatif pour les actions visuelles. Décris les autres sons pour les scènes sans dialogue. La qualité est jugée par l’utilisateur : les paroles ne bloquent jamais la livraison. Ne promets pas une diction parfaite. Si seul kchat_generate_video est disponible, utilise-le avec la durée totale : il mène au même parcours LTX + FilmCraft. Les fichiers d’un ancien échec peuvent être récupérés ; ne prétends pas qu’ils ont été effacés. Le travail est en arrière-plan : termine avec le statut réel sans boucler sur status. Le fichier final lisible sera joint dans ce même chat, avec les éventuelles réserves de qualité. Pour une reprise demandée, utilise action=resume avec job ; conserve les tronçons terminés. action=status ou cancel existent aussi. Aucun envoi externe ajouté par ce mécanisme.\n'
    )


def start(args, native):
    init()
    u = account.identity(native)
    import agent_jobs

    agent_jobs.guard(u, 'kchat_video_sequence', args)
    with account.db() as db:
        personal.active(db, u['id'])
        turn = db.execute(
            "SELECT id,content FROM messages WHERE session=? AND role='user' ORDER BY id DESC LIMIT 1", (u['session'],)
        ).fetchone()
        if not turn:
            raise ValueError('Une demande humaine est requise.')
        old = db.execute(
            'SELECT * FROM video_sequence_jobs WHERE owner=? AND session=? AND turn_id=?',
            (u['id'], u['session'], turn['id']),
        ).fetchone()
        if old:
            return {'success': True, **public(dict(old))}
    duration = video_requests.resolve(turn['content'], args.get('duration_seconds'))
    if duration not in video_requests.LONG_DURATIONS:
        raise ValueError('Précise un multiple de 7 secondes, de 14 à 140 secondes, pour une vidéo longue.')
    prompt = str(args.get('prompt', '')).strip()
    parts = args.get('segment_prompts') or []
    dialogue = args.get('dialogue_text', '')
    dialogue_language = args.get('dialogue_language', 'fr')
    literal = video_dialogue.requested_script(turn['content'])
    if literal:
        dialogue = literal
    if dialogue:
        dialogue = video_dialogue.validate(dialogue, dialogue_language)
    elif not isinstance(dialogue, str):
        raise ValueError('dialogue_text doit être un texte.')
    if not dialogue and re.search(
        r'\b(?:parlante?|parle|talking|speaking|says|dialogue|prononce|r[ée]cite)\b',
        turn['content'] + ' ' + prompt,
        re.I,
    ):
        raise ValueError(
            'Pour cette vidéo parlante, fournis dialogue_text avec le script complet et dialogue_language avec sa langue. Ne découpe pas les paroles entre les tronçons.'
        )
    if dialogue and video_requests.wants_silence(turn['content']):
        raise ValueError('Une vidéo muette ne peut pas contenir un dialogue parlé.')
    if not 3 <= len(prompt) <= 8000:
        raise ValueError('Une description de scène est requise.')
    if parts and (
        not isinstance(parts, list)
        or len(parts) != duration // 7
        or any(not isinstance(p, str) or not 3 <= len(p) <= 8000 for p in parts)
    ):
        raise ValueError('segment_prompts doit fournir un texte par tranche de 7 secondes.')
    if type(args.get('use_previous_image')) is not bool:
        raise ValueError(
            'Indique use_previous_image=true pour animer la photo, false pour une nouvelle scène sans image.'
        )
    reference = account.file_for(u, 'latest_image') if args['use_previous_image'] else None
    if reference and not reference['mime'].startswith('image/'):
        raise ValueError('Une image de cette conversation est requise.')
    import features

    with account.db() as db:
        previous = [
            r[0]
            for r in db.execute(
                "SELECT content FROM messages WHERE session=? AND role='user' AND id<? ORDER BY id DESC LIMIT 8",
                (u['session'], turn['id']),
            )
        ]
    language = personal.resolve_reply_language(
        u['id'],
        features.LANGUAGES[features.prefs(u['id'])['language']],
        current_text=turn['content'],
        previous_texts=previous,
    )
    jid = secrets.token_hex(16)
    directory = folder(jid)
    directory.mkdir(mode=0o700)
    if reference:
        shutil.copyfile(reference['path'], directory / 'source.png')
    now = time.time()
    try:
        with account.db() as db:
            db.execute('BEGIN IMMEDIATE')
            personal.active(db, u['id'])
            if not db.execute('SELECT 1 FROM sessions WHERE id=? AND owner=?', (u['session'], u['id'])).fetchone():
                raise ValueError('Conversation supprimée.')
            old = db.execute(
                'SELECT * FROM video_sequence_jobs WHERE owner=? AND session=? AND turn_id=?',
                (u['id'], u['session'], turn['id']),
            ).fetchone()
            if old:
                shutil.rmtree(directory)
                return {'success': True, **public(dict(old))}
            if db.execute(
                "SELECT 1 FROM video_sequence_jobs WHERE owner=? AND state IN ('queued','generating','merging','validating','cancel_requested')",
                (u['id'],),
            ).fetchone():
                raise ValueError('Une vidéo longue est déjà en cours pour ton compte.')
            if (
                db.execute(
                    "SELECT count(*) FROM video_sequence_jobs WHERE state IN ('queued','generating','merging','validating')"
                ).fetchone()[0]
                >= 8
            ):
                raise ValueError('La file vidéo est pleine ; réessaie après une génération.')
            budget = video_requests.file_budget(duration)
            if account.occupied(db, u['id']) + budget > account.LIMIT:
                raise ValueError(f'Libère {budget // 1024 // 1024} Mo dans ton espace pour recevoir cette vidéo.')
            db.execute(
                'INSERT INTO video_sequence_jobs(id,owner,session,turn_id,duration,prompt,segment_prompts,seed,reference_file,language,state,created,updated,audio_required) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    jid,
                    u['id'],
                    u['session'],
                    turn['id'],
                    duration,
                    prompt,
                    json.dumps(parts),
                    secrets.randbelow(2**32),
                    reference['id'] if reference else None,
                    language,
                    'queued',
                    now,
                    now,
                    int(not video_requests.wants_silence(turn['content'])),
                ),
            )
            if dialogue:
                db.execute(
                    'UPDATE video_sequence_jobs SET dialogue_text=?,dialogue_language=? WHERE id=?',
                    (dialogue, dialogue_language, jid),
                )
        return {
            'success': True,
            **public(get(jid)),
            'instruction': 'Génération en arrière-plan. Termine le tour sans attendre ni rappeler l’outil ; le fichier final sera joint ici automatiquement.',
        }
    except BaseException:
        shutil.rmtree(directory)
        raise


def tool(args, native):
    init()
    u = account.identity(native)
    action = args.get('action', 'start')
    if action == 'start':
        return start(args, native)
    with account.db() as db:
        personal.active(db, u['id'])
        row = owned(db, u['id'], args.get('job', ''), u['session'])
    if (
        action in ('status', 'resume')
        and row['state'] == 'failed'
        and row['error'].startswith(('AUDIO_SILENT:', 'DIALOGUE_MISMATCH:'))
        and (folder(row['id']) / 'final.mp4').is_file()
    ):
        row = recover_preview(row)
    if action == 'status':
        return {'success': True, **public(row)}
    if action == 'cancel':
        cancel(row['id'])
        return {'success': True, **public(get(row['id']))}
    if action != 'resume':
        raise ValueError('Action vidéo inconnue.')
    if row['state'] == 'completed' or row['state'] in ACTIVE:
        return {'success': True, **public(row)}
    with account.db() as db:
        db.execute('BEGIN IMMEDIATE')
        personal.active(db, u['id'])
        if db.execute(
            "SELECT 1 FROM video_sequence_jobs WHERE owner=? AND id!=? AND state IN ('queued','generating','merging','validating','cancel_requested')",
            (u['id'], row['id']),
        ).fetchone():
            raise ValueError('Une autre vidéo est en cours.')
        (folder(row['id']) / 'cancel').unlink(missing_ok=True)
        db.execute(
            "UPDATE video_sequence_jobs SET state='queued',error='',message_id=NULL,updated=? WHERE id=?",
            (time.time(), row['id']),
        )
    return {'success': True, **public(get(row['id']))}


def cancel(jid):
    with account.db() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT state FROM video_sequence_jobs WHERE id=?', (jid,)).fetchone()
        if not row or row['state'] not in ACTIVE:
            return
        (folder(jid) / 'cancel').touch(mode=0o600)
        state = 'cancelled' if row['state'] == 'queued' else 'cancel_requested'
        db.execute('UPDATE video_sequence_jobs SET state=?,updated=? WHERE id=?', (state, time.time(), jid))


def cancel_session(sid):
    with account.db() as db:
        ids = [
            r[0]
            for r in db.execute(
                "SELECT id FROM video_sequence_jobs WHERE session=? AND state IN ('queued','generating','merging','validating','cancel_requested')",
                (sid,),
            )
        ]
    for jid in ids:
        cancel(jid)


def handoff(owner, sid, turn_id):
    with account.db() as db:
        row = db.execute(
            'SELECT * FROM video_sequence_jobs WHERE owner=? AND session=? AND turn_id=?', (owner, sid, turn_id)
        ).fetchone()
    if not row:
        return None
    row = dict(row)
    return message(
        row, 'completed' if row['state'] == 'completed' else 'queued' if row['state'] in ACTIVE else 'failed'
    )


def probe(path):
    return json.loads(
        subprocess.check_output(
            ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], text=True, timeout=30
        )
    )


def validate(path, duration, dimensions, audio_required=True):
    value = probe(path)
    v = next(s for s in value['streams'] if s['codec_type'] == 'video')
    a = next((s for s in value['streams'] if s['codec_type'] == 'audio'), None)
    if (
        int(v['nb_frames']) != duration * 24
        or v['avg_frame_rate'] != '24/1'
        or (int(v['width']), int(v['height'])) != tuple(dimensions)
    ):
        raise ValueError('Format ou durée de la vidéo finale incorrects.')
    if a is not None and (
        abs(float(v.get('start_time', 0)) - float(a.get('start_time', 0))) > 1 / 24
        or abs(float(a['duration']) - duration) > 1 / 24
    ):
        raise ValueError('Durée ou synchronisation audio incorrecte.')
    if path.stat().st_size > video_requests.file_budget(duration):
        raise ValueError('Vidéo finale trop volumineuse.')
    sound = (
        video_audio.validate(path, duration, False)
        if a is not None
        else {'audio_levels': None, 'segment_audio_levels': []}
    )
    warnings = []
    if audio_required and (
        a is None or any(x['max_volume'] < -60 or x['mean_volume'] < -75 for x in sound['segment_audio_levels'])
    ):
        warnings.append('audio_inaudible')
    sound['quality_warnings'] = warnings
    return {
        'ok': True,
        'duration': duration,
        'frames': duration * 24,
        'width': int(v['width']),
        'height': int(v['height']),
        'fps': 24,
        'audio_duration': float(a['duration']) if a else None,
        'audio_rate': int(a['sample_rate']) if a else None,
        **sound,
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def publish(row, path, report):
    row = {**row, 'report': json.dumps(report)}
    text = message(row, 'completed')
    fid = secrets.token_hex(24)
    target = account.DATA / 'files' / fid
    shutil.copyfile(path, target)
    target.chmod(0o600)
    try:
        with account.db() as db:
            db.execute('BEGIN IMMEDIATE')
            personal.active(db, row['owner'])
            current = owned(db, row['owner'], row['id'])
            if current['file_id']:
                target.unlink()
                return
            if current['state'] == 'cancel_requested' or (folder(row['id']) / 'cancel').exists():
                raise InterruptedError('Cancelled')
            if account.occupied(db, row['owner']) + target.stat().st_size > account.LIMIT:
                raise ValueError('Espace de stockage insuffisant.')
            file = {
                'id': fid,
                'name': f'video-{row["duration"]}s.mp4',
                'mime': 'video/mp4',
                'size': target.stat().st_size,
            }
            now = time.time()
            db.execute(
                'INSERT INTO files VALUES (?,?,?,?,?,?)',
                (fid, row['owner'], file['name'], file['mime'], file['size'], now),
            )
            db.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)', (fid, row['owner'], row['session'], now))
            mid = db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (row['session'], 'assistant', text, json.dumps([file]), now),
            ).lastrowid
            db.execute('UPDATE sessions SET updated=? WHERE id=?', (now, row['session']))
            db.execute(
                "UPDATE video_sequence_jobs SET state='completed',error='',completed=duration/7,file_id=?,message_id=?,report=?,updated=? WHERE id=?",
                (fid, mid, json.dumps(report), now, row['id']),
            )
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def recover_preview(row):
    """Recover a playable old quality rejection on the owner's status/resume request."""
    if row['state'] != 'failed' or not row['error'].startswith(('AUDIO_SILENT:', 'DIALOGUE_MISMATCH:')):
        return row
    directory = folder(row['id'])
    path = directory / 'final.mp4'
    if not path.is_file():
        return row
    manifest = json.loads((directory / 'manifest.json').read_text()) if (directory / 'manifest.json').exists() else {}
    crop = manifest.get('crop')
    dimensions = tuple(crop[2:]) if crop else (1280, 768)
    report = validate(path, row['duration'], dimensions, bool(row['audio_required']))
    report.update(recovered=True, dialogue_verified=False, dialogue_check_status='legacy_warning')
    if row.get('dialogue_text'):
        report['quality_warnings'].append('speech_unverified')
    publish(row, path, report)
    return get(row['id'])


def finish_error(jid, state, error=''):
    row = get(jid)
    row['error'] = error
    text = message(row, 'cancelled' if state == 'cancelled' else 'failed')
    with account.db() as db:
        db.execute('BEGIN IMMEDIATE')
        row = owned(db, row['owner'], jid)
        if row['state'] == 'completed':
            return
        mid = row['message_id']
        if not mid:
            mid = db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (row['session'], 'assistant', text, '[]', time.time()),
            ).lastrowid
            db.execute('UPDATE sessions SET updated=? WHERE id=?', (time.time(), row['session']))
        db.execute(
            'UPDATE video_sequence_jobs SET state=?,error=?,message_id=?,updated=? WHERE id=?',
            (state, error[:1000], mid, time.time(), jid),
        )


def run(row, stop):
    jid = row['id']
    directory = folder(jid)
    log = directory / 'worker.log'
    child = None
    box = 'kchat-video-' + jid
    try:
        with account.db() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT state FROM video_sequence_jobs WHERE id=?', (jid,)).fetchone()
            if not current or current['state'] not in ('queued', 'cancel_requested'):
                return
            db.execute("UPDATE video_sequence_jobs SET state='generating',updated=? WHERE id=?", (time.time(), jid))
        args = {
            'directory': str(directory),
            'job': jid,
            'duration': row['duration'],
            'prompt': row['prompt'],
            'segment_prompts': json.loads(row['segment_prompts']),
            'seed': row['seed'],
            'audio_required': bool(row['audio_required']),
        }
        if row.get('dialogue_text'):
            args.update(dialogue_text=row['dialogue_text'], dialogue_language=row['dialogue_language'])
        if row['reference_file']:
            args['image'] = str(directory / 'source.png')
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT')
        }
        with log.open('a') as stream:
            child = subprocess.Popen(
                [str(STUDIO / '.venv/bin/python'), str(BASE / 'sequence_client.py')],
                stdin=subprocess.PIPE,
                stdout=stream,
                stderr=stream,
                text=True,
                env=env,
                start_new_session=True,
            )
            child.stdin.write(json.dumps(args))
            child.stdin.close()
            deadline = time.monotonic() + video_requests.generation_timeout(row['duration'])
            while child.poll() is None:
                if stop.is_set():
                    child.terminate()
                    child.wait(timeout=15)
                    change(jid, state='queued')
                    return
                if time.monotonic() > deadline:
                    (directory / 'cancel').touch()
                with account.db() as db:
                    try:
                        personal.active(db, row['owner'])
                    except ValueError:
                        (directory / 'cancel').touch()
                with contextlib.suppress(OSError, ValueError):
                    p = json.loads((directory / 'progress.json').read_text())
                    change(jid, completed=int(p['completed']))
                time.sleep(1)
            if child.returncode == 3 or (directory / 'cancel').exists():
                raise InterruptedError('Cancelled')
            if child.returncode:
                progress = (
                    json.loads((directory / 'progress.json').read_text())
                    if (directory / 'progress.json').exists()
                    else {}
                )
                if progress.get('error_code') == 'AUDIO_SILENT':
                    raise ValueError('AUDIO_SILENT: generated audio is inaudible in a segment')
                if progress.get('error_code') == 'DIALOGUE_MISMATCH':
                    raise ValueError('DIALOGUE_MISMATCH: speech verification failed')
                raise RuntimeError('LTX segment generation failed; see private worker log')
        manifest = json.loads((directory / 'manifest.json').read_text())
        change(jid, state='merging', completed=row['duration'] // 7)
        shutil.copy2(BASE / 'sequence_merge.py', directory / 'sequence_merge.py')
        setup = "from pathlib import Path;import runpy;h=Path('/tmp/home/.hermes');h.mkdir(parents=True,exist_ok=True);(h/'config.yaml').write_text('{}');runpy.run_path('/opt/craft/bootstrap.py')['provision'](h);runpy.run_path('/workspace/sequence_merge.py',run_name='__main__')"
        command = [
            'docker',
            'run',
            '--rm',
            '--name',
            box,
            '--label',
            'kchat.video-sequence=' + jid,
            '--network',
            'none',
            '--read-only',
            '--user',
            str(os.getuid()) + ':' + str(os.getgid()),
            '--cap-drop=ALL',
            '--security-opt=no-new-privileges',
            '--pids-limit',
            '256',
            '--memory',
            '6g',
            '--cpus',
            '2',
            '--tmpfs',
            '/tmp:rw,nosuid,nodev,size=512m,mode=1777',
            '--mount',
            'type=bind,source=/home/arnaud/HERMES/tools/craft-pilot,target=/opt/craft,readonly',
            '--mount',
            'type=bind,source=' + str(directory) + ',target=/workspace',
            '--entrypoint',
            'python',
            'kchat-private-tools:rea-v2',
            '-c',
            setup,
        ]
        with log.open('a') as stream:
            code = cpu_stage(command, row, stop, stream, video_requests.merge_timeout(row['duration']))
        if code:
            raise RuntimeError('FilmCraft montage failed')
        if (directory / 'cancel').exists():
            raise InterruptedError('Cancelled')
        change(jid, state='validating')
        assembled = directory / 'assembled.mp4'
        output = directory / 'final.mp4'
        crop = manifest.get('crop')
        if crop:
            x, y, width, height = crop
            subprocess.run(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-nostdin',
                    '-y',
                    '-i',
                    str(assembled),
                    '-vf',
                    f'crop={width}:{height}:{x}:{y}',
                    '-c:v',
                    'libx264',
                    '-preset',
                    'fast',
                    '-crf',
                    '18',
                    '-threads',
                    '4',
                    '-c:a',
                    'copy',
                    '-movflags',
                    '+faststart',
                    str(output),
                ],
                check=True,
                capture_output=True,
                timeout=video_requests.merge_timeout(row['duration']),
            )
        else:
            shutil.copyfile(assembled, output)
            width, height = 1280, 768
        # Content quality is the user's decision. Blind ASR remains an offline
        # regression diagnostic; it must neither delay nor hide playable media.
        if not row['audio_required']:
            muted = directory / 'muted.mp4'
            subprocess.run(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-nostdin',
                    '-y',
                    '-i',
                    str(output),
                    '-map',
                    '0:v:0',
                    '-c:v',
                    'copy',
                    '-an',
                    '-movflags',
                    '+faststart',
                    str(muted),
                ],
                check=True,
                capture_output=True,
                timeout=45,
            )
            muted.replace(output)
        report = validate(output, row['duration'], (width, height), bool(row['audio_required']))
        report.update(
            segments=row['duration'] // 7,
            context_frames=25,
            audio_crossfade_frames=6,
            reference_file=row['reference_file'],
            filmcraft=json.loads((directory / 'filmcraft-report.json').read_text())['success'],
        )
        if row.get('dialogue_text'):
            report.update(dialogue_verified=False, dialogue_check_status='not_run')
            report['quality_warnings'].append('speech_unverified')
        if stop.is_set():
            change(jid, state='queued')
            return
        publish(get(jid), output, report)
    except WorkerStopped:
        change(jid, state='queued')
    except InterruptedError:
        finish_error(jid, 'cancelled')
    except Exception as error:
        with log.open('a') as stream:
            import traceback

            traceback.print_exc(file=stream)
        with contextlib.suppress(ValueError):
            finish_error(jid, 'failed', str(error))
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=10)
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            subprocess.run(['docker', 'rm', '-f', box], capture_output=True, timeout=20)


def recover():
    init()
    with account.db() as db:
        interrupted = [
            r[0]
            for r in db.execute(
                "SELECT id FROM video_sequence_jobs WHERE state IN ('generating','merging','validating','cancel_requested')"
            )
        ]
    for jid in interrupted:
        folder(jid)  # Validate the stored identifier before constructing a name.
        box = 'kchat-video-' + jid
        label = subprocess.run(
            ['docker', 'inspect', '--format', '{{index .Config.Labels "kchat.video-sequence"}}', box],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if label.returncode == 0 and label.stdout.strip() == jid:
            subprocess.run(['docker', 'rm', '-f', box], capture_output=True, check=True, timeout=20)
    with account.db() as db:
        db.execute(
            "UPDATE video_sequence_jobs SET state='queued',updated=? WHERE state IN ('generating','merging','validating','cancel_requested')",
            (time.time(),),
        )


def worker(stop):
    while not stop.wait(1):
        with account.db() as db:
            row = db.execute(
                "SELECT j.* FROM video_sequence_jobs j JOIN sessions s ON s.id=j.session AND s.owner=j.owner WHERE j.state IN ('queued','cancel_requested') ORDER BY j.created LIMIT 1"
            ).fetchone()
        if row:
            with worker_lock:
                run(dict(row), stop)


def delete_owner(owner):
    with account.db() as db:
        rows = [dict(r) for r in db.execute('SELECT * FROM video_sequence_jobs WHERE owner=?', (owner,))]
    for row in rows:
        if row['state'] in ACTIVE:
            cancel(row['id'])
    until = time.monotonic() + 90
    while any(get(r['id'])['state'] in ACTIVE for r in rows):
        if time.monotonic() > until:
            raise ValueError('Une génération vidéo s’arrête encore. Réessaie dans un instant.')
        time.sleep(1)
    for row in rows:
        purge(row['id'])
    with account.db() as db:
        db.execute('DELETE FROM video_sequence_jobs WHERE owner=?', (owner,))


def delete_session(owner, sid):
    with account.db() as db:
        rows = [
            dict(r) for r in db.execute('SELECT * FROM video_sequence_jobs WHERE owner=? AND session=?', (owner, sid))
        ]
    if any(r['state'] in ACTIVE for r in rows):
        raise ValueError('Attends l’arrêt de la vidéo avant de supprimer la conversation.')
    for row in rows:
        purge(row['id'])
    with account.db() as db:
        db.execute('DELETE FROM video_sequence_jobs WHERE owner=? AND session=?', (owner, sid))


def purge(jid):
    directory = folder(jid)
    if directory.is_symlink():
        raise ValueError('Invalid video workspace')
    if directory.exists():
        shutil.rmtree(directory)
    for i in range(video_requests.MAX_SEGMENTS):
        target = STUDIO / 'outputs' / ('kchat-sequence-' + jid + '-' + str(i))
        if target.is_symlink():
            raise ValueError('Invalid LTX workspace')
        if target.exists():
            shutil.rmtree(target)


def register(a):
    init()
    from fastapi import Request, HTTPException

    @a.app.get('/api/sessions/{sid}/video-progress')
    def progress(sid: str, request: Request):
        owner = a.user(request)['id']
        a.owned_session(sid, owner)
        row = latest(owner, sid)
        with account.db() as db:
            last = db.execute('SELECT coalesce(max(id),0) FROM messages WHERE session=?', (sid,)).fetchone()[0]
        return {'video': public(row) if row else None, 'latest_message_id': last}

    @a.app.post('/api/sessions/{sid}/video/{jid}/{action}')
    def manage(sid: str, jid: str, action: str, request: Request):
        owner = a.user(request)['id']
        session = a.owned_session(sid, owner)
        if action not in ('resume', 'cancel'):
            raise HTTPException(422, 'Action inconnue.')
        try:
            return tool({'action': action, 'job': jid}, session['native'])
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
