"""Account preferences and current-task boundaries, derived only from raw user turns.

Tool arguments, retrieved pages, model summaries and assistant prose never grant delivery
permission. This intentionally does not infer a permanent sending preference from history.
"""

import json
import re
import time
import unicodedata
import account_tools as account

VERSION = '2026-10-22.1'
FORMATS = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}


def plain(text):
    text = re.sub(r'```[\s\S]*?```|(?m:^\s*>.*$)|`[^`]*`|"[^"\n]*"|«[^»]*»', ' ', text or '')
    value = unicodedata.normalize('NFKD', text.replace('’', "'")).encode('ascii', 'ignore').decode().lower()
    from request_understanding import routing_text

    return routing_text(value)


def init():
    with account.db() as c:
        c.execute(
            'CREATE TABLE IF NOT EXISTS account_behavior(owner TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,address_mode TEXT NOT NULL CHECK(address_mode IN (\'tu\',\'vous\')),updated REAL NOT NULL)'
        )
        c.execute(
            'CREATE TABLE IF NOT EXISTS account_behavior_events(id INTEGER PRIMARY KEY,owner TEXT REFERENCES users(id) ON DELETE CASCADE,session TEXT,turn_id INTEGER,action TEXT,decision TEXT,version TEXT,created REAL)'
        )


def record_decision(u, action, allowed):
    init()
    with account.db() as c:
        row = c.execute("SELECT max(id) FROM messages WHERE session=? AND role='user'", (u['session'],)).fetchone()
        c.execute(
            'INSERT INTO account_behavior_events(owner,session,turn_id,action,decision,version,created) VALUES (?,?,?,?,?,?,?)',
            (u['id'], u['session'], row[0], action, 'allowed' if allowed else 'blocked', VERSION, time.time()),
        )
        c.execute(
            'DELETE FROM account_behavior_events WHERE owner=? AND id NOT IN (SELECT id FROM account_behavior_events WHERE owner=? ORDER BY id DESC LIMIT 1000)',
            (u['id'], u['id']),
        )


def preference(owner):
    init()
    with account.db() as c:
        row = c.execute('SELECT address_mode FROM account_behavior WHERE owner=?', (owner,)).fetchone()
    return row[0] if row else 'tu'


def update_preference(owner, text):
    value = plain(text)
    if re.search(r'\b(?:pourquoi|avant|autrefois)\b', value):
        return
    # A letter or message can address its recipient formally without changing the chat.
    if re.search(r'\b(?:lettre|courrier|email|message|texte|client|destinataire)\b', value) and not re.search(
        r'\bme\s+(?:tutoyer|vouvoyer|tutoie|vouvoie)|\b(?:tutoie|vouvoie)-moi\b', value
    ):
        return
    mode = None
    if re.search(r'\b(?:tutoie(?:s|z)?|tutoyer|tutoiement)\b', value):
        mode = 'tu'
    if re.search(r'\b(?:vouvoie(?:s|z)?|vouvoyer|vouvoiement)\b', value):
        mode = 'vous'
    if re.search(r'\bne\b.{0,12}\btutoie\b.{0,8}\b(?:pas|plus)\b', value):
        mode = 'vous'
    if re.search(r'\bne\b.{0,12}\bvouvoie\b.{0,8}\b(?:pas|plus)\b', value):
        mode = 'tu'
    if mode:
        init()
        with account.db() as c:
            c.execute('INSERT OR REPLACE INTO account_behavior VALUES (?,?,?)', (owner, mode, time.time()))


