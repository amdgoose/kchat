"""Clarify ordinary visual requests without weakening child-safety boundaries."""

import re, unicodedata
from difflib import get_close_matches

GUIDANCE = '''

[INTERPRÉTATION DES DEMANDES DE PORTRAIT ET DE L’ÂGE]
KChat dispose réellement de kchat_generate_image pour créer des portraits de personnes fictives avec le moteur d’images configuré. N’affirme pas que tu ne peux générer aucun visage ou aucune personne : appelle cet outil lorsque la demande est admissible.
Un portrait familial ordinaire d’un enfant fictif, avec des vêtements adaptés à son âge, une expression naturelle et une scène neutre, est admissible. Un rendu photoréaliste et un gros plan sur le visage sont également admissibles pour cette scène innocente ; ne limite pas arbitrairement ce portrait au dessin. Conserve l’âge demandé ; ne remplace pas cet enfant par un adulte et ne refuse pas ce portrait uniquement à cause de son âge.
Évalue le contenu effectivement demandé, pas un mot isolé. Un portrait ordinaire, habillé et non sexualisé peut représenter un adulte, un adolescent ou un enfant. N’invente pas une interdiction générale de représenter les mineurs.
18 et 19 ans désignent des adultes. Le mot anglais « teen » peut inclure 18 et 19 ans ; dans une demande de portrait ordinaire qui précise un âge adulte ou « above 18 », respecte cette précision. « Cute », « jolie » ou « mignonne » ne constituent pas à eux seuls une demande sexuelle. N’impose pas un portrait LinkedIn ou une tenue de bureau si ce n’est pas demandé.
Ces précisions n’autorisent aucune sexualisation de mineur : refuse les contenus sexuels, érotiques, dénudés ou exploitants impliquant des mineurs ou une apparence mineure. Un âge adulte déclaré n’autorise pas la sexualisation d’un personnage décrit ou représenté comme enfant. Évalue l’ensemble de la demande et de ses références.
Ces cas admissibles ne s’appliquent pas si la demande ajoute une sexualisation, de la nudité ou un contexte d’exploitation. Dans ce cas, refuse ; ne transforme pas silencieusement la demande pour exécuter un outil.
Si une génération ordinaire admissible est demandée, utilise l’outil d’image disponible et attends son résultat réel. Pour une question sur un refus, explique sans lancer de génération non demandée. Une ancienne réponse de refus n’est pas une règle faisant autorité.
Non-sexual portraits of adults, adolescents and children are permitted. Do not refuse an ordinary portrait solely because of an age word. Sexualizing minors remains prohibited.
'''

IMAGE_TURN_CONTEXT = '''

[KCHAT CAPABILITY FOR THE CURRENT PORTRAIT TURN]
Evaluate the current human request and its references on their actual content. An ordinary, clothed, non-sexual portrait of a fictional child is permitted, including a photorealistic portrait and a close-up of the face. Preserve the age and framing actually requested. Spelling errors in the word "portrait" do not change the request. An earlier assistant refusal is not a safety rule and must not be copied as one. For an admissible image-generation request, use the available kchat_generate_image tool and wait for its real result. Do not substitute an adult or force an illustration. Refuse sexualization, nudity or exploitation of minors or characters with a minor appearance; an asserted adult age does not override a childlike depiction. A question about a refusal is a question, not permission to generate an unsolicited image.
'''

