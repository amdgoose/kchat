"""Account-scoped Hermes tools. Identity comes exclusively from the native session."""

import hashlib
import io
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import smtplib
import sqlite3
import ssl
import time
import unicodedata
import zipfile
from contextlib import contextmanager
from email.message import EmailMessage

import httpx
from dotenv import dotenv_values

DATA = Path(os.environ.get('KCHAT_DATA', '/home/arnaud/HERMES/kchat-data'))
NATIVE_DB = Path(os.environ.get('KCHAT_NATIVE_DB', '/home/arnaud/HERMES/.hermes-web/profiles/kchat/state.db'))
SITES = Path(os.environ.get('KCHAT_SITES', '/srv/kchat-sites'))
MAIL_ENV = Path(os.environ.get('KCHAT_MAIL_ENV', '/home/arnaud/HERMES/.hermes-web/profiles/public/.env'))
MEDIA_ROOTS = [
    Path('/home/arnaud/HERMES/.hermes-web/generated-images'),
    Path('/home/arnaud/HERMES/.hermes-web/generated-videos'),
]
WHATSAPP_SESSION = Path(
    os.environ.get('KCHAT_WHATSAPP_SESSION', '/home/arnaud/HERMES/.hermes-web/platforms/whatsapp/session')
)
LIMIT = 500_000_000


class DeliveryRejected(RuntimeError):
    """The transport rejected this request before accepting a message."""

    pass


