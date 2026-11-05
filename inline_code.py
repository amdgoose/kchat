"""Recognize requests for source text, without restricting application/tool tasks."""
import re
import unicodedata

def requested(text, *, has_context=False):
    if has_context:
        return False
    value=re.sub(r'```[\s\S]*?```|(?m:^\s*>.*$)|`[^`]*`|"[^"\n]*"|«[^»]*»',' ',text or '')
    value=unicodedata.normalize('NFKD',value.replace('’',"'")).encode('ascii','ignore').decode().lower()
    if not re.search(r'\b(?:ecri\w*|redige|donne|montre|affich\w*|fais|fait|faire|genere|write|show|give|generate)\b.{0,90}\b(?:code|script|snippet)\b',value):
        return False
    # An explicit refusal of execution does not turn a text request into a tool task.
    work=re.sub(r'\bsans\s+(?:(?:le|la|l[\x27 ])\s*)?(?:executer|execution|tester|tests?|compiler|compilation)\b',' ',value)
    work=re.sub(r'\b(?:do not|don.t)\s+(?:run|execute|test|compile)\b',' ',work)
    if re.search(r'https?://|\b(?:fichiers?|pieces? jointes?|telecharge\w*|download\w*|joins|joindre|zip|binaire|executable|exe|deplo\w*|install\w*|compil\w*|execut\w*|lance|run|teste\w*|tests|verifie\w*|verify|test|debug\w*|corrig\w*|repar\w*|recherche\w*|search|browse|navig\w*|consulte|repository|repo|github|bibliotheque|library|document|pdf|word|excel|whatsapp|email|courriel)\b',work):
        return False
    if re.search(r'\b(?:derniere version|version actuelle|latest version|current version|donnees actuelles|en temps reel)\b',work):
        return False
    return True

def context():
    return ('\n\n[LIVRABLE CODE DANS LE CHAT]\n'
            'Cette demande porte sur le texte du code. Donne directement le code dans un bloc de code, '
            'avec les dépendances et la commande de lancement si utiles. '
            'Ne crée pas de fichier et ne lance pas le programme : ni écriture disque, ni exécution, '
            'ni installation, ni génération d’image. Ne prétends pas avoir testé ou exécuté ce code. '
            'Si une information indispensable manque, pose une question brève dans le chat.\n')