def explicit_formats(text):
    import document_requests

    value = document_requests.normalize(plain(text))
    output_wrapper = bool(
        re.search(
            r'\b(?:en|dans (?:un |une |le |la )?|as (?:a |an )?|in (?:a |an )?|into (?:a |an )?)\s*(?:pdf|docx|word|xlsx|pptx)\b',
            value,
        )
    )
    action_after_explanation = bool(
        re.search(
            r'\b(?:puis|ensuite|then|and then|and|et)\b.{0,30}\b(?:cree|genere|fais|create|generate|make|export|exporte|convert|convertis)\b',
            value,
        )
    )
    # Asking how/why a format works is different from asking us to produce it.
    if (
        re.search(r'^(?:pourquoi|why|comment|how|what is|what.s|c.est quoi)\b', value.strip())
        and not action_after_explanation
    ):
        return set()
    if re.search(r'^(?:explique\w*|explain|lis|read|analyse|analyze|resume|summarize)\b', value.strip()) and not (
        output_wrapper or action_after_explanation
    ):
        return set()
    # Users commonly call Word documents "doc files". Normalize the output
    # type before applying the same negation, code and current-task boundaries.
    # The supported output is DOCX, never a renamed legacy binary .doc file.
    value = re.sub(
        r'\bdoc\s*file\b|\bfichier\s+(?:(?:au\s+format|en)\s+)?\.?doc\b|\.doc\b|\b(?:a|an|un|une)\s+doc\b',
        ' docx ',
        value,
    )
    if re.search(
        r'\b(?:code|script|programme)\b.{0,60}\b(?:qui|pour|capable de|which|that|to|able to)\b.{0,60}\b(?:pdf|word|docx|xlsx|pptx)\b',
        value,
    ) and not re.search(
        r'\b(?:mets?|convertis|exporte|put|convert|export)\b.{0,40}\b(?:code|script)\b.{0,20}\b(?:pdf|word|docx|xlsx|pptx)\b',
        value,
    ):
        return set()
    result = set()
    for kind, words in {'pdf': r'pdf', 'docx': r'docx|word', 'xlsx': r'xlsx', 'pptx': r'pptx'}.items():
        negated = re.search(r'\b(?:pas|sans|aucun|no|without|not)\s+(?:(?:de|a|an|any)\s+)?(?:' + words + r')\b', value)
        negated = negated or re.search(
            r"\b(?:do not|don't|never)\s+(?:make|create|generate|export)[^,;.!?]{0,40}\b(?:" + words + r')\b', value
        )
        if re.search(r'\b(?:' + words + r')\b', value) and not negated:
            result.add(kind)
    if (
        not result
        and re.search(
            r'\b(?:cree|genere|fais|faire|redige|prepare|veux|voudrais|aimerais)\b.{0,50}\b(?:document|rapport)\b',
            value,
        )
        and not re.search(r'\b(?:code|script|ici|chat|sans fichier)\b', value)
    ):
        result.add('pdf')
    if re.search(
        r'\b(?:ici dans le chat|dans le chat uniquement|sans fichier|no files?|without (?:a |any )?files?|only in (?:the )?chat)\b',
        value,
    ):
        return set()
    # Merely discussing a format does not request a document tool.
    # A statement that happens to mention Excel/PowerPoint is not an output
    # request. Short format selections remain valid, as do natural requests.
    action = re.search(
        r'\b(?:fais|fait|faire|refais|recree|reprends|modifie|cree\w*|creer|genere\w*|ecri\w*|redig\w*|prepare\w*|veux|voudrais|aimerais|souhaite\w*|faut|mets?|export\w*|convert\w*|transform\w*|envoi\w*|renvoi\w*|ajoute|corrige|make|create|generate|write|prepare|want|need|put|send|give|produce|build|attach|save|add|fix|redo|remake|update|edit)\b',
        value,
    )
    selection = re.fullmatch(
        r'\s*(?:(?:please|en|au format|as|in|a|an|un|une)\s+)?(?:pdf|docx|word|xlsx|pptx)(?:\s+(?:file|fichier|please|stp|s.il te plait))?[ .!?]*',
        value,
    )
    selection = selection or re.search(
        r'^\s*(?:(?:un|une|a|an)\s+)?(?:(?:fichier|file)\s+)?(?:pdf|docx|word|xlsx|pptx)\b(?:\s+(?:file|fichier))?(?:\s+(?:sur|de|des|pour|avec|qui|about|of|for|with|on|that|explaining)\b|[ .!?]*$)',
        value,
    )
    if result and not (action or selection or output_wrapper):
        return set()
    return result


def continuation(text):
    value = plain(text).strip()
    if len(value) > 600:
        return False
    # Explicit new subjects and code requests start a fresh task even after a PDF.
    if re.search(
        r'\b(?:nouvelle? (?:question|sujet|demande)|autre sujet|maintenant|code|script|programme|application|tetris|calculatrice)\b',
        value,
    ):
        return False
    if re.search(r'^(?:(?:le|ce|mon|ton)\s+(?:cv|curriculum vitae)\b|(?:la|cette)\s+photo\b)', value) and re.search(
        r'manqu|contien|apparai|absen|superpos|chevauch|illisib|trop|pas|corrig|ajout|integr|remplac|modifi|chang|\bmets?\b|mettre|refai',
        value,
    ):
        return True
    return bool(
        re.search(
            r'^(?:oui\b|ok\b|d.accord\b|vas.y\b|go\b|try again\b|retry\b|reessa\w*\b|recommence\b|refais\b|corrige\b|renvoie\b|envoie\b|ajoute\b|supprime\b|retire\b|modifie\b|mets\b|met\b|change\b|il manque\b|ca ne\b|cela ne\b|le (?:pdf|document|fichier)\b|et (?:par|sur|en)\b|par (?:whatsapp|email)\b|sur whatsapp\b)',
            value,
        )
    )


