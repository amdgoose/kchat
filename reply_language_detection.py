"""Small CPU language detector for human requests; interface language is fallback."""

from functools import lru_cache
import re

NAMES = {
    'ENGLISH': 'anglais',
    'FRENCH': 'français',
    'SPANISH': 'espagnol',
    'GERMAN': 'allemand',
    'ITALIAN': 'italien',
    'PORTUGUESE': 'portugais',
    'DUTCH': 'néerlandais',
    'ARABIC': 'arabe',
    'CHINESE': 'chinois',
    'JAPANESE': 'japonais',
    'KOREAN': 'coréen',
    'RUSSIAN': 'russe',
    'UKRAINIAN': 'ukrainien',
    'POLISH': 'polonais',
    'TURKISH': 'turc',
    'HINDI': 'hindi',
}


@lru_cache(maxsize=1)
def detector():
    from lingua import Language, LanguageDetectorBuilder

    # The low-accuracy mode is intended for long texts. Its trigram-only
    # scores confidently misclassify short chat requests (e.g. English
    # "send the file to my WhatsApp" as German).
    return LanguageDetectorBuilder.from_languages(*(getattr(Language, name) for name in NAMES)).build()


@lru_cache(maxsize=512)
def detect(text):
    text = re.sub(
        r'```[\s\S]*?```|`[^`]*`|(?m:^\s*>.*$)|"[^"\n]*"|«[^»]*»|(?<!\w)\x27[^\x27\n]{2,}\x27(?!\w)', ' ', text or ''
    )
    text = re.sub(r'https?://\S+|\b\S+@\S+\b', ' ', text).split('\n\n', 1)[0].strip()
    from request_understanding import routing_text

    text = routing_text(text)
    # Channel and file-format names do not express the writer's language.
    text = re.sub(r'\b(?:whatsapp|telegram|pdf|docx|xlsx|pptx)\b', ' ', text, flags=re.I)
    short = text.casefold().strip(' .!?')
    for language, words in {
        'anglais': {'hello', 'hi', 'thanks', 'thank you'},
        'français': {'bonjour', 'salut', 'merci', 'oui'},
        'espagnol': {'hola', 'gracias'},
        'allemand': {'hallo', 'danke'},
    }.items():
        if short in words:
            return language
    if len(re.findall(r'[^\W\d_]', text)) < 10:
        return None
    try:
        values = detector().compute_language_confidence_values(text[:3000])
    except (ImportError, ValueError):
        return None
    # Full-model confidence is spread across 16 candidates for short texts.
    # Require both a useful top score and a clear margin; otherwise let the
    # caller use recent human messages instead of changing languages.
    if not values or values[0].value < 0.3:
        return None
    if len(values) > 1 and values[0].value - values[1].value < 0.15:
        return None
    return NAMES.get(values[0].language.name)
