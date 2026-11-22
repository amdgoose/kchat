# LTX + FilmCraft : test de 140 secondes

La limite est active, mais ce test parlant continu ne valide pas une identité
visuelle et vocale stable sur 140 secondes. Il s'agit d'un résultat expérimental
rejeté par KChat, pas d'une livraison utilisateur réussie.

| Contrôle | Résultat |
|---|---|
| Durée et format | 140 s, 3360 images, 1280×768, 24 i/s, H264/AAC |
| Montage FilmCraft | 20 tronçons, 19 fondus audio de 250 ms |
| Lèvres, corps des tronçons | 20/20 fenêtres passent |
| Lèvres, raccords | 19/19 fenêtres passent |
| Personnage constant | FAIL : dérive progressive |
| Voix constante | FAIL : dérive progressive |
| Texte mot pour mot | FAIL, livraison automatiquement bloquée |
| Calcul et validation | 58.8 min |
| Taille | 128.2 Mo |

Analyse CPU du fichier monté entier : SyncNet officiel, toutes les 20 fenêtres
de corps et les 19 jonctions, témoin volontairement décalé de 400 ms ; ArcFace
après alignement 2DFAN, trois images par tronçon ; SpeechBrain ECAPA sur chaque
tronçon. Conversion temporaire à 25 i/s pour SyncNet, original conservé à 24 i/s.
Seuils déclarés avant le test : cosinus visage/voix ≥ 0,65 au premier ET au
précédent, décalage des lèvres ≤ 80 ms et confiance ≥ 3. Ces critères sont propres
à ce plan frontal contrôlé, sans valeur de probabilité ni garantie universelle.

Le découpage automatique en scènes utilisait des bornes de 3360 images sur les
3500 images d'analyse. Il a été écarté : le suivi IoU original réexécuté sur les
3500 détections conservées donne une piste continue de 0 à 139,96 s. Cette
correction ne change ni les seuils, ni les médias, ni les décisions de qualité.

Dernier/début : visage 0.380, voix 0.406.
Dernier/précédent : visage 0.913, voix 0.872.
Les prolongements restent proches localement, mais accumulent une dérive. Elle
est déjà visible dans les médias LTX avant FilmCraft. Le seul contexte du
tronçon précédent ne constitue pas un ancrage permanent sur le premier.

Deux reconnaissances aveugles vérifient le dialogue sans recevoir le texte cible.
L'écart « ces/ses » a révélé un choix différent de voyelle dans le lexique G2P ;
cette ambiguïté orthographique connue est corrigée et retestée, sans accepter
d'autres mots ou omissions. Un autre écart « correspondant/correspondent » reste
signalé par les deux reconnaissances. Le contrôle intégral refuse le résultat.
Ne pas interpréter toute divergence ASR comme une erreur humaine certaine.

Un premier essai a aussi révélé que le découpage égal en mots laissait une
phrase incomplète au raccord. Le plan accepte maintenant les paragraphes et
privilégie les fins de phrase ; un plan déjà admis reste immuable en reprise.

66 tests isolés passent. Le parcours de non-régression de cette version,
portrait → vidéo parlante → PDF → WhatsApp et langue, passe séparément.
Les services et le minuteur de non-régression restent actifs. Aucune modification
du moteur LTX, de la voix TTS de production, ni du format de sortie.