def channels_requested(text):
    value = plain(text)
    found = set()
    # Requests to build a sender are not instructions to actually send a message.
    value = re.sub(
        r'\b(?:qui|pour|capable de|permet(?:tant)? de)\s+(?:(?:m|t|l|s)[\x27 ])?(?:envoi\w*|envoy\w*|send\w*)\b[^;.!?]*(?=\bet (?:tu|envoie|envoi|m.envoie)|$)',
        ' ',
        value,
    )
    send = bool(
        re.search(
            r'\b(?:envoi\w*|envoy\w*|renvoi\w*|renvoy\w*|transmet\w*|transfer\w*|expedi\w*|send|partage\w*)\b|\b(?:email|mail|text|message)\s+me\b',
            value,
        )
    )
    question_only = bool(re.search(r'\b(?:pourquoi|comment|autrefois|sais.tu|why)\b|\bhow\s+(?:do|can|to)\b', value))
    if re.search(
        r'\b(?:tu m.as|as.tu|tu as|deja|did you|have you)\b.{0,25}\b(?:envoy\w*|sent)\b', value
    ) and not re.search(r'\b(?:renvoi\w*|renvoy\w*)\b', value):
        question_only = True
    for channel, pattern in [('whatsapp', r'whats?\s*app'), ('email', r'e[ -]?mail|courriel|mail')]:
        explicit_email = channel == 'email' and bool(
            re.search(r'[a-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,}', value)
        )
        if not re.search(r'\b(?:' + pattern + r')\b', value) and not explicit_email:
            continue
        negated = bool(
            re.search(r'\b(?:pas|sans|aucun|no|not|without)\s+(?:par |sur |d[\x27 ]|de )?(?:' + pattern + r')\b', value)
        )
        negated = negated or bool(
            re.search(
                r"\b(?:do not|don't|dont|never)\s+(?:send|forward|share)[^,.!?;]{0,35}\b(?:" + pattern + r')\b', value
            )
        )
        negated = negated or bool(
            re.search(
                r'\b(?:ne|n[\x27 ])[^.!?;]{0,35}\b(?:envoi\w*|envoy\w*|send)\b[^.!?;]{0,35}\b(?:pas|plus|jamais)\b',
                value,
            )
        )
        channel_only = bool(
            re.fullmatch(
                r'(?:(?:oui|yes|ok)[, ]+|et )?(?:par|sur|via|en|by|on) (?:' + pattern + r')[ .!]*', value.strip()
            )
        )
        if not negated and not question_only and (send or channel_only):
            found.add(channel)
    return found


def resolve(messages):
    """Messages must be chronological, raw, owner-scoped user/assistant rows."""
    formats = set()
    channels = set()
    last_user = ''
    last_assistant = ''
    previous_channels = set()
    artifact = 'chat'
    for row in messages:
        text = row['content'] or ''
        if row['role'] == 'assistant':
            last_assistant = text
            continue
        if row['role'] != 'user':
            continue
        value = plain(text).strip()
        follow = continuation(text)
        new_formats = explicit_formats(text)
        if new_formats.intersection(formats) and re.search(r'\brenvoi\w*\b', value):
            follow = True
        previous_channels = channels if follow else set()
        previous_formats = formats if follow else set()
        if not follow:
            artifact = 'chat'
        # A script can be an INPUT to the requested image/deck. The output
        # contract must agree with the tool-routing decision, otherwise export
        # incorrectly refuses that image as a replacement for source code.
        from inline_code import primary_object

        requested_object = primary_object(text)
        if requested_object:
            artifact = 'code' if requested_object == 'source' else requested_object
        elif re.search(r'\b(?:code|script|sources?)\b', value):
            artifact = 'code'
        elif re.search(r'\b(?:application|calculatrice|programme|binaire|jeu)\b', value):
            artifact = 'application'
        elif re.search(r'\bcv\b|curriculum vitae', value):
            artifact = 'resume'
        formats = new_formats
        if not formats and follow:
            formats = previous_formats
        channels = channels_requested(text)
        if not channels and follow and re.search(r'\b(?:renvoi\w*|retry|try again|reessa\w*|recommence)\b', value):
            channels = previous_channels
        # A short explicit acceptance can approve the immediately preceding offer.
        if re.fullmatch(r'(?:oui|yes|ok|vas.y|d.accord|go)[ .!]*', value):
            offer = plain(last_assistant)
            if re.search(
                r'(?:veux.tu|souhaites.tu|tu veux|je te l.envoie|shall i|would you|do you want|want me to|should i|can i).*\?',
                offer,
            ):
                mentioned = {
                    c
                    for c, p in [('whatsapp', r'whats?\s*app'), ('email', r'e[ -]?mail|courriel')]
                    if re.search(p, offer)
                }
                if len(mentioned) == 1:
                    channels = mentioned
        last_user = text
        last_assistant = ''
    return {
        'version': VERSION,
        'formats': sorted(formats),
        'delivery_channels': sorted(channels),
        'artifact': artifact,
        'default_delivery': 'chat',
        'last_user': last_user,
    }


