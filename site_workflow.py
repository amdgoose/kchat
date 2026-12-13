"""Owner-scoped site diagnostics and a bounded repair budget for one chat turn."""

import hashlib, json, re, time
from pathlib import Path
from urllib.parse import urlsplit, unquote
import account_tools as account


def init():
    with account.db() as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS site_runtime_reports(
        id INTEGER PRIMARY KEY,owner TEXT NOT NULL,session TEXT NOT NULL,turn_id INTEGER NOT NULL,
        path TEXT NOT NULL,sha256 TEXT NOT NULL,result TEXT NOT NULL,created REAL NOT NULL);
        CREATE TRIGGER IF NOT EXISTS site_report_owner_cleanup AFTER DELETE ON users
        BEGIN DELETE FROM site_runtime_reports WHERE owner=OLD.id; END;
        CREATE TRIGGER IF NOT EXISTS site_report_session_cleanup AFTER DELETE ON sessions
        BEGIN DELETE FROM site_runtime_reports WHERE session=OLD.id; END;''')


def record(native, path, result):
    u = account.identity(native)
    path = account.site_path(path)
    init()
    with account.db() as db:
        slug = db.execute('SELECT slug FROM account_sites WHERE owner=?', (u['id'],)).fetchone()
        if not slug or not db.execute('SELECT 1 FROM site_files WHERE owner=? AND path=?', (u['id'], path)).fetchone():
            return
        root = (account.SITES / slug[0]).resolve()
        file = (root / path).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            return
        turn = (
            db.execute("SELECT max(id) FROM messages WHERE session=? AND role='user'", (u['session'],)).fetchone()[0]
            or 0
        )
        db.execute(
            'INSERT INTO site_runtime_reports(owner,session,turn_id,path,sha256,result,created) VALUES (?,?,?,?,?,?,?)',
            (
                u['id'],
                u['session'],
                turn,
                path,
                hashlib.sha256(file.read_bytes()).hexdigest(),
                json.dumps(result, ensure_ascii=False),
                time.time(),
            ),
        )
        db.execute(
            'DELETE FROM site_runtime_reports WHERE owner=? AND id NOT IN (SELECT id FROM site_runtime_reports WHERE owner=? ORDER BY id DESC LIMIT 500)',
            (u['id'], u['id']),
        )


def reports(owner, sid, since):
    init()
    with account.db() as db:
        rows = db.execute(
            'SELECT * FROM site_runtime_reports WHERE owner=? AND session=? AND created>=? ORDER BY id',
            (owner, sid, since),
        ).fetchall()
    return [{**dict(row), 'result': json.loads(row['result'])} for row in rows]


def exhausted(owner, sid, since, steps=0):
    failed = [r for r in reports(owner, sid, since) if r['result'].get('runtime_ok') is False]
    if len({(r['path'], r['sha256']) for r in failed}) >= 3:
        return {**failed[-1], 'limit_reason': 'versions'}
    if failed and steps >= 18:
        return {**failed[-1], 'limit_reason': 'steps'}
    return None


def failure(row, limited=False):
    result = row['result']
    errors = result.get('page_errors') or [result.get('error') or 'Contrôle non concluant.']
    prefix = (
        (
            'J’ai arrêté les réécritures après trois versions en échec. '
            if row.get('limit_reason') != 'steps'
            else 'J’ai arrêté la tentative après 18 actions sans résultat validé. '
        )
        if limited
        else ''
    )
    return (
        prefix
        + 'La page est publiée, mais le jeu ne passe pas le contrôle navigateur.\n\nErreur observée : '
        + str(errors[0])[:400]
        + '\n\n'
        + result.get('url', '')
        + '\n\nJe ne le considère pas comme jouable tant que cette erreur n’est pas corrigée.'
    )


def reconcile(owner, sid, since, text):
    rows = reports(owner, sid, since)
    if rows and rows[-1]['result'].get('runtime_ok') is False:
        return failure(rows[-1])
    return text


def context(owner, sid, text):
    value = text.lower()
    explicit = bool(re.search(r'(?:publie|publication|page web|site web|url|lien|navigateur)', value))
    if not explicit:
        return ''
    with account.db() as db:
        row = db.execute('SELECT slug FROM account_sites WHERE owner=?', (owner,)).fetchone()
    return (
        '\n\n[PARCOURS DE PUBLICATION ET DE CORRECTION DU SITE]\n'
        'Pour le jeu/site demandé, réutilise le même chemin de publication. Commence par khassoum_site action=check path=CHEMIN click=["#id-du-bouton"]. '
        'Pour corriger, kchat_workspace action=import file="site:CHEMIN" path="/workspace/CHEMIN" importe une copie exacte du fichier publié de ce compte sans retaper son contenu. Puis lis ce fichier avec read_file et corrige la cause précise avec patch. Exemple : file="site:tetris/index.html", path="/workspace/tetris/index.html". Évite de réécrire tout le jeu. '
        'Après patch, appelle kchat_workspace action=export path="/workspace/CHEMIN". Copie son attachment_id réel dans khassoum_site action=publish files=[{path:CHEMIN,file_id:ATTACHMENT_ID_RÉEL}]. Un chemin local comme tetris/index.html n’est JAMAIS un file_id. Ne recopie pas tout le HTML en content : exporte le fichier corrigé. '
        'Les chemins sont relatifs à la racine de ton site : tetris/index.html, sans /sites/ et sans le nom du compte. Après publication, utilise khassoum_site action=check path=CHEMIN click=["SÉLECTEUR_EXACT_RETOURNÉ_DANS_buttons"] pour tester le démarrage dans un vrai navigateur avec la politique du site. Ne devine pas un id playBtn : buttons contient les sélecteurs réels. Lis page_errors ET page_error_details.stack : ils indiquent la ligne et la fonction en faute. '
        'Le proxy de kchat_browser ne permet pas cette navigation vers le serveur lui-même. En cas de ERR_TUNNEL_CONNECTION_FAILED sur ton propre site, utilise action=check ; ne réécris pas le jeu pour cette erreur réseau. '
        'N’exécute pas le JavaScript DOM avec node eval : document n’existe pas dans Node. node --check vérifie uniquement la syntaxe. '
        'Vérifie le bouton Jouer, les commandes, la chute et la pièce suivante avant de promettre que le jeu fonctionne. success=false impose de corriger ; un ancien lien n’est pas la preuve d’une nouvelle publication. Trois versions en échec ou 18 actions sans résultat validé interrompent la tentative de ce tour. '
        + ('Site privé du compte : https://khassoum.toure.pro/sites/' + row[0] + '/. ' if row else '')
        + '\n'
    )


def browser_hint(u, url):
    if not isinstance(url, str):
        return None
    parsed = urlsplit(url)
    if parsed.hostname == 'kchat.toure.pro' and parsed.path.startswith('/api/files/'):
        return {
            'error': 'Une pièce jointe KChat privée se lit avec kchat_workspace action=import file=IDENTIFIANT, pas via une navigation HTTP sans session.'
        }
    if parsed.hostname != 'khassoum.toure.pro':
        return None
    with account.db() as db:
        row = db.execute('SELECT slug FROM account_sites WHERE owner=?', (u['id'],)).fetchone()
    if row and unquote(parsed.path).startswith('/sites/' + row[0] + '/'):
        path = unquote(parsed.path)[len('/sites/' + row[0] + '/') :]
        if not path or path.endswith('/'):
            path += 'index.html'
        return {
            'error': 'Le navigateur réseau ne joint pas ce serveur. Contrôle la page publiée avec khassoum_site action=check ; ne change pas le code pour une erreur de proxy.',
            'use_tool': 'khassoum_site',
            'arguments': {'action': 'check', 'path': path},
            'source_tool': {'action': 'read', 'path': path},
        }
    return None


def relative_path(u, value):
    value = str(value)
    with account.db() as db:
        row = db.execute('SELECT slug FROM account_sites WHERE owner=?', (u['id'],)).fetchone()
    slug = row[0] if row else None
    if value.startswith('https://'):
        url = urlsplit(value)
        if url.hostname != 'khassoum.toure.pro' or not slug or not unquote(url.path).startswith('/sites/' + slug + '/'):
            raise ValueError('URL de site non autorisée pour ce compte.')
        value = unquote(url.path)[len('/sites/' + slug + '/') :]
    elif slug:
        for prefix in ('/sites/' + slug + '/', slug + '/'):
            if value.startswith(prefix):
                value = value[len(prefix) :]
                break
    return account.site_path(value or 'index.html')


def published_source(u, reference):
    if not isinstance(reference, str) or not reference.startswith('site:'):
        raise ValueError('Référence de site attendue.')
    path = relative_path(u, reference[5:])
    with account.db() as db:
        slug = db.execute('SELECT slug FROM account_sites WHERE owner=?', (u['id'],)).fetchone()
        owned = db.execute('SELECT 1 FROM site_files WHERE owner=? AND path=?', (u['id'], path)).fetchone()
    if not slug or not owned:
        raise ValueError('Source publiée introuvable dans ce compte.')
    root = (account.SITES / slug[0]).resolve()
    source = root / path
    if not source.resolve().is_relative_to(root) or source.is_symlink() or not source.is_file():
        raise ValueError('Source publiée introuvable dans ce compte.')
    return {'id': reference, 'path': source, 'name': Path(path).name}
