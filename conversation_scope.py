"""Bound each turn to its actual conversation; a greeting grants no task action."""

import re
import unicodedata


def greeting_only(text, *, has_context=False):
    if has_context:
        return False
    value = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    value = re.sub(r'[\s,.!?:;]+', ' ', value).strip()
    return bool(re.fullmatch(r'(?:salut|bonjour|bonsoir|coucou|hello|hi|hey|yo)(?: (?:khassoum|k khassoum))?', value))


def context(*, first_turn, greeting):
    result = '\n\n[PERIMETRE DE LA CONVERSATION COURANTE]\n'
    if first_turn:
        result += (
            'Ceci est le premier message de cette nouvelle conversation. Aucune tâche précédente '
            'n’est à reprendre automatiquement. Un souvenir, un projet existant, un exemple de skill '
            'ou une consigne de fonctionnement ne constitue pas une demande de travail. '
            'Retrouver un ancien projet est permis si l’utilisateur le demande explicitement. '
        )
    else:
        result += (
            'Réponds à la demande actuelle dans cette conversation. Une ancienne tâche ou un projet '
            'ne redevient actif que si la demande actuelle le justifie. '
        )
    if greeting:
        result += (
            'Le message actuel est seulement une salutation. Réponds brièvement et cordialement, '
            'avec le ton du compte. Aucune tâche n’est demandée : ne propose pas de créer une '
            'application, ne reprends aucun travail et n’annonce aucune action. '
        )
    return result + 'Ces précisions s’appliquent uniquement à ce tour.\n'
