"""Recognize requests for source text, without restricting application/tool tasks."""

import re
import unicodedata


def primary_object(text):
    """Classify the object of the request, before references to its inputs."""
    value = re.sub(r'```[\s\S]*?```|(?m:^\s*>.*$)|`[^`]*`|"[^"\n]*"|«[^»]*»', ' ', text or '')
    value = unicodedata.normalize('NFKD', value.replace('’', "'")).encode('ascii', 'ignore').decode().lower()
    from document_requests import normalize

    value = normalize(value)
    action = r'\b(?:ecri\w*|redige|donne|montre|affich\w*|fais|fait|faire|genere|cree|prepare|corrig\w*|envoi\w*|write|show|give|generate|create|make|fix|send)\b'
    objects = r'\b(?:(?P<source>code|script|snippet|sources?)|(?P<image>image|photo|illustration|rendu|render|picture)|(?P<document>presentation|powerpoint|pptx?|diaporama|slides?|tableur|spreadsheet|xlsx?|docx?|document|pdf)|(?P<application>application|programme|jeu|game|website|site\s+web|page\s+web))\b'
    converted = re.search(
        r'\b(?:mets?|mettez|put|convert\w*|export\w*)\b.{0,30}\b(?:code|script|sources?)\b.{0,40}\b(?:dans|en|in|into|as|to)\b.{0,25}?'
        + objects,
        value,
    )
    if converted:
        return converted.lastgroup
    match = re.search(action + r'.{0,90}?' + objects, value)
    return match.lastgroup if match else None


def requested(text, *, has_context=False):
    if has_context:
        return False
    if primary_object(text) in ('image', 'document', 'application'):
        return False
    value = re.sub(r'```[\s\S]*?```|(?m:^\s*>.*$)|`[^`]*`|"[^"\n]*"|«[^»]*»', ' ', text or '')
    value = unicodedata.normalize('NFKD', value.replace('’', "'")).encode('ascii', 'ignore').decode().lower()
    from document_requests import normalize

    value = normalize(value)
    source_request = re.search(
        r'\b(?:ecri\w*|redige|donne|montre|affich\w*|fais|fait|faire|genere|write|show|give|generate)\b.{0,90}?\b(?:code|script|snippet)\b',
        value,
    )
    if not source_request:
        return False
    # The requested object must be source text. A script mentioned as input to
    # an image/deck/site request must not disable the tools that create it.
    artifact = r'\b(?:image|photo|illustration|rendu|render|picture|presentation|powerpoint|pptx?|diaporama|slides?|tableur|spreadsheet|xlsx?|docx?|document|pdf|video|audio|site\s+web|page\s+web|website|application)\b'
    if re.search(artifact, source_request.group(0)):
        return False
    if re.search(
        r'\b(?:puis|then|et ensuite|and then)\b.{0,65}\b(?:genere|cree|affiche|montre|create|generate|render|show|make)\b.{0,60}'
        + artifact,
        value[source_request.end() :],
    ):
        return False
    # An explicit refusal of execution does not turn a text request into a tool task.
    work = re.sub(
        r'\bsans\s+(?:(?:le|la|l[\x27 ])\s*)?(?:executer|execution|tester|tests?|compiler|compilation)\b', ' ', value
    )
    work = re.sub(r'\b(?:do not|don.t)\s+(?:run|execute|test|compile)\b', ' ', work)
    if re.search(
        r'https?://|\b(?:fichiers?|pieces? jointes?|telecharge\w*|download\w*|joins|joindre|zip|binaire|executable|exe|deplo\w*|install\w*|compil\w*|execut\w*|lance|run|teste\w*|tests|verifie\w*|verify|test|debug\w*|corrig\w*|repar\w*|recherche\w*|search|browse|navig\w*|consulte|repository|repo|github|bibliotheque|library|document|pdf|word|excel|whatsapp|email|courriel)\b',
        work,
    ):
        return False
    if re.search(
        r'\b(?:derniere version|version actuelle|latest version|current version|donnees actuelles|en temps reel)\b',
        work,
    ):
        return False
    return True


def context():
    return (
        '\n\n[LIVRABLE CODE DANS LE CHAT]\n'
        'Cette demande porte sur le texte du code. Donne directement le code dans un bloc de code, '
        'avec les dépendances et la commande de lancement si utiles. '
        'Ne crée pas de fichier et ne lance pas le programme : ni écriture disque, ni exécution, '
        'ni installation, ni génération d’image. Ne prétends pas avoir testé ou exécuté ce code. '
        'Reste centré sur le code demandé : ne rajoute pas de résultats numériques '
        'd’exemples non demandés. Des appels d’exemple sans valeur de retour annoncée suffisent. '
        'Si une information indispensable manque, pose une question brève dans le chat.\n'
    )