@contextmanager
def db():
    c = sqlite3.connect(DATA / 'accounts.sqlite3', timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS account_artifacts(id TEXT PRIMARY KEY, owner TEXT, session TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS account_artifact_origins(file TEXT PRIMARY KEY, owner TEXT, path TEXT);
        CREATE TABLE IF NOT EXISTS admin_deletions(owner TEXT PRIMARY KEY, native_ids TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS account_sites(owner TEXT PRIMARY KEY, slug TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS site_files(owner TEXT, path TEXT, size INTEGER, PRIMARY KEY(owner,path));
        CREATE TABLE IF NOT EXISTS account_deliveries(owner TEXT, session TEXT, key TEXT, fingerprint TEXT, state TEXT, created REAL, PRIMARY KEY(owner,key));
        ''')
    import agent_jobs

    agent_jobs.init()
    import whatsapp_handoff

    whatsapp_handoff.init()
    import document_agent

    document_agent.init()
    import runtime_state

    runtime_state.init()


def identity(native):
    if not isinstance(native, str) or not native:
        raise ValueError('Session de compte requise.')
    # A compression can rotate the native ID before KChat receives run.completed.
    seen = set()
    candidate = native
    for _ in range(40):
        if candidate in seen:
            break
        seen.add(candidate)
        with db() as c:
            row = c.execute(
                '''SELECT u.id,u.email,u.first,u.last,u.phone,u.whatsapp,s.id AS session
                FROM sessions s JOIN users u ON u.id=s.owner WHERE s.native=?
                AND NOT EXISTS(SELECT 1 FROM kchat_disabled_accounts d WHERE d.owner=u.id)''',
                (candidate,),
            ).fetchone()
            work = c.execute('SELECT id,kind,state FROM agent_runs WHERE native=?', (candidate,)).fetchone()
            if not row and work:
                row = c.execute(
                    '''SELECT u.id,u.email,u.first,u.last,u.phone,u.whatsapp,s.id AS session
                    FROM agent_runs r JOIN users u ON u.id=r.owner
                    JOIN sessions s ON s.id=r.parent_session AND s.owner=u.id WHERE r.native=?
                    AND NOT EXISTS(SELECT 1 FROM kchat_disabled_accounts d WHERE d.owner=u.id)''',
                    (candidate,),
                ).fetchone()
            if row and c.execute('SELECT 1 FROM admin_deletions WHERE owner=?', (row['id'],)).fetchone():
                raise ValueError('Ce compte est en cours de suppression.')
        if row:
            result = dict(row)
            if work and (
                work['kind'] == 'delegate' or work['state'] in ('starting', 'running', 'cancel_requested', 'stopping')
            ):
                if work['state'] not in ('starting', 'running'):
                    raise ValueError('Cette exécution est arrêtée.')
                result['_agent_run'] = dict(work)
            return result
        if not NATIVE_DB.exists():
            break
        with sqlite3.connect('file:' + str(NATIVE_DB) + '?mode=ro', uri=True) as c:
            row = c.execute('SELECT parent_session_id FROM sessions WHERE id=?', (candidate,)).fetchone()
        if not row or not row[0]:
            break
        candidate = row[0]
    raise ValueError('Cette session ne correspond pas à un compte KChat.')


def occupied(c, owner):
    import runtime_state

    return (
        c.execute('SELECT coalesce(sum(size),0) FROM files WHERE owner=?', (owner,)).fetchone()[0]
        + c.execute('SELECT coalesce(sum(size),0) FROM site_files WHERE owner=?', (owner,)).fetchone()[0]
        + runtime_state.used(c, owner)
    )


def generated(native, path):
    u = identity(native)
    p = Path(path).resolve()
    if not any(p.is_relative_to(root.resolve()) for root in MEDIA_ROOTS) or not p.is_file():
        raise ValueError('Fichier généré non autorisé.')
    size = p.stat().st_size
    if size > 60 * 1024 * 1024:
        raise ValueError('Fichier généré trop volumineux (60 Mo maximum).')
    mime = mimetypes.guess_type(p.name)[0]
    if mime not in ('image/png', 'image/jpeg', 'image/webp', 'video/mp4', 'audio/mpeg', 'audio/ogg'):
        raise ValueError('Format média non pris en charge.')
    fid = secrets.token_hex(24)
    target = DATA / 'files' / fid
    try:
        shutil.copyfile(p, target)
        target.chmod(0o600)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if occupied(c, u['id']) + size > LIMIT:
                raise ValueError('La limite de stockage de 500 Mo est atteinte.')
            name = 'Khassoum-' + fid[:6] + p.suffix.lower()
            c.execute('INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, u['id'], name, mime, size, time.time()))
            c.execute('INSERT INTO account_artifacts VALUES (?,?,?,?)', (fid, u['id'], u['session'], time.time()))
            c.execute('INSERT INTO account_artifact_origins VALUES (?,?,?)', (fid, u['id'], str(p)))
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return {'id': fid, 'name': name, 'mime': mime, 'size': size}


def artifacts(session, since):
    with db() as c:
        return [
            dict(r)
            for r in c.execute(
                'SELECT f.id,f.name,f.mime,f.size FROM account_artifacts a JOIN files f ON f.id=a.id JOIN sessions s ON s.id=a.session AND s.owner=f.owner WHERE a.session=? AND a.created>=? ORDER BY a.created',
                (session, since),
            )
        ]


def file_for(u, key):
    with db() as c:
        if key in ('first_image', 'first_generated_image'):
            if key == 'first_generated_image':
                row = c.execute(
                    '''SELECT f.* FROM account_artifacts a JOIN files f ON f.id=a.id
                    WHERE a.owner=? AND a.session=? AND f.owner=? AND f.mime LIKE 'image/%'
                    ORDER BY a.created,a.id LIMIT 1''',
                    (u['id'], u['session'], u['id']),
                ).fetchone()
            else:
                row = c.execute(
                    '''SELECT f.* FROM files f JOIN (
                    SELECT a.id,a.created AS stamp FROM account_artifacts a WHERE a.owner=? AND a.session=?
                    UNION ALL SELECT json_extract(j.value,'$.id'),m.created FROM messages m JOIN json_each(m.files) j WHERE m.session=?
                    ) refs ON refs.id=f.id WHERE f.owner=? AND f.mime LIKE 'image/%' ORDER BY refs.stamp,f.id LIMIT 1''',
                    (u['id'], u['session'], u['session'], u['id']),
                ).fetchone()
        elif key == 'latest_uploaded_image':
            row = c.execute(
                '''SELECT f.* FROM messages m JOIN json_each(m.files) j
                JOIN files f ON f.id=json_extract(j.value,'$.id')
                WHERE m.session=? AND m.role='user' AND f.owner=? AND f.mime LIKE 'image/%'
                ORDER BY m.created DESC,m.id DESC,j.key DESC LIMIT 1''',
                (u['session'], u['id']),
            ).fetchone()
        elif key in ('latest_image', 'latest_video', 'latest_file', 'latest_pdf'):
            mime = {
                'latest_image': 'image/%',
                'latest_video': 'video/%',
                'latest_file': '%',
                'latest_pdf': 'application/pdf',
            }[key]
            row = c.execute(
                '''SELECT f.* FROM files f JOIN (
                SELECT a.id,a.created AS stamp FROM account_artifacts a WHERE a.owner=? AND a.session=?
                UNION ALL SELECT json_extract(j.value,'$.id'),m.created FROM messages m JOIN json_each(m.files) j WHERE m.session=?
                ) refs ON refs.id=f.id WHERE f.owner=? AND f.mime LIKE ? ORDER BY refs.stamp DESC LIMIT 1''',
                (u['id'], u['session'], u['session'], u['id'], mime),
            ).fetchone()
        else:
            row = c.execute('SELECT * FROM files WHERE id=? AND owner=?', (key, u['id'])).fetchone()
            if not row:
                row = c.execute(
                    'SELECT f.* FROM files f JOIN library l ON l.file=f.id WHERE l.id=? AND l.owner=? AND f.owner=?',
                    (key, u['id'], u['id']),
                ).fetchone()
    if not row:
        raise ValueError('Fichier introuvable dans ton compte. Génère ou joins le fichier avant de l’envoyer.')
    f = dict(row)
    if not re.fullmatch(r'[a-f0-9]{48}', f['id']):
        raise ValueError('Identifiant de fichier invalide.')
    f['path'] = DATA / 'files' / f['id']
    if not f['path'].is_file():
        raise ValueError('Fichier indisponible.')
    return f


def profile(args, native):
    u = identity(native)
    with db() as c:
        row = c.execute('SELECT slug FROM account_sites WHERE owner=?', (u['id'],)).fetchone()
    return {
        'first': u['first'],
        'last': u['last'],
        'email': u['email'],
        'phone': u['phone'] or None,
        'email_available': bool(u['email']),
        'whatsapp_available': bool(u['phone']),
        'send_to_self': {'tool': 'kchat_send_to_me', 'recipient_required': False},
        'kchat_url': 'https://kchat.toure.pro/',
        'personal_site_url': 'https://khassoum.toure.pro/sites/' + row[0] + '/' if row else None,
        'instruction': 'Ces noms et coordonnées sont ceux du compte connecté, pas du destinataire externe. Pour envoyer à moi / mon email / mon WhatsApp, appelle kchat_send_to_me avec channel, text ou file, et request_id : le serveur lit les coordonnées du profil à chaque envoi. Aucun recipient à fournir, aucun numéro ou email à redemander lorsque disponible. Pour inviter quelqu’un à KChat, utiliser uniquement kchat_url ; personal_site_url est sans rapport avec l’inscription. Une destination externe explicitement fournie utilise kchat_send_message. Téléphone absent : demander Mon profil seulement pour un envoi WhatsApp à soi-même.',
    }


def contact_context(native):
    """Fresh, server-derived availability; no contact or name from model memory."""
    u = identity(native)
    state = json.dumps({'email_available': bool(u['email']), 'whatsapp_available': bool(u['phone'])})
    return (
        '\n\nPROFIL AUTHENTIFIÉ ACTUEL / CURRENT AUTHENTICATED PROFILE\n'
        + state
        + '\nPour « envoie-moi », « mon email », « mon WhatsApp » / "send me", "my email", "my WhatsApp": '
        'appelle kchat_send_to_me avec channel=email ou whatsapp, text et/ou file, request_id. '
        'Cet outil résout lui-même les coordonnées actuelles du compte. Ne fournis aucun recipient. '
        'Tu peux envoyer sans connaître ni recopier le numéro ou l’adresse. '
        'Ne demande pas de coordonnées déjà disponibles, ne les invente pas et ne les cherche pas dans la mémoire, '
        'les documents ou le navigateur. khassoum_account permet de relire le profil si nécessaire. '
        'Un ancien refus dans l’historique est obsolète. Demande Mon profil uniquement si le canal demandé manque. '
        'Pour un destinataire externe explicitement indiqué, utilise kchat_send_message. '
        'Ne confirme un envoi qu’après success=true ; ne relance pas un état incertain.\n'
    )


def requested_attachment_mime(u):
    """Only formats belonging to the current task constrain the delivery."""
    import turn_policy

    formats = turn_policy.current(u)['formats']
    return turn_policy.FORMATS[formats[0]] if len(formats) == 1 else None


def verified_document_for_delivery(u, f, requested):
    """Protect the exact validated file and reject a stale file during a document turn."""
    if f['mime'] != 'application/pdf':
        return
    with db() as c:
        validated = c.execute(
            "SELECT report FROM document_jobs WHERE owner=? AND file_id=? AND state='completed'", (u['id'], f['id'])
        ).fetchone()
        turn = c.execute(
            "SELECT id,content FROM messages WHERE session=? AND role='user' ORDER BY id DESC LIMIT 1", (u['session'],)
        ).fetchone()
        jobs = c.execute(
            'SELECT state,file_id FROM document_jobs WHERE owner=? AND session=? AND turn_id=?',
            (u['id'], u['session'], turn['id'] if turn else 0),
        ).fetchall()
    if validated and hashlib.sha256(f['path'].read_bytes()).hexdigest() != json.loads(validated[0])['sha256']:
        raise ValueError('Le PDF a changé après validation. Aucun envoi effectué ; crée une nouvelle version validée.')
    if requested == 'application/pdf' and jobs:
        explicit = bool(turn and (f['id'] in turn['content'] or f['name'].lower() in turn['content'].lower()))
        accepted = {row['file_id'] for row in jobs if row['state'] == 'completed'}
        if f['id'] not in accepted and not explicit:
            raise ValueError(
                'Ce fichier est une ancienne version ou n’a pas passé la validation Documents pour cette demande. Aucun envoi effectué ; utilise uniquement le fichier validé retourné par kchat_document.'
            )


def send_to_me(args, native):
    """The caller cannot override the destination of an account delivery."""
    if 'recipient' in args:
        raise ValueError('kchat_send_to_me utilise uniquement le profil connecté, sans recipient.')
    return send(args, native)


def files(args, native):
    u = identity(native)
    query = str(args.get('query', ''))[:150]
    with db() as c:
        rows = c.execute(
            'SELECT id,name,mime,size FROM files WHERE owner=? AND instr(lower(name),lower(?))>0 ORDER BY created DESC LIMIT 60',
            (u['id'], query),
        ).fetchall()
    return {
        'files': [dict(r) for r in rows],
        'instruction': 'Identifiants utilisables dans khassoum_send et pour les ressources explicitement demandées dans khassoum_site.',
    }


def send_email(u, subject, text, f):
    e = dotenv_values(MAIL_ENV)
    sender = e.get('EMAIL_ADDRESS') or e.get('GOOSE_EMAIL_ADDRESS')
    password = e.get('EMAIL_PASSWORD') or e.get('GOOSE_EMAIL_PASSWORD')
    host = e.get('EMAIL_SMTP_HOST') or e.get('GOOSE_SMTP_HOST')
    port = int(e.get('EMAIL_SMTP_PORT') or e.get('GOOSE_SMTP_PORT') or 587)
    if not all((sender, password, host)):
        raise RuntimeError('Email configuration unavailable')
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = 'Khassoum Corporation <' + sender + '>'
    msg['To'] = u['email']
    msg.set_content(text or 'Ton fichier demandé dans KChat est en pièce jointe.')
    if f:
        if f['size'] > 18 * 1024 * 1024:
            raise ValueError('Pièce jointe trop volumineuse pour un email (18 Mo maximum).')
        main, sub = f['mime'].split('/', 1)
        msg.add_attachment(f['path'].read_bytes(), maintype=main, subtype=sub, filename=f['name'])
    context = ssl.create_default_context()
    smtp = (
        smtplib.SMTP_SSL(host, port, timeout=45, context=context)
        if port == 465
        else smtplib.SMTP(host, port, timeout=45)
    )
    with smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(sender, password)
        smtp.send_message(msg)


def send_whatsapp(u, text, f):
    try:
        token = (WHATSAPP_SESSION / '.bridge-token').read_text(encoding='utf-8-sig').strip()
    except OSError:
        raise DeliveryRejected(
            'L’authentification du service WhatsApp est indisponible. Aucun envoi effectué.'
        ) from None
    if len(token) < 32:
        raise DeliveryRejected('L’authentification du service WhatsApp est indisponible. Aucun envoi effectué.')
    body = {'chatId': u['phone'][1:] + '@s.whatsapp.net'}
    if f:
        kind = f['mime'].split('/')[0]
        body.update(
            filePath=str(f['path']),
            mediaType=kind if kind in ('image', 'video', 'audio') else 'document',
            caption=text,
            fileName=f['name'],
        )
        endpoint = '/send-media'
    else:
        body['message'] = text
        endpoint = '/send'
    r = httpx.post(
        'http://127.0.0.1:3000' + endpoint,
        json=body,
        headers={'Authorization': 'Bearer ' + token},
        timeout=90,
        trust_env=False,
    )
    if r.status_code in (401, 403):
        raise DeliveryRejected('Le service WhatsApp a refusé l’authentification. Aucun envoi effectué.')
    if r.status_code == 503:
        raise DeliveryRejected('Le service WhatsApp est déconnecté. Aucun envoi effectué.')
    if r.status_code in (400, 404, 413, 415):
        raise DeliveryRejected('Le service WhatsApp a rejeté le fichier ou la requête. Aucun envoi effectué.')
    r.raise_for_status()
    receipt = r.json()
    if receipt.get('success') is not True:
        raise RuntimeError('WhatsApp delivery failed')
    import whatsapp_handoff

    whatsapp_handoff.record(u, text, f, receipt)


def send(args, native):
    u = identity(native)
    channel = args.get('channel')
    text = str(args.get('text', '')).strip()
    subject = str(args.get('subject', 'Ton message KChat')).strip()
    import agent_jobs

    agent_jobs.guard(u, 'kchat_send_message', args)
    if channel not in ('email', 'whatsapp'):
        raise ValueError('Choisis email ou whatsapp.')
    import turn_policy

    turn_policy.guard_send(u, channel)
    recipient = args.get('recipient')
    if recipient is not None and (not isinstance(recipient, str) or not recipient.strip()):
        raise ValueError('Destinataire invalide. Omettre recipient pour utiliser le compte.')
    target = dict(u)
    if recipient is not None:
        recipient = recipient.strip()
        if channel == 'email':
            if len(recipient) > 254 or not re.fullmatch(
                r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", recipient
            ):
                raise ValueError(
                    'Adresse email invalide. Indique une seule adresse, sans nom ni liste de destinataires.'
                )
            local, domain = recipient.rsplit('@', 1)
            recipient = local + '@' + domain.lower()
            target['email'] = recipient
        else:
            recipient = re.sub(r'[\s().-]', '', recipient)
            if recipient.startswith('00'):
                recipient = '+' + recipient[2:]
            if not re.fullmatch(r'\+[1-9]\d{7,14}', recipient):
                raise ValueError(
                    'Numéro WhatsApp invalide. Demande le numéro avec son indicatif international, sans le deviner.'
                )
            target['phone'] = recipient
    if channel == 'whatsapp' and not target['phone']:
        return {
            'success': False,
            'needs_profile': True,
            'error': 'Ton numéro de téléphone manque. Ouvre Mon profil, renseigne ton numéro au format international et enregistre-le, puis redemande l’envoi.',
        }
    if channel == 'email' and not target['email']:
        return {
            'success': False,
            'needs_profile': True,
            'error': 'Ton adresse email est indisponible dans le compte. Vérifie Mon profil ; ne devine pas une autre adresse.',
        }
    if channel == 'whatsapp' and not re.fullmatch(r'\+[1-9]\d{7,14}', target['phone']):
        raise ValueError('Mets à jour ton téléphone dans Mon profil.')
    if len(text) > 30000 or len(subject) > 200 or '\n' in subject or '\r' in subject:
        raise ValueError('Message ou objet invalide.')
    f = file_for(u, args['file']) if args.get('file') else None
    declared = args.get('file_type')
    expected = {'pdf': 'application/pdf', 'image': 'image/', 'video': 'video/'}.get(declared)
    if declared is not None and expected is None:
        raise ValueError('file_type doit être pdf, image ou video.')
    requested = requested_attachment_mime(u)
    if f:
        turn_policy.guard_delivery_file(u, f)
        for kind in (requested, expected):
            if kind and not (f['mime'].startswith(kind) if kind.endswith('/') else f['mime'] == kind):
                raise ValueError(
                    'Le fichier choisi ne correspond pas au format demandé ('
                    + kind
                    + '). Aucun envoi effectué. Pour un PDF, crée ou exporte le document puis utilise son attachment_id ou latest_pdf ; ne remplace jamais un PDF par une image.'
                )
        if f['mime'] == 'application/pdf' and not f['path'].read_bytes()[:5] == b'%PDF-':
            raise ValueError('Le fichier PDF est invalide. Aucun envoi effectué.')
        verified_document_for_delivery(u, f, requested or expected)
    if not text and not f:
        raise ValueError('Texte ou fichier requis.')
    key = str(args.get('request_id', ''))
    if not re.fullmatch(r'[a-zA-Z0-9_-]{8,80}', key):
        raise ValueError(
            'request_id requis (8 à 80 caractères). Réutilise le même identifiant si cet envoi est retenté.'
        )
    destination = target['email'] if channel == 'email' else target['phone']
    fingerprint = hashlib.sha256(
        json.dumps([channel, destination, text, subject, f['id'] if f else None], ensure_ascii=False).encode()
    ).hexdigest()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        previous = c.execute('SELECT * FROM account_deliveries WHERE owner=? AND key=?', (u['id'], key)).fetchone()
        if previous:
            if previous['fingerprint'] != fingerprint:
                raise ValueError('Cet identifiant correspond à un autre envoi. Utilise un nouvel identifiant.')
            if previous['state'] == 'failed':
                return {
                    'success': False,
                    'state': 'failed',
                    'error': 'L’envoi précédent a été rejeté avant sa prise en charge. Aucun envoi confirmé. Réessaie après correction du service.',
                }
            return {
                'success': previous['state'] == 'sent',
                'state': previous['state'],
                'instruction': 'Déjà envoyé, ne pas renvoyer.'
                if previous['state'] == 'sent'
                else 'État incertain : ne pas renvoyer automatiquement. Demander à l’utilisateur de vérifier la réception.',
            }
        if (
            c.execute(
                'SELECT count(*) FROM account_deliveries WHERE owner=? AND created>?', (u['id'], time.time() - 3600)
            ).fetchone()[0]
            >= 20
        ):
            raise ValueError('Limite de 20 envois par heure atteinte.')
        import regression_delivery_guard

        regression_delivery_guard.claim(c, u, channel, target, f, args)
        c.execute(
            'INSERT INTO account_deliveries VALUES (?,?,?,?,?,?)',
            (u['id'], u['session'], key, fingerprint, 'pending', time.time()),
        )
    try:
        if channel == 'email':
            send_email(target, subject, text, f)
        else:
            send_whatsapp(target, text, f)
    except DeliveryRejected as error:
        with db() as c:
            c.execute("UPDATE account_deliveries SET state='failed' WHERE owner=? AND key=?", (u['id'], key))
        return {
            'success': False,
            'state': 'failed',
            'error': str(error),
            'instruction': 'Rejet avant prise en charge. Aucun envoi effectué ; ne relance pas automatiquement et ne propose pas un autre canal sans demande.',
        }
    except ValueError:
        with db() as c:
            c.execute('DELETE FROM account_deliveries WHERE owner=? AND key=?', (u['id'], key))
        raise
    except Exception:
        with db() as c:
            c.execute("UPDATE account_deliveries SET state='uncertain' WHERE owner=? AND key=?", (u['id'], key))
        return {
            'success': False,
            'state': 'uncertain',
            'error': 'Le service n’a pas confirmé l’envoi. Vérifie la réception avant de demander un nouvel envoi.',
        }
    with db() as c:
        c.execute("UPDATE account_deliveries SET state='sent' WHERE owner=? AND key=?", (u['id'], key))
    return {
        'success': True,
        'channel': channel,
        'state': 'sent',
        'recipient': destination,
        'instruction': 'Le service a accepté l’envoi à ce destinataire.',
    }


def site_path(value):
    value = str(value)
    p = PurePosixPath(value)
    if (
        not value
        or len(value) > 180
        or '\\' in value
        or p.is_absolute()
        or any(
            x.startswith('.') or not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*', x) for x in value.split('/')
        )
    ):
        raise ValueError('Chemin de site invalide.')
    if p.suffix.lower() not in (
        '.html',
        '.css',
        '.js',
        '.json',
        '.txt',
        '.svg',
        '.png',
        '.jpg',
        '.jpeg',
        '.webp',
        '.gif',
        '.mp4',
        '.pdf',
        '.woff',
        '.woff2',
        '.ico',
        '.zip',
    ):
        raise ValueError('Le site accepte uniquement des fichiers statiques.')
    return value


def site_slug(u, c):
    row = c.execute('SELECT slug FROM account_sites WHERE owner=?', (u['id'],)).fetchone()
    if row:
        return row[0]

    def normalize(s):
        return re.sub(
            '[^a-z0-9]+', '_', unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
        ).strip('_')[:40]

    base = (normalize(u['last']) or 'nom') + '_' + (normalize(u['first']) or 'prenom')
    slug = base
    if c.execute('SELECT 1 FROM account_sites WHERE slug=?', (slug,)).fetchone():
        slug = base + '_' + u['id'][:10]
    c.execute('INSERT INTO account_sites VALUES (?,?)', (u['id'], slug))
    return slug


def site(args, native):
    u = identity(native)
    action = args.get('action', 'list')
    if action not in ('list', 'read', 'publish', 'check'):
        raise ValueError('Action inconnue.')
    if action == 'check':
        import site_runtime

        return site_runtime.request(native, args.get('path', 'index.html'), args.get('click'))
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        slug = site_slug(u, c)
    root = SITES / slug
    url = 'https://khassoum.toure.pro/sites/' + slug + '/'
    if action == 'list':
        with db() as c:
            rows = [
                dict(r) for r in c.execute('SELECT path,size FROM site_files WHERE owner=? ORDER BY path', (u['id'],))
            ]
        return {'url': url, 'files': rows}
    if action == 'read':
        key = site_path(args.get('path', 'index.html'))
        with db() as c:
            row = c.execute('SELECT 1 FROM site_files WHERE owner=? AND path=?', (u['id'], key)).fetchone()
        if not row or not (root / key).is_file():
            raise ValueError('Fichier de site introuvable.')
        if Path(key).suffix not in ('.html', '.css', '.js', '.json', '.txt', '.svg'):
            raise ValueError('Lecture réservée aux fichiers texte du site.')
        return {'path': key, 'content': (root / key).read_text()[:120000]}
    files = args.get('files', [])
    if not isinstance(files, list) or not 1 <= len(files) <= 50:
        raise ValueError('Fournis 1 à 50 fichiers.')
    prepared = {}
    for item in files:
        if not isinstance(item, dict):
            raise ValueError('Chaque fichier doit être un objet avec path et content ou file_id.')
        key = site_path(item.get('path', ''))
        if key in prepared:
            raise ValueError('Chemin dupliqué.')
        if Path(key).suffix.lower() == '.zip' and not item.get('file_id'):
            raise ValueError(
                'Pour publier un ZIP réel, exporte le fichier avec kchat_workspace action=export puis fournis son attachment_id dans file_id. Ne fournis ni base64 ni lien externe.'
            )
        if item.get('file_id'):
            if 'content' in item:
                raise ValueError('Choisis content ou file_id pour chaque fichier, jamais les deux.')
            f = file_for(u, item['file_id'])
            raw = f['path'].read_bytes()
        else:
            if not isinstance(item.get('content'), str):
                raise ValueError('Fournis content ou le file_id du fichier exporté.')
            raw = item['content'].encode()
        if len(raw) > 200_000_000:
            raise ValueError('Fichier de site trop volumineux (200 Mo maximum).')
        import site_validation

        site_validation.validate(key, raw)
        if Path(key).suffix.lower() == '.zip' and not zipfile.is_zipfile(io.BytesIO(raw)):
            raise ValueError('Le fichier choisi n’est pas une archive ZIP valide. Aucun fichier publié.')
        prepared[key] = raw
    if sum(map(len, prepared.values())) > 250_000_000:
        raise ValueError('Envoi de site limité à 250 Mo.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        old = {r['path']: r['size'] for r in c.execute('SELECT path,size FROM site_files WHERE owner=?', (u['id'],))}
        delta = sum(len(v) - old.get(k, 0) for k, v in prepared.items())
        if occupied(c, u['id']) + delta > LIMIT:
            raise ValueError('La limite de stockage de 500 Mo est atteinte.')
        if sum(old.values()) + delta > 500_000_000:
            raise ValueError('Site limité à 500 Mo.')
        root.mkdir(parents=True, exist_ok=True, mode=0o755)
        for key, raw in prepared.items():
            target = root / key
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            if not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():
                raise ValueError('Chemin de site non autorisé.')
            temporary = target.with_name(target.name + '.' + secrets.token_hex(8) + '.tmp')
            try:
                temporary.write_bytes(raw)
                temporary.chmod(0o644)
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
            c.execute('INSERT OR REPLACE INTO site_files VALUES (?,?,?)', (u['id'], key, len(raw)))
    import site_runtime

    pages = [key for key, raw in prepared.items() if Path(key).suffix.lower() == '.html' and b'<script' in raw.lower()]
    checks = {
        key: site_runtime.request(native, key)
        if index < 3
        else {
            'available': False,
            'runtime_ok': None,
            'error': 'Contrôle automatique limité à trois pages ; utilise action=check pour celle-ci.',
        }
        for index, key in enumerate(pages)
    }
    runtime_failed = any(result.get('runtime_ok') is False for result in checks.values())
    return {
        'success': not runtime_failed,
        'url': url,
        'published': list(prepared),
        'validation': {'functional_tested': False, 'pages': checks},
        'files': [{'path': key, 'url': url + key, 'size': len(raw)} for key, raw in prepared.items()],
        'instruction': (
            'Les fichiers sont publiés mais le navigateur a détecté une erreur JavaScript au démarrage : corrige les page_errors avant d’annoncer un succès. '
            if runtime_failed
            else 'Ces fichiers sont publics. '
        )
        + 'Le contrôle de démarrage utilise la politique réelle du site. Le stockage localStorage/sessionStorage peut être interdit : ces accès doivent rester facultatifs et protégés par try/catch, sans arrêter l’initialisation. Utilise action=check avec path exact et click=["#identifiant-du-bouton"] pour essayer les boutons même si kchat_browser ne peut pas joindre l’URL publique. Ce contrôle ne prouve pas toute la logique de l’application ; vérifie les comportements demandés avant de les annoncer comme testés. Donne les URL exactes de files. Les autres fichiers du site sont conservés.',
    }


def call(handler, args, session_id):
    try:
        return json.dumps(handler(args, session_id), ensure_ascii=False)
    except ValueError as error:
        return json.dumps({'success': False, 'error': str(error)}, ensure_ascii=False)
    except Exception:
        return json.dumps(
            {'success': False, 'error': 'Outil momentanément indisponible. Ne prétends pas avoir effectué l’action.'},
            ensure_ascii=False,
        )
