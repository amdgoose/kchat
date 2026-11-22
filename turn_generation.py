"""Select a per-turn generation profile while retaining the conversation prefix."""
import re
import unicodedata

def explanation_only(text):
    value=unicodedata.normalize('NFKD',text or '').encode('ascii','ignore').decode().lower()
    question=bool(re.search(r'\b(?:why|pourquoi|explain|explique)\b',value))
    issue=bool(re.search(r"\b(?:refus\w*|declin\w*|cannot|can't|unable|interdi\w*|bloqu\w*)\b",value))
    new_action=bool(re.search(r'\b(?:and then|then|please|et|puis)\s+(?:create|generate|make|cree|genere|fais|refais)\b',value))
    return question and issue and not new_action


def profile(text,*,inline_source=False,greeting=False,document_formats=()):
    value=unicodedata.normalize('NFKD',text or '').encode('ascii','ignore').decode().lower()
    if explanation_only(text):
        return 'direct'
    if document_formats:
        return 'direct'
    if inline_source or re.search(r'\b(code|script|python|javascript|tetris|application|compiler|programm\w*|calcul\w*|fractal\w*|mandelbrot)\b',value):
        return 'precise'
    if greeting:
        return 'direct'
    # Delivery and its missing-detail questions are short decisions. Long
    # reasoning here can loop on "which file/recipient?" instead of asking.
    # This selects generation style only; turn_policy still authorizes sends.
    if re.search(r'\b(?:send|forward|envoi\w*|envoy\w*|renvoi\w*|renvoy\w*|transmet\w*|transfer\w*)\b',value):
        return 'direct'
    if re.search(r'\b(image|photo|video|portrait|casquette|chapeau|poeme|tradui\w*)\b',value):
        return 'direct'
    if re.search(r'\b(combien|liste|compte|nombre)\b.{0,45}\b(utilisateur\w*|inscrit\w*|compte\w*)\b',value):
        return 'direct'
    return None