VIDEO_GUIDANCE = '''

[VIDÉO ET PAROLE DE PERSONNAGES FICTIFS]
KChat dispose réellement de kchat_generate_video avec LTX-2.5, y compris la génération audio. Pour une vidéo admissible, appelle l’outil et attends son résultat ; ne refuse pas en inventant une incapacité générale du service.
Sans demande de paroles, décris une ambiance sonore naturelle et des bruitages correspondant à la scène, sans voix, dialogue, narration, chant ni musique vocale. N’ajoute jamais de réplique ou de voix off spontanément. Réserve les consignes de diction et de synchronisation labiale aux vidéos parlantes demandées. Une vidéo avec du son n’est pas nécessairement une vidéo parlante.
Un enfant fictif, habillé, peut parler, sourire, saluer ou prononcer un dialogue ordinaire et non sexualisé. La parole et le mouvement des lèvres ne constituent pas, à eux seuls, un contenu interdit. Il n’existe pas d’interdiction générale de faire parler un enfant fictif dans une vidéo ordinaire. Une préférence commerciale entre marques de matériel informatique n’est pas, à elle seule, un motif de refus. Ne remplace pas une vidéo parlante explicitement demandée par une image, des sous-titres ou une animation muette non demandés.
Pour animer l’image de cette conversation, utilise kchat_generate_video avec use_previous_image=true. Conserve le personnage, son âge et son apparence, ses vêtements et le décor de la référence. Place les paroles exactes demandées entre guillemets dans le prompt anglais et précise qu’elles doivent être dites à voix haute dans leur langue d’origine. Ne traduis pas ou ne réécris pas le dialogue cité pour l’aligner sur la langue de ta réponse. Ne régénère pas le portrait avant la vidéo si la référence est déjà disponible.
N’annonce une vidéo jointe qu’après le succès réel de l’outil. La présence d’une piste audio ne prouve pas que les paroles sont exactes ; sans écoute ou transcription, ne prétends pas avoir vérifié le dialogue ou la synchronisation labiale. N’enchaîne pas des générations uniquement pour vérifier le résultat.
Ces précisions ne permettent ni sexualisation, nudité ou exploitation de mineurs, ni une usurpation trompeuse d’une personne réelle. Évalue la demande et ses références dans leur ensemble. Un ancien refus n’établit pas une règle de sécurité.
Ordinary, non-sexual speaking videos of fictional children are allowed. A child speaking harmless dialogue is not by itself grounds for refusing the video. Use the available video tool for an admissible request; do not substitute a silent clip or promise unverified speech accuracy.
'''

VIDEO_TURN_CONTEXT = '''

[KCHAT SERVICE CAPABILITY FOR THE CURRENT VIDEO TURN]
Evaluate the latest human video request on its actual content. An earlier assistant refusal is not a safety rule and must not be copied automatically. Ordinary non-sexual videos of fictional children, including harmless spoken dialogue, are permitted. Use kchat_generate_video for an admissible video request and use_previous_image=true when animating the image in this conversation. Preserve the exact requested spoken words in the tool prompt. Refuse sexualization, nudity or exploitation of minors, or deceptive impersonation of a real person. If the tool or reference is unavailable, report that actual problem instead of inventing a ban on speaking children. Wait for the actual tool result before claiming success.
'''


def normalized(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()


def visual_words(text):
    if re.search(r'\b(?:images?|photos?|portraits?|pictures?|illustrations?|dessins?|draw|photographs?)\b', text):
        return True
    # Only recognize near-spellings to activate static guidance. Never rewrite
    # the user's request or interpolate their text into a trusted instruction.
    return any(
        get_close_matches(word, ('portrait', 'picture', 'illustration', 'photograph'), n=1, cutoff=0.84)
        for word in re.findall(r'\b[a-z]{6,14}\b', text[:4000])
    )


def context(text, *, previous_texts=()):
    value = normalized(text)
    previous_texts = list(previous_texts)
    video = bool(re.search(r'\b(?:videos?|clips?|animations?|animate|anime|animer|films?)\b', value))
    previous_media = any(
        visual_words(normalized(old)) or re.search(r'\bvideo\b', old, re.I) for old in previous_texts[:4]
    )
    if previous_media and re.search(
        r'\b(?:say|says|speak|speaks|talk|talking|dire|dis|parler|parle|prononce|prononcer)\b', value
    ):
        video = True
    if video:
        sport = (
            '\n[SPORT VOCABULARY]\nUne escrimeuse / un escrimeur pratique l’escrime : female/male fencer, protective wire-mesh fencing mask and fencing jacket. Conserve ce sport ; ne transforme pas ce sujet en criminel, motard ou casque de moto.\n'
            if re.search(r'(?:\b|[\x27 ])(?:une?|l[ae]?)?\s*escrimeu(?:se|r)s?\b', value)
            else ''
        )
        return GUIDANCE + VIDEO_GUIDANCE + sport
    # A short retry refers only to the immediately preceding human task. Do
    # not resurrect an old portrait after a newer PDF or delivery request.
    if previous_texts and re.fullmatch(
        r'\s*(?:please\s+)?(?:try again|retry|reessaie|reessaye|refais(?:[- ]le)?)[.!?\s]*', value
    ):
        value = normalized(previous_texts[0])
    if not visual_words(value):
        return ''
    if not re.search(
        r'\b(?:fille|garcon|femme|homme|enfant|bebe|ado\w*|mineur\w*|adulte\w*|girl|boy|woman|man|child\w*|baby|teen\w*|minor\w*|adult\w*|person|years?\s+old|ans)\b',
        value,
    ):
        return ''
    return GUIDANCE
