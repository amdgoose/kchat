"""Resolve WhatsApp forwarding against actual KChat deliveries, never chat history."""

import hashlib
import json
import re
import time
import unicodedata
import account_tools as account

TTL = 24 * 3600
CLARIFY = 'Pour éviter de mélanger les conversations, réponds directement au fichier ou au texte reçu de KChat avec « envoie-le sur mon email ». Si cet envoi est ancien, renvoie-le depuis KChat. Je ne reprendrai aucun contenu dans un ancien historique WhatsApp.'


def init():
    with account.db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS whatsapp_handoffs(
          message_id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
          phone TEXT NOT NULL, file TEXT REFERENCES files(id) ON DELETE CASCADE,
          text TEXT NOT NULL, file_hash TEXT, created REAL NOT NULL, interrupted INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS whatsapp_handoffs_phone ON whatsapp_handoffs(phone,created);
        ''')


def record(u, text, f, receipt):
    """Only self-deliveries can expose the sending account's file on a reply."""
    message_id = receipt.get('messageId')
    if not isinstance(message_id, str) or not message_id or not u.get('session'):
        return
    with account.db() as c:
        rows = c.execute('SELECT id FROM users WHERE phone=?', (u['phone'],)).fetchall()
        if len(rows) != 1 or rows[0]['id'] != u['id']:
            return
        if not c.execute('SELECT 1 FROM sessions WHERE id=? AND owner=?', (u['session'], u['id'])).fetchone():
            return
        if f and not c.execute('SELECT 1 FROM files WHERE id=? AND owner=?', (f['id'], u['id'])).fetchone():
            return
        c.execute(
            'INSERT OR IGNORE INTO whatsapp_handoffs(message_id,owner,session,phone,file,text,file_hash,created) VALUES (?,?,?,?,?,?,?,?)',
            (
                message_id,
                u['id'],
                u['session'],
                u['phone'],
                f['id'] if f else None,
                text,
                hashlib.sha256(f['path'].read_bytes()).hexdigest() if f else None,
                time.time(),
            ),
        )
        c.execute('DELETE FROM whatsapp_handoffs WHERE created<?', (time.time() - 30 * 86400,))


def normalized(text):
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()


def forwarding(text):
    t = normalized(text)
    email = bool(re.search(r'\b(e-?mail|courriel)\b', t))
    send = bool(re.search(r'\b(envo[yi]\w*|send|forward|transf\w*|renvo[yi]\w*|email|mail)\b', t))
    reference = bool(re.search(r'\b(le|la|les|moi|mon|mes|it|this|that|me|my|fichier|document|texte|file)\b', t))
    return email and send and reference


def phone_from_event(data):
    if data.get('isGroup') or data.get('fromOwner'):
        return None
    sender = str(data.get('senderId', ''))
    if not re.fullmatch(r'[1-9]\d{7,14}(?::\d+)?@s\.whatsapp\.net', sender):
        return None
    # Never treat an unresolved WhatsApp LID as a phone number.
    return '+' + sender.split('@')[0].split(':')[0]


def route(data):
    """Return None to leave an unrelated chat alone, otherwise consume the request."""
    text = str(data.get('body', ''))
    wants_forward = forwarding(text)
    phone = phone_from_event(data)
    if not phone:
        return CLARIFY if wants_forward and not data.get('isGroup') and not data.get('fromOwner') else None
    with account.db() as c:
        users = c.execute('SELECT id FROM users WHERE phone=?', (phone,)).fetchall()
        if not users:
            return None
        if len(users) != 1:
            return CLARIFY if wants_forward else None
        owner = users[0]['id']
        rows = c.execute(
            'SELECT * FROM whatsapp_handoffs WHERE owner=? AND phone=? ORDER BY created DESC LIMIT 100', (owner, phone)
        ).fetchall()
        if not wants_forward:
            # Once the user changes topic, an unquoted pronoun is no longer reliable.
            if text.strip() and not re.fullmatch(r'[\s!.]*(merci|thank you|thanks|ok|super)[\s!.]*', normalized(text)):
                c.execute('UPDATE whatsapp_handoffs SET interrupted=1 WHERE owner=? AND phone=?', (owner, phone))
            return None
        quoted = data.get('quotedMessageId') if data.get('hasQuotedMessage') else None
        if quoted:
            matches = [r for r in rows if r['message_id'] == quoted]
        else:
            recent = [r for r in rows if r['created'] >= time.time() - TTL]
            if not recent:
                return CLARIFY
            latest = recent[0]
            # Two distinct recent deliveries are ambiguous without an explicit reply.
            matches = [r for r in recent if r['created'] >= latest['created'] - 600]
            if any(r['interrupted'] for r in matches):
                return CLARIFY
        if len(matches) != 1 or matches[0]['created'] < time.time() - TTL:
            return CLARIFY
        item = dict(matches[0])
        s = c.execute('SELECT native FROM sessions WHERE id=? AND owner=?', (item['session'], owner)).fetchone()
        if not s:
            return CLARIFY
    # External destinations, negative or compound requests need an explicit KChat turn.
    t = normalized(text)
    request = bool(
        re.search(
            r'\b(envoie|envoyez|renvoie|renvoyez|transfere|transferez|send|forward)\b|\b(email|mail)\s+(it|this|that|me)\b|\b(peux|pouvez|pourrais|pourriez|voudrais|merci de)\b.*\b(envoyer|renvoyer|transferer)\b',
            t,
        )
    )
    status_question = bool(
        re.search(r'\b(as[ -]tu|avez[ -]vous|tu as|did you|have you|already|deja|pourquoi|why)\b', t)
    )
    if (
        not request
        or status_question
        or not re.search(r'\b(mon|mes|my|moi|me)\b', t)
        or re.search(
            r'@|\b(pas|jamais|not|never|don.t|sans|without|sauf|instead|plutot|login|password|credentials|identifiants)\b|mot de passe',
            t,
        )
    ):
        return 'Ce transfert rapide utilise seulement ton email de profil et le contenu exact reçu. Pour une autre destination ou une modification, précise la demande dans KChat.'
    message_id = data.get('messageId')
    if not isinstance(message_id, str) or not message_id:
        return CLARIFY
    try:
        u = account.identity(s['native'])
        if u['id'] != owner or u['phone'] != phone:
            return CLARIFY
        if item['file']:
            f = account.file_for(u, item['file'])
            if hashlib.sha256(f['path'].read_bytes()).hexdigest() != item['file_hash']:
                return CLARIFY
        args = {
            'channel': 'email',
            'text': item['text'],
            'subject': 'Ton fichier KChat' if item['file'] else 'Ton texte KChat',
            'request_id': 'wa-forward-' + hashlib.sha256((phone + ':' + message_id).encode()).hexdigest(),
        }
        if item['file']:
            args['file'] = item['file']
        result = account.send_to_me(args, s['native'])
    except Exception:
        return 'Le transfert n’a pas pu être confirmé. Vérifie ton email avant de demander un nouvel envoi ; aucun ancien contenu WhatsApp ne sera utilisé.'
    if not result.get('success'):
        return 'Le transfert n’a pas été confirmé. Vérifie ton email avant de demander un nouvel envoi.'
    return (
        'Le fichier reçu de KChat a été transmis à ton email de profil.'
        if item['file']
        else 'Le texte reçu de KChat a été transmis à ton email de profil.'
    )
