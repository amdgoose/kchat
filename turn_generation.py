"""Select a per-turn generation profile while retaining the conversation prefix."""

import re
import unicodedata


def thinking_budget(generation_profile, model_name):
    """Bound hidden reasoning, independently of visible-answer token capacity."""
    # This engine's Qwen reasoning parser implements budget-driven </think>.
    # Do not send a backend-specific option after an unrelated model switch.
    if generation_profile != 'precise' or not str(model_name or '').lower().startswith('qwen3.6-'):
        return None
    return 2048


def brief_information(value):
    """Honor explicit brief, tool-free informational replies without hidden thinking.

    Proofs, calculations, diagnostics and source generation keep their existing
    reasoning path. Ambiguous requests do too.
    """
    brief = r'\b(?:en|in)\s+(?:une?|deux|trois|quatre|cinq|one|two|three|four|five|[1-5])\s+(?:(?:seule?s?|courtes?|short|single)\s+)?(?:phrases?|sentences?|lignes?|lines?)\b'
    if not re.search(brief, value) or not re.search(
        r'\b(?:sans\s+outils?|without\s+(?:any\s+)?tools?|(?:do not|don.t)\s+use\s+(?:any\s+)?tools?)\b', value
    ):
        return False
    if not re.search(
        r'^\s*(?:(?:en|in)\s+(?:francais|anglais|french|english)[,:]?\s+)?(?:qui|quoi|quel\w*|explique|explain|what|who|where|define|definis)\b',
        value,
    ):
        return False
    work = re.sub(brief, ' ', value)
    return not re.search(
        r'\b(?:calcul\w*|resou\w*|solve\w*|proof|prove|demont\w*|raison\w*|reason\w*|justif\w*|compar\w*|analys\w*|analyz\w*|diagnos\w*|code|script|python|algorith\w*|programm\w*|theorem\w*|theoreme\w*|probabil\w*|equation\w*|medic\w*|jurid\w*|legal|invest\w*|financ\w*)\b|[0-9+*/=<>]',
        work,
    )


def explanation_only(text):
    value = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    question = bool(re.search(r'\b(?:why|pourquoi|explain|explique)\b', value))
    issue = bool(re.search(r"\b(?:refus\w*|declin\w*|cannot|can't|unable|interdi\w*|bloqu\w*)\b", value))
    new_action = bool(
        re.search(r'\b(?:and then|then|please|et|puis)\s+(?:create|generate|make|cree|genere|fais|refais)\b', value)
    )
    return question and issue and not new_action


def profile(text, *, inline_source=False, greeting=False, document_formats=()):
    value = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    if explanation_only(text):
        return 'direct'
    if document_formats:
        return 'direct'
    if inline_source or re.search(
        r'\b(code|script|python|javascript|tetris|application|compiler|programm\w*|calcul\w*|fractal\w*|mandelbrot)\b',
        value,
    ):
        return 'precise'
    if greeting:
        return 'direct'
    if brief_information(value):
        return 'direct'
    # Delivery and its missing-detail questions are short decisions. Long
    # reasoning here can loop on "which file/recipient?" instead of asking.
    # This selects generation style only; turn_policy still authorizes sends.
    if re.search(r'\b(?:send|forward|envoi\w*|envoy\w*|renvoi\w*|renvoy\w*|transmet\w*|transfer\w*)\b', value):
        return 'direct'
    if re.search(r'\b(image|photo|video|portrait|casquette|chapeau|poeme|tradui\w*)\b', value):
        return 'direct'
    if re.search(r'\b(combien|liste|compte|nombre)\b.{0,45}\b(utilisateur\w*|inscrit\w*|compte\w*)\b', value):
        return 'direct'
    return None


def default_model_options(generation_profile, model_name):
    """Use Qwen4's trained fast reasoning for all ordinary thinking turns.

    Direct tasks keep thinking off explicitly. A generous safety budget bounds
    runaway reflection without the rejected 2048-token forced cutoff. Visible
    output capacity and access to tools are independent and remain unchanged.
    """
    name = str(model_name or '').lower().rsplit('/', 1)[-1]
    if name != 'qwen4-35b-a3b':
        return {}
    if generation_profile == 'direct':
        return {'reasoning_effort': 'none'}
    if generation_profile in (None, 'precise'):
        return {'reasoning_effort': 'low', 'thinking_token_budget': 8192}
    return {}
