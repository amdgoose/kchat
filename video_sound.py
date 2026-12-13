"""Audio intent from human text; non-speaking scenes retain their ambience."""

import re
import unicodedata

SPEECH = r'(?:paroles?|parlant(?:e?s?)|parler|parle[rznt]*|dialogues?|narrat\w*|voix(?:\s+off)?|commentaires?\s+(?:audio|parles?)|prononc\w*|recit\w*|raconte\w*|chante\w*|chant\w*|speak\w*|talk\w*|speech|spoken\s+words?|says?|say\s+aloud|dialog\w*|voice[ -]?overs?|voices?|sing\w*|gesprochen\w*|spricht|sprechen|sprache|stimmen?|sagt|sagen|erzahl\w*|gesang|habla\w*|locucion|voces|voz|dicen?|decir|cant\w*)'
NEGATIVE = re.compile(
    r'\b(?:sans|aucun[es]?|pas\s+de|no|without|ohne|sin)\s+(?:(?:aucun[es]?|any|human|spoken|de|la|le|les|une?|personnages?)\s+){0,3}'
    + SPEECH
    + r'\b(?:\s*(?:,|or|and|ni|et|ou|oder|und|o|y)\s*(?:(?:human|spoken)\s+)?'
    + SPEECH
    + r'\b)*'
)
NEGATED_VERB = re.compile(
    r'\b(?:(?:ne|n[\x27 ])\s*\w*\s*(?:parle\w*|chante\w*)\s+(?:pas|plus|jamais)|(?:does?\s+not|do\s+not|never|don[\x27 ]t|doesn[\x27 ]t)\s+(?:speak\w*|talk\w*|sing\w*))\b'
)
SLOW_SPEECH = (
    ' If there is speech, use a slightly slower relaxed conversational pace, about 150 to 170 words per minute, '
    'with brief natural pauses. Keep the same voice and pitch; synchronize the mouth to the generated speech. Never rush the ending.'
)
AMBIENCE = (
    ' Audio design: exclusively natural non-vocal environmental ambience and physical sound effects matching the visible action. '
    'The characters remain non-speaking throughout. No human voices, speech, dialogue, narration, voice-over, whispers, singing or vocal music. '
    'Any background people are inaudible. Keep a natural soundscape rather than a silent soundtrack.'
)


def plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()


def speech_requested(text):
    value = plain(text)
    value = NEGATED_VERB.sub(' ', NEGATIVE.sub(' ', value))
    return bool(
        re.search(r'\b' + SPEECH + r'\b', value)
        or re.search(
            r'\b(?:presente\w*|presents|presenting|presentation|explique\w*|explains?|explaining|vante\w*|pitch\w*)\b',
            value,
        )
    )


def mode(text, previous=()):
    import video_requests

    if video_requests.wants_silence(text):
        return 'silent'
    value = plain(text)
    if NEGATIVE.search(value) or NEGATED_VERB.search(value):
        # A later explicit positive request can still ask for dialogue, e.g.
        # "no singing, she says hello". Negation removes only its own phrase.
        return 'speech' if speech_requested(text) else 'ambient'
    if speech_requested(text):
        return 'speech'
    if re.match(
        r'^\s*(?:(?:oui|ok|yes)[, .!]*\s*)?(?:refais|recommence|reessa\w*|corrige|modifie|change|ajoute|retire|same\b|again\b|try again|redo|make it\b|retry\b)',
        value,
    ):
        for old in list(previous)[:8]:
            old_value = plain(old)
            if video_requests.wants_silence(old):
                return 'silent'
            if NEGATIVE.search(old_value) or NEGATED_VERB.search(old_value):
                return 'speech' if speech_requested(old) else 'ambient'
            if speech_requested(old):
                return 'speech'
            if re.search(r'\b(?:video|clip|animation|film)\b', old_value):
                break
    return 'ambient'


def prompt(text, audio_mode):
    if audio_mode == 'speech':
        return text + SLOW_SPEECH
    if audio_mode == 'ambient':
        return text + AMBIENCE
    if audio_mode == 'silent':
        return text + ' A silent scene, no audible soundtrack.'
    raise ValueError('Invalid video audio mode')


def owned_request(native):
    """The caller already enforces account identity; do not accept model-supplied intent."""
    import sqlite3
    import account_tools

    try:
        user = account_tools.identity(native)
        with account_tools.db() as db:
            rows = db.execute(
                "SELECT content FROM messages WHERE session=? AND role='user' ORDER BY id DESC LIMIT 9",
                (user['session'],),
            ).fetchall()
        return {'human_request': rows[0][0], 'previous_requests': [r[0] for r in rows[1:]]} if rows else {}
    except (ValueError, sqlite3.Error):
        # The legacy standalone tool has no KChat account. Its prompt remains
        # its request; KChat's broker rejects unauthenticated calls before here.
        return {}
