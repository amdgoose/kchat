"""Small per-turn guide for document continuations and owned pictures."""

import json, re
import turn_policy


def context(u):
    state = turn_policy.current(u)
    if 'pdf' not in state['formats']:
        return ''
    if re.search(r'\b(?:wordcraft|deckcraft|craft)\b', state['last_user'], re.I):
        return ''
    resume = state['artifact'] == 'resume'
    return (
        '\n\n[CRÉATION OU CORRECTION DU PDF DEMANDÉ DANS CE TOUR]\n'
        'Utilise kchat_document format=pdf, sans script de mise en page. Une correction du document courant conserve le format demandé, même si le dernier message ne répète pas PDF. '
        'Pour corriger, omets content pour reprendre la source complète conservée ; source_file peut désigner son attachment_id ou son document_id réel. Utilise un nouveau request_id pour une version modifiée. '
        'Pour une demande contenant une photo, une image, ou « mets ça en PDF », le serveur intègre la vraie image de cette conversation et vérifie sa présence dans le PDF. '
        'Pour sélectionner une image précise dans content : ![Photo](kchat-file:IDENTIFIANT_RÉEL_DU_COMPTE). Ne télécharge pas une URL privée /api/files avec requests. '
        'N’annonce une photo intégrée que si validation.images contient embedded=true pour ce fichier. Ne remplace pas un échec Documents par un script ReportLab. '
        + (
            'C’est un CV : le serveur applique un gabarit dédié, conserve tout le contenu et place la photo sans chevauchement. Fournis une identité et des rubriques lisibles en Markdown, avec ## pour les rubriques et ### pour leurs sous-rubriques. Pour un CV fictif dont le contenu est à inventer, vise 250 à 350 mots, deux ou trois expériences et des compétences ciblées. Ne raccourcis jamais une source complète fournie pour la faire tenir sur une page : sa conservation reste prioritaire. '
            if resume
            else ''
        )
        + '\n'
    )
