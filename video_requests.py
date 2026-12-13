"""Read explicit durations from human messages, never from quoted file contents."""

import re, unicodedata

SEGMENT_SECONDS = 7
MAX_SEGMENTS = 20
MAX_DURATION = SEGMENT_SECONDS * MAX_SEGMENTS
LONG_DURATIONS = tuple(range(14, MAX_DURATION + 1, SEGMENT_SECONDS))


def valid_duration(value, long=False):
    return type(value) is int and value in (LONG_DURATIONS if long else (7, *LONG_DURATIONS))


def file_budget(duration):
    if not valid_duration(duration):
        raise ValueError('Invalid video duration')
    # Same 7 Mbps FilmCraft export, including audio and VBR headroom.
    return max(60 * 1024 * 1024, min(160 * 1024 * 1024, int(duration * 1_100_000) + 8 * 1024 * 1024))


def generation_timeout(duration):
    return max(1800, (duration // 7) * 600)


def merge_timeout(duration):
    return max(240, duration * 8)


def speech_timeout(duration):
    return max(240, 120 + duration * 14)


def wants_silence(text):
    return bool(
        re.search(
            r'\b(?:sans\s+(?:son|audio)|vid[ée]o\s+muette|no\s+audio(?!\s+(?:cuts?|gaps?|restarts?|interruptions?))|without\s+(?:sound|audio)|silent\s+video|muted\s+video)\b',
            text,
            re.I,
        )
    )


def duration(text):
    value = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    matches = list(re.finditer(r'(?<![\w.])(\d{1,3})[\s-]*(?:secondes?|seconds?|secs?|s)\b', value))
    values = {int(m.group(1)) for m in matches}
    names = {
        'quatorze': 14,
        'fourteen': 14,
        'vingt et une': 21,
        'vingt-et-une': 21,
        'twenty-one': 21,
        'twenty one': 21,
        'vingt-huit': 28,
        'vingt huit': 28,
        'twenty-eight': 28,
        'twenty eight': 28,
        'cent quarante': 140,
        'one hundred forty': 140,
        'one hundred and forty': 140,
    }
    for name, number in names.items():
        if re.search(r'\b' + re.escape(name) + r'[\s-]+(?:secondes?|seconds?)\b', value):
            values.add(number)
    if 7 in values and len(values) == 2 and values.intersection(LONG_DURATIONS):
        internal = [m for m in matches if int(m.group(1)) == 7]

        def is_context(m):
            before = value[max(0, m.start() - 50) : m.start()]
            after = value[m.end() : m.end() + 25]
            return bool(
                re.search(
                    r'\b(?:raccord|troncons?|segments?|tranches?|cut|join|chunks?)\s*(?:a|de|des|at|of|every|chacun|each|:)?\s*$',
                    before,
                )
                or re.match(r'\s*(?:par|per|each)\s+(?:troncon|segment|chunk)', after)
            ) and not re.search(r'\b(?:ou|or|versus|vs)\s*$', before)

        if internal and all(is_context(m) for m in internal):
            values.remove(7)
    if len(values) > 1:
        raise ValueError(
            'Plusieurs durées sont indiquées : choisis une durée totale, multiple de 7 secondes, jusqu’à 140 secondes.'
        )
    if not values:
        return None
    result = values.pop()
    if not valid_duration(result):
        raise ValueError('Les durées disponibles sont les multiples de 7 secondes, de 7 à 140 secondes.')
    return result


def resolve(text, argument=None):
    explicit = duration(text)
    if argument is not None and not valid_duration(argument):
        raise ValueError('duration_seconds doit être un multiple de 7, entre 7 et 140.')
    return explicit or argument or 7
