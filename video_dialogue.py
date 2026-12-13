"""Small dialogue contract shared by the CPU verifier and sequence worker."""

import re, unicodedata

LANGUAGES = set(
    'en zh de es ru ko fr ja pt tr pl ca nl ar sv it id hi fi vi he uk el ms cs ro da hu ta no th ur hr bg lt la mi ml cy sk te fa lv bn sr az sl kn et mk br eu is hy ne mn bs kk sq sw gl mr pa si km sn yo so af oc ka be tg sd gu am yi lo uz fo ht ps tk nn mt sa lb my bo tl mg as tt haw ln ha ba jw su yue'.split()
)


def requested_script(text):
    marker = r'\b(?:mot\s+pour\s+mot|verbatim|says?\s+exactly)\s*[:：]?\s*'
    for quoted in (r'«([^»]+)»', r'"([^"\n]+)"'):
        match = re.search(marker + quoted, text or '', re.I)
        if match:
            return match.group(1).strip()
    return ''


def validate(text, language='fr'):
    if not isinstance(text, str) or not 3 <= len(text.strip()) <= 12000:
        raise ValueError('dialogue_text doit contenir le texte complet à prononcer, de 3 à 12000 caractères.')
    if language not in LANGUAGES:
        raise ValueError('Langue de dialogue non prise en charge.')
    return text.strip()


def tokens(text):
    value = unicodedata.normalize('NFC', text).casefold()
    return re.findall(r'[^\W_]+', value)


def compare(expected, actual):
    # Keep diacritics: façon/facon can have different pronunciations. The
    # separate G2P check handles genuine homophones without fuzzy matching.
    left, right = tokens(expected), tokens(actual)
    return {'ok': bool(left) and left == right, 'expected_words': left, 'heard_words': right}


def split_script(text, count, supplied=None):
    if supplied:
        parts = []
        for item in supplied:
            quotes = re.findall(r'"([^"\n]+)"|«([^»]+)»', item)
            parts.append(' '.join(a or b for a, b in quotes))
        if len(parts) == count and compare(text, ' '.join(parts))['ok']:
            return parts
    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    if len(paragraphs) == count:
        return paragraphs
    words = text.split()
    if len(words) < count:
        raise ValueError('Provide enough dialogue for each segment')
    parts = []
    start = 0
    for i in range(count - 1):
        target = start + round((len(words) - start) / (count - i))
        low = max(start + 1, target - 4)
        high = min(len(words) - (count - i - 1), target + 4)
        boundaries = [j for j in range(low, high + 1) if re.search(r'[.!?;:]$', words[j - 1])]
        end = min(boundaries, key=lambda j: abs(j - target)) if boundaries else target
        parts.append(' '.join(words[start:end]))
        start = end
    return parts + [' '.join(words[start:])]


def continuation_prompt(visual, line, language, context=None):
    name = {'fr': 'French', 'en': 'English'}.get(language, language)
    if context is None:
        timeline = 'This is the first seven-second shot. Speak the complete line below in the seven seconds, finishing each word clearly before the clip ends.'
    else:
        timeline = (
            'This is the continuation of the supplied video, not a new introduction. Continue from its final pose, framing, camera trajectory and ongoing gesture. Do not replay the opening movement or reset the camera to its initial framing. TIMELINE: The first 1.041667 seconds are existing preserved audiovisual context, NOT new dialogue. They contain the tail of the previous speech: "'
            + context
            + '". Start the NEW dialogue only AFTER 1.041667 seconds. Never put its first words inside the preserved interval. Do not repeat the context or blend its ending with the new line. Finish the complete final word before 7.7 seconds of this 8.041667-second source.'
        )
    return (
        visual
        + ' Keep the exact same speaker, face, voice, pitch and recording tone. Speak slightly more slowly: calm conversational pace, about 150 to 170 words per minute, with short natural pauses at punctuation. Never rush or accelerate the final words. '
        + timeline
        + ' Say every word of this NEW '
        + name
        + ' dialogue, preserving pronunciation and accents: "'
        + line
        + '". Clearly audible native speech; relaxed continuous delivery; mouth movements precisely follow the generated audio. No skipped, repeated or truncated words. No music, subtitles or camera cut.'
    )


def admitted_plan(text, language, count, supplied=None, saved=None):
    if saved is not None:
        parts = saved.get('parts')
        if (
            saved.get('text') != text
            or saved.get('language') != language
            or not isinstance(parts, list)
            or len(parts) != count
            or any(not isinstance(p, str) for p in parts)
            or not compare(text, ' '.join(parts))['ok']
        ):
            raise ValueError('Saved dialogue plan changed or is invalid')
        return saved
    return {'text': text, 'language': language, 'parts': split_script(text, count, supplied)}
