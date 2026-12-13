# Vidéos longues LTX dans KChat

Durées prises en charge : tous les multiples de 7 secondes, de 14 à 140 secondes,
soit 2 à 20 tronçons. Le parcours court de 7 secondes reste disponible.
Le format choisi dans KChat est conservé : génération HD 1280×768 à 24 i/s,
puis recadrage au cadrage original d’une image de référence si nécessaire.
Le prototype antérieur en 640×384 n’est pas le format de ce parcours.

Le premier tronçon génère 169 images et en garde 168. Les suivants utilisent
LTX Retake avec les 25 dernières images ET le son aligné du tronçon précédent,
génèrent 193 images et conservent les 168 nouvelles. FilmCraft importe les
médias avec leur contexte, crée les pistes A/V liées, et applique un raccord
audio constant_power de 6 images (250 ms) avant chaque jonction. Les marques
de sortie FilmCraft sont inclusives. Le fichier H264/AAC est vérifié avant
publication : durée exacte, images, cadence, cadrage et horodatages A/V.

Le premier média importé est le tronçon normalisé de 168 images : fromItems
utilise sa durée complète même avec une marque de sortie plus courte. Les
suivants conservent leur prélecture pour les fondus. Le prompt précise le son,
et chaque tranche de 7 s est contrôlée par FFmpeg volumedetect avant livraison
(pic ≥ −60 dBFS et moyenne ≥ −75 dBFS). Depuis le 22 novembre, une piste muette
ou faible donne un avertissement, sans cacher une vidéo lisible. Le contrôle
des paroles n’est plus exécuté sur le chemin de livraison : l’utilisateur juge
la qualité du résultat. Il reste disponible pour les tests de non-régression.

Un contexte partagé et un fondu audio améliorent la continuité ; ils ne prouvent
pas une identité vocale parfaite, une diction exacte ou une synchronisation des
lèvres. Une bande son arbitraire n’est pas rendue continue par le seul comptage
des images. Les paroles longues sont fournies intégralement dans dialogue_text.
Aucune garantie de continuité indéfinie et aucune diminution automatique de HD.

Depuis le 25 novembre, la référence fixe d’origine est réservée aux portraits
explicitement cadrés comme tels, sans mouvement de caméra ou déplacement du
personnage. Un keyframe LTX guide leurs détails et leur visage ; le fichier PNG
et son empreinte sont conservés. Pour une démonstration, un zoom, un travelling
ou un plan non explicitement défini comme portrait fixe, chaque prolongement
utilise la fin audiovisuelle du tronçon précédent et sa véritable dernière
image comme keyframe au début de la nouvelle région (image 25 du média avec
contexte, force 1). La référence
complète d’origine imposait aussi son ancien cadrage et produisait un retour au
plan d’ouverture. Le prompt de continuation demande de poursuivre la pose, le
cadrage, le mouvement et le geste en cours. Sans actions visuelles propres à
chaque passage, il hérite de la scène visible au lieu de réinstaller la
description du plan d’ouverture. Un plan ancien garde ses paramètres
admis à la reprise. La stabilisation des détails à longue durée sur les plans
mobiles reste une limite ; aucune nouvelle validation de 140 s n’est revendiquée.
La parole est demandée un peu plus lente, autour de 150–170 mots/minute, avec
de petites pauses. Les scripts rédigés par le modèle sont moins chargés ; le
texte humain à dire mot pour mot reste intact. Aucun ralentissement du son seul.

La demande est admise une seule fois par compte/conversation/message humain.
Le GPU reste celui du service LTX existant, avec sa file sérialisée ; aucun
second modèle n’est chargé sur une autre carte. Le broker exécute les travaux
en arrière-plan, conserve les tronçons validés et reprend après interruption.
Les clés idempotentes du service LTX évitent de régénérer un tronçon déjà fini
si le broker redémarre avant de récupérer son résultat. Une annulation porte
sur la clé du travail concerné et ne peut pas arrêter la génération d’un autre.

Le montage CPU se fait dans un conteneur isolé sans réseau ni GPU, limité en
mémoire/CPU, qui ne voit que le répertoire du travail. Les droits de compte et
de conversation, les quotas et la désactivation/suppression sont revérifiés
avant l’attachement atomique d’un seul fichier et message de résultat. Le statut
public masque les chemins hôte, instructions internes et erreurs privées.

L’interface affiche l’avancement, Annuler et Reprendre ; la conversation reste
utilisable pendant le calcul. Une demande de 14 à 140 s passée à l’ancien outil
kchat_generate_video est également redirigée vers ce parcours. Le format court
historique reste géré par son client existant. Aucun envoi externe implicite.

Sources installées : les cinq nouveaux modules vont dans tools/kchat ;
app.py, static/app.js, sandbox_service.py et sandbox_tools.py sont les sources
KChat complètes au moment de ce changement. account_plugin.py correspond à
.hermes-web/profiles/kchat/plugins/kchat_account/__init__.py ; studio_app.py et
continuation.py correspondent au service ltx25-studio. Les SOUL applicatif et
profil contiennent également l’usage de kchat_video_sequence, les durées, le
cadrage conservé et l’instruction de ne pas boucler pendant le calcul.
Ne pas remplacer aveuglément une version plus récente par ces instantanés.

Les tests test_video_sequence_profile.py, test_video_sequences_profile.py,
test_long_video_profile.py, test_long_admission_profile.py et test_video_review_profile.py
sont inclus dans le contrôle requis test_*_profile.py après mise à jour. Ils
vérifient la sortie du tour dès la mise en file, la langue, les droits,
l’idempotence, l’annulation, la reprise, les durées et l’absence de faux fichier.
Les médias, comptes temporaires, sauvegardes, identifiants et reçus privés
restent dans experiments/video-sequences-20261121 et ne sont pas archivés ici.

Les budgets de fichier, de génération, de montage et de transcription évoluent
avec la durée ; la réserve ne dépasse pas 160 Mio. Un arrêt du worker interrompt
son propre montage ou contrôle CPU et conserve le travail pour la reprise.
Les 20 clés idempotentes autorisées sont numérotées de 0 à 19.

Pour une parole mot pour mot, les paragraphes explicites sont conservés quand
leur nombre correspond aux tronçons ; sinon, le plan préfère une fin de phrase
proche. Un plan déjà admis reste immuable à la reprise. Une citation littérale
du message humain est prioritaire sur la reformulation du modèle. Le contrôle
vocal reste aveugle au texte attendu lors de la transcription.

Source snapshots normalize line endings and trailing empty lines; private runtime receipts retain installed byte hashes.

## Sources

Les copies des sources KChat qui accompagnaient cette note ont été retirées : elles
doublaient les fichiers de la racine du dépôt (ou de `integrations/` et
`plugins/kchat_account/`). Les versions à jour sont à la racine ; l'instantané
d'origine reste consultable dans l'historique Git.
