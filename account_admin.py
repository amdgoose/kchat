"""Account administration available only to immutable, server-approved owners."""

import hashlib
import json
import re
import secrets
import time

import account_tools as account


def init():
    with account.db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS kchat_disabled_accounts(
          owner TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          disabled_by TEXT NOT NULL REFERENCES users(id),
          reason TEXT NOT NULL DEFAULT '',
          created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS kchat_admin_audit(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          admin TEXT NOT NULL,
          action TEXT NOT NULL,
          target TEXT,
          target_email TEXT,
          detail TEXT NOT NULL DEFAULT '{}',
          created REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS kchat_admin_audit_created
          ON kchat_admin_audit(admin,created);
        ''')


def _policy():
    try:
        value = json.loads((account.DATA / 'server-access.json').read_text())
        owners = value.get('account_admin_owners', [])
        return set(owners) if isinstance(owners, list) and all(isinstance(v, str) for v in owners) else set()
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def allowed(u):
    return not u.get('_agent_run') and u.get('id') in _policy()


def authorize(native):
    u = account.identity(native)
    if not allowed(u):
        raise ValueError('Administration des comptes réservée au compte administrateur autorisé.')
    return u


def context(native):
    try:
        u = account.identity(native)
    except ValueError:
        return ''
    if not allowed(u):
        return ''
    return (
        '\nADMINISTRATION KCHAT AUTORISÉE POUR CE COMPTE : utilise kchat_admin_accounts '
        'pour compter ou lister les comptes, valider une inscription en attente, désactiver/réactiver '
        'un compte, ou envoyer un lien de réinitialisation. Les mutations exigent l’adresse email exacte '
        'dans email ET confirmation. Ne jamais utiliser la suppression pour une simple désactivation.\n'
    )


def _email(value):
    value = str(value or '').strip().lower()
    if len(value) > 254 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", value):
        raise ValueError('Adresse email exacte requise.')
    return value


def _confirm(args, email):
    if str(args.get('confirmation', '')).strip().lower() != email:
        raise ValueError('Recopie exactement la même adresse dans confirmation pour cette action.')


def _audit(c, admin, action, target=None, email=None, detail=None):
    c.execute(
        'INSERT INTO kchat_admin_audit(admin,action,target,target_email,detail,created) VALUES (?,?,?,?,?,?)',
        (admin, action, target, email, json.dumps(detail or {}, ensure_ascii=False), time.time()),
    )


def _user(c, email):
    row = c.execute('SELECT * FROM users WHERE lower(email)=?', (email,)).fetchone()
    if not row:
        raise ValueError('Compte actif introuvable pour cette adresse.')
    return dict(row)


def _summary(c):
    total = c.execute('SELECT count(*) FROM users').fetchone()[0]
    disabled = c.execute('SELECT count(*) FROM kchat_disabled_accounts').fetchone()[0]
    now = time.time()
    pending = c.execute('SELECT count(*) FROM pending').fetchone()[0]
    valid = c.execute('SELECT count(*) FROM pending WHERE expires>?', (now,)).fetchone()[0]
    return {
        'success': True,
        'users': total,
        'active': total - disabled,
        'disabled': disabled,
        'pending': pending,
        'pending_link_valid': valid,
        'pending_link_expired': pending - valid,
    }


def _listing(c, args):
    status = str(args.get('status', 'all'))
    if status not in ('all', 'active', 'disabled', 'pending'):
        raise ValueError('Statut invalide.')
    limit = max(1, min(int(args.get('limit', 50)), 100))
    query = str(args.get('query', '')).strip().lower()[:120]
    pattern = '%' + query + '%'
    rows = []
    if status in ('all', 'active', 'disabled'):
        sql = '''SELECT u.id,u.email,u.first,u.last,u.phone,u.whatsapp,u.created,
          CASE WHEN d.owner IS NULL THEN 'active' ELSE 'disabled' END AS status
          FROM users u LEFT JOIN kchat_disabled_accounts d ON d.owner=u.id
          WHERE (lower(u.email) LIKE ? OR lower(u.first||' '||u.last) LIKE ?)'''
        params = [pattern, pattern]
        if status != 'all':
            sql += ' AND ' + ("d.owner IS NULL" if status == 'active' else "d.owner IS NOT NULL")
        sql += ' ORDER BY u.created DESC LIMIT ?'
        params.append(limit)
        rows.extend(dict(r) for r in c.execute(sql, params))
    if status in ('all', 'pending') and len(rows) < limit:
        remain = limit - len(rows)
        rows.extend(
            {**dict(r), 'id': None, 'status': 'pending' if r['expires'] > time.time() else 'pending_expired'}
            for r in c.execute(
                '''SELECT email,first,last,phone,whatsapp,expires FROM pending
              WHERE lower(email) LIKE ? OR lower(first||' '||last) LIKE ? ORDER BY expires DESC LIMIT ?''',
                (pattern, pattern, remain),
            )
        )
    return {'success': True, 'accounts': rows, 'count': len(rows), 'limit': limit}


def manage(args, native):
    admin = authorize(native)
    action = str(args.get('action', 'summary'))
    if action not in ('summary', 'list', 'validate', 'disable', 'enable', 'reset_password'):
        raise ValueError('Action administrateur inconnue.')
    init()
    if action in ('summary', 'list'):
        with account.db() as c:
            return _summary(c) if action == 'summary' else _listing(c, args)

    email = _email(args.get('email'))
    _confirm(args, email)
    if action == 'validate':
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE')
            pending = c.execute('SELECT * FROM pending WHERE lower(email)=?', (email,)).fetchone()
            if not pending:
                raise ValueError('Inscription en attente introuvable pour cette adresse.')
            if c.execute('SELECT 1 FROM users WHERE lower(email)=?', (email,)).fetchone():
                raise ValueError('Un compte actif utilise déjà cette adresse.')
            owner = secrets.token_hex(16)
            c.execute(
                'INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (
                    owner,
                    pending['email'],
                    pending['first'],
                    pending['last'],
                    pending['phone'],
                    pending['whatsapp'],
                    pending['password'],
                    time.time(),
                ),
            )
            c.execute('DELETE FROM pending WHERE email=?', (pending['email'],))
            _audit(c, admin['id'], 'validate', owner, email)
        email_state = 'sent'
        try:
            account.send_email(
                {'email': email},
                'Ton compte KChat est activé',
                'Bonjour '
                + pending['first']
                + ',\n\nTon compte KChat a été validé. Tu peux maintenant te connecter sur '
                'https://kchat.toure.pro/ avec ton adresse e-mail et le mot de passe choisis lors de ton inscription.\n\nKhassoum Corporation',
                None,
            )
        except Exception:
            email_state = 'uncertain'
        return {'success': True, 'action': 'validated', 'email': email, 'notification': email_state}

    with account.db() as c:
        target = _user(c, email)
    if action == 'disable':
        if target['id'] in _policy():
            raise ValueError('Le compte administrateur ne peut pas être désactivé ici.')
        reason = str(args.get('reason', '')).strip()[:500]
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE')
            changed = c.execute(
                'INSERT OR IGNORE INTO kchat_disabled_accounts VALUES (?,?,?,?)',
                (target['id'], admin['id'], reason, time.time()),
            ).rowcount
            c.execute('DELETE FROM logins WHERE owner=?', (target['id'],))
            c.execute('DELETE FROM resets WHERE owner=?', (target['id'],))
            c.execute('DELETE FROM phone_codes WHERE owner=?', (target['id'],))
            if changed:
                _audit(c, admin['id'], 'disable', target['id'], email, {'reason': reason})
        return {'success': True, 'action': 'disabled', 'email': email, 'changed': bool(changed)}

    if action == 'enable':
        with account.db() as c:
            c.execute('BEGIN IMMEDIATE')
            changed = c.execute('DELETE FROM kchat_disabled_accounts WHERE owner=?', (target['id'],)).rowcount
            if changed:
                _audit(c, admin['id'], 'enable', target['id'], email)
        return {
            'success': True,
            'action': 'enabled',
            'email': email,
            'changed': bool(changed),
            'instruction': 'Le compte peut se reconnecter ; les anciennes sessions restent révoquées.',
        }

    with account.db() as c:
        if c.execute('SELECT 1 FROM kchat_disabled_accounts WHERE owner=?', (target['id'],)).fetchone():
            raise ValueError('Réactive le compte avant d’envoyer une réinitialisation.')
        if (
            c.execute(
                "SELECT count(*) FROM kchat_admin_audit WHERE action='reset_password' AND target=? AND created>?",
                (target['id'], time.time() - 600),
            ).fetchone()[0]
            >= 3
        ):
            raise ValueError('Trop de réinitialisations récentes pour ce compte.')
    token = secrets.token_urlsafe(32)
    hashed = hashlib.sha256(token.encode()).hexdigest()
    with account.db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('DELETE FROM resets WHERE owner=? OR expires<?', (target['id'], time.time()))
        c.execute('INSERT INTO resets VALUES (?,?,?)', (hashed, target['id'], time.time() + 600))
    try:
        account.send_email(
            target,
            'Réinitialise ton mot de passe KChat',
            'Réinitialise ton mot de passe KChat\n\nhttps://kchat.toure.pro/#reset='
            + token
            + '\n\nCe lien est à usage unique et expire dans 10 minutes.\nSi tu n’as pas demandé cet email, ignore-le.\n\nKhassoum Corporation',
            None,
        )
    except Exception:
        with account.db() as c:
            c.execute('DELETE FROM resets WHERE token=?', (hashed,))
        raise ValueError('L’email n’a pas pu être envoyé ; aucun lien actif n’a été conservé.')
    with account.db() as c:
        _audit(c, admin['id'], 'reset_password', target['id'], email)
    return {'success': True, 'action': 'password_reset_sent', 'email': email, 'expires_in_minutes': 10}
