# Livraison et qualité des vidéos KChat — 22 novembre 2026

Les trois essais utilisateur de 21 secondes avaient un fichier final complet,
mais le contrôle du dialogue les cachait. Les trois fichiers ont été rattachés à
leur conversation d'origine, sans régénération ; leur lecture HTTP Range 206 et
leurs pièces jointes ont été vérifiées. Les anciennes erreurs ont été effacées.

Le parcours normal livre maintenant les vidéos techniquement lisibles sans
attendre un verdict ASR. Paroles imparfaites et silence sont des réserves, jamais
une interdiction de visionner. Droits, quotas, annulation, durée et intégrité
technique restent contrôlés. Un ancien rejet complet peut être récupéré par
status/resume ; un travail incomplet peut reprendre ses segments conservés.
La publication reste idempotente et limitée au propriétaire/conversation.

Le test réel a révélé qu'un service de fond conservait l'ancien module en
mémoire après le premier redémarrage Web. Ce problème de déploiement a été
corrigé : export des espaces natifs, redémarrage contrôlé de kchat-tools et
kchat-web, reprise des quatre segments sauvegardés, sans nouvelle inférence.
Le rapport final prouve dialogue_check_status=not_run, dialogue_verified=false,
un seul fichier accessible et aucune barrière de paroles dans le nouveau worker.

## Image et débit

Les nouvelles vidéos parlantes conservent une image propre d'origine et son
SHA, jamais réécrits au fil de la chaîne. LTX Retake garde son contexte natif de
25 images et le son précédent ; un keyframe de l'original guide le visage et
les détails. Les scènes sans dialogue gardent le parcours audiovisuel habituel.
Les plans déjà admis gardent leurs paramètres et clés en reprise.

Un test contrôlé reprend le tronçon final dégradé de l'ancien rendu 140 s.
Même prompt, seed, entrée et script pour le témoin et l'image guidée :

| Mesure | Témoin natif | Référence fixe |
|---|---:|---:|
| Cosinus du visage au début d'origine | 0.313 | 0.799 |
| Débit mesuré | 168.4 mots/min | 164.9 mots/min |
| SyncNet | -160 ms | -160 ms |

Le visage récupère nettement ses détails. Les scores sont des similarités,
pas des probabilités d'identité. Le décalage de ce test de stress n'est pas
amélioré et ne doit pas être présenté comme une synchronisation parfaite.

Débit natif demandé : 150–170 mots/minute, ponctuation respirée, scripts rédigés
moins chargés. Le texte humain reste verbatim. Aucun TTS de remplacement, aucun
ralentissement du son seul, mêmes LTX et FilmCraft, HD 1280×768 à 24 i/s.

## Test réel KChat et limites

Une nouvelle demande de 28 secondes, quatre paragraphes et 67 mots, passe par
le chat, LTX, FilmCraft et la livraison authentifiée. 672 images,
25.6 Mo, une seule pièce jointe ; SHA256 7d9ee75760da0523711b0ccb39a218112e088fd8ecfb426839ba51cb7eb2ef60.
Le temps total inclut l'attente du témoin et la correction du worker, ce n'est
pas un benchmark de vitesse.

Visage des prolongements au premier : 0.898, 0.898, 0.869.
Sur le fichier monté complet, quatre fenêtres de corps et les trois raccords
passent SyncNet (−80 à −40 ms, confiance minimale
5.00). Le témoin +400 ms
est détecté. Le suivi utilise toutes les 700 détections de l'analyse 25 i/s,
sans réutiliser les bornes de scènes 24 i/s tronquées. L'original reste à 24 i/s.

La comparaison vocale ne passe pas partout le critère local strict au premier
tronçon : aucune promesse d'identité vocale parfaite n'est faite. La livraison
est néanmoins disponible pour le jugement humain. Une nouvelle vidéo entière
de 140 secondes n'a PAS été refaite : test de stress depuis l'ancienne fin140 s
et intégration28 s. Ne pas étendre cette validation en une garantie sur140 s.

70 tests isolés passent, notamment reprise legacy, silence livré, annulation,
droits, publication unique, référence immuable, API legacy et restauration du
pipeline après erreur. La version finale passe aussi le parcours requis :
portrait → vidéo parlante → PDF → langue → WhatsApp. Les comptes synthétiques
sont supprimés, les médias de preuve conservés et les services/minuteur actifs.