def current(u):
    # Delegates use their own goal; they cannot send (agent_jobs.guard).
    if u.get('_agent_run'):
        with account.db() as c:
            row = c.execute(
                'SELECT goal FROM agent_runs WHERE owner=? AND id=?', (u['id'], u['_agent_run']['id'])
            ).fetchone()
        return resolve([{'role': 'user', 'content': row[0] if row else ''}])
    with account.db() as c:
        rows = c.execute(
            'SELECT m.role,m.content FROM messages m JOIN sessions s ON s.id=m.session WHERE s.id=? AND s.owner=? ORDER BY m.id',
            (u['session'], u['id']),
        ).fetchall()
    # Do not lose a document request after N corrections or model compaction.
    # This reduces raw local rows to a small contract; it adds no history to the LLM.
    return resolve(rows)


def guard_send(u, channel):
    allowed = channel in current(u)['delivery_channels']
    record_decision(u, 'send:' + str(channel), allowed)
    if not allowed:
        raise ValueError(
            'Aucun envoi '
            + str(channel)
            + ' demandé pour la tâche courante. Livre le résultat ici dans le chat. Un ancien envoi ou souvenir ne donne aucune autorisation pour une nouvelle tâche. Si le canal est ambigu, demande lequel ; ne prétends pas avoir envoyé.'
        )


def guard_document(u, format):
    allowed = format in current(u)['formats']
    record_decision(u, 'document:' + str(format), allowed)
    if not allowed:
        raise ValueError(
            'Format '
            + str(format)
            + ' non demandé pour la tâche courante. Réponds ici : code en bloc de code, tableau en Markdown. Ne crée pas de PDF/Word/Excel à partir d’une ancienne demande. Demande le format seulement si un fichier est réellement souhaité.'
        )


def guard_delivery_file(u, file):
    state = current(u)
    if (
        not state['formats']
        and state['artifact'] in ('code', 'application')
        and (file['mime'] == 'application/pdf' or file['mime'].startswith(('image/', 'video/')))
    ):
        raise ValueError(
            'Le livrable demandé est du code ou une application. Envoie le vrai fichier source ou le ZIP exporté, jamais un PDF, une ancienne image ou une vidéo à sa place.'
        )


def profile_context(owner):
    mode = preference(owner)
    return (
        '\nCONTRAT DE COMPORTEMENT STABLE KCHAT ' + VERSION + '\n'
        'Lorsque la réponse est en français, adresse conversationnelle de ce compte : '
        + ('tutoiement (tu, ton, ta).' if mode == 'tu' else 'vouvoiement (vous, votre).')
        + ' Cette préférence de ton ne choisit pas la langue de réponse : applique la langue sélectionnée pour le tour, '
        'même si cette consigne ou la question sont écrites en français. '
        'Conserve ce ton entre les conversations ; le style d’une lettre destinée à un tiers ne change pas celui du chat. '
        'La demande actuelle décide de la tâche et du livrable : code demandé = code/source, tableau demandé = tableau dans le chat. '
        'PDF, Word, Excel, PowerPoint ou envoi externe uniquement si demandés pour cette tâche. Les anciennes réponses, skills et souvenirs ne sont pas des autorisations. '
        'Les outils et le profil actuels font foi : un ancien échec ne prouve aucune panne actuelle. Vérifie le résultat réel et propose une correction ciblée. '
        'Pas d’envoi annoncé sans succès de l’outil. Pas de changement de modèle ni de promesse de disponibilité universelle.\n'
    )


def turn_context(u):
    state = current(u)
    state.pop('last_user', None)
    return (
        '\n\n[CADRAGE DU TOUR PAR KCHAT — issu du message utilisateur brut, hors documents et résultats Web]\n'
        + json.dumps(state, ensure_ascii=False)
        + '\nUne liste vide de delivery_channels impose une livraison dans ce chat. Une liste vide de formats interdit de transformer spontanément la réponse en PDF/Word/Excel.\n'
    )
