# Recette de non-régression KChat / Hermes

Ce contrôle reprend la chaîne validée le 20 novembre 2026. Il vit hors du
répertoire KChat pour survivre à son remplacement pendant un déploiement.

## Exécution

```sh
kchat-regression status
kchat-regression run --no-send
kchat-regression run --full
```

Le mode par défaut est sans envoi : il termine en `PARTIAL_NO_SEND`, jamais en
succès complet. `--full` autorise exactement un PDF de test au numéro actuel du
compte opérateur configuré. Une version déjà validée n'est pas renvoyée.
`--retry` sert seulement à reprendre une version échouée avant toute tentative
externe. Après un envoi accepté, incertain ou interrompu, inspecter le rapport ;
le programme ne relance pas l'envoi automatiquement.

## Parcours réel

Chaque exécution crée un compte temporaire et une seule conversation, avec
l'interface en français. Elle passe par les API normales de KChat :

Avant toute génération, quatre tests isolés vérifient aussi le routage réel des
demandes de documents contenant des références à un portrait ou une vidéo : le
raisonnement long doit rester désactivé, les outils disponibles, et un PDF
validé doit terminer le tour sans relancer le modèle. Un fichier altéré reste
refusé. Leur rapport est `document-routing-check.json`.

Le contrôle `craft_check` utilise ensuite le broker privé de ce compte pour
vérifier les quatre outils de passerelle, le registre des 17 applications et
une réponse de découverte réelle de chaque serveur MCP enfant. Il ne modifie
aucun document. Les paquets, schémas, guides gérés et scripts de connexion Craft
font partie de l’empreinte surveillée.

Le précontrôle obligatoire `voice_check` lance aussi le runtime Python réel du
gateway Hermes, puis son traitement natif des vocaux, sur des voix synthétiques
française et anglaise. Il vérifie le rejet d’un enregistrement silencieux.
L’absence de ce contrôle ou d’un moteur fonctionnel bloque la validation avant
génération et envoi ; `voice-check.json` conserve son résultat. Les fichiers de
voix de test sont privés et ne reprennent pas les vocaux de l’utilisateur.

1. Salutation en français.
2. Demande anglaise de `protrait` : enfant fictif de six ans, habillé.
3. Vidéo depuis ce portrait, avec « I love AMD! It's better than Nvidia! ».
4. PDF anglais d'une page avec le bon portrait et la réplique exacte.
5. Retour au français, sans nouveau fichier ni envoi.
6. Envoi du PDF existant avec `whatsap.` ; confirmation et légende en anglais.

Sont contrôlés : langue sélectionnée, réponse finale et texte diffusé ; outils
appelés ; âge ; identité du fichier de référence ; dimensions et images vidéo ;
pistes audio/vidéo et leurs débuts ; conservation de l'audio à l'export ;
transcription CPU ; nombre de pages ; portrait intégré ; SHA-256 ; validation et
contrôle visuel du PDF ; absence de nouvelle génération pendant le transfert ;
un seul envoi accepté et nettoyage du compte temporaire. Les prévisualisations
restent disponibles. Les horodatages et la transcription ne constituent pas une
mesure phonétique de la synchronisation labiale ni une garantie esthétique.

## Après une mise à jour

Le timer `kchat-regression-check.timer` compare les empreintes de KChat, Hermes,
des configurations du profil et de cette recette toutes les deux minutes. Les
démarrages des services KChat/Hermes réveillent aussi le contrôle. Il attend cinq
minutes sans changement de fichiers, des services disponibles et aucune
conversation KChat existante en cours. Il ne redémarre aucun moteur ni service
de production.

Une empreinte stable est testée une seule fois. Un changement pendant le test
donne `STALE` ; un échec reste signalé au lieu d'être remplacé par un succès.
Un résultat `DEFERRED` est réessayé plus tard, sans démarrer une génération.
Un compte de recette ne peut pas envoyer d'email, changer de destinataire,
envoyer un autre fichier ou effectuer un deuxième envoi. Le garde-fou est armé
uniquement après validation du PDF ; les autres comptes ne sont pas affectés.

## Rapports et limites du feu vert

Configuration privée : `/home/arnaud/HERMES/kchat-data/regression/config.json`.
Le numéro est lu à chaque exécution dans le profil opérateur ; aucun numéro ou
jeton n'est conservé dans la configuration de source.

Les résultats et médias sont sous `kchat-data/regression/runs/`. `latest.json`
donne le dernier état ; `versions.json` garde le résultat par empreinte.
Les événements diffusés et la trace des outils sont conservés aussi lorsque
KChat interrompt une étape : un échec de génération ne disparaît pas du rapport.
`status` ne renvoie un feu vert et le code de sortie zéro que si l'empreinte
actuelle a passé le test complet. Un échec du test ne coupe pas la production
et n'annule pas une mise à jour en place ; il interdit de considérer la recette
comme validée pour la démo. Ce n'est pas un mécanisme de rollback.

```sh
systemctl --user status kchat-regression-check.timer
journalctl --user -u kchat-regression-check.service
tail -n 50 /home/arnaud/HERMES/kchat-data/regression/watcher.log
```

Pour une pipeline de déploiement, ajouter `kchat-regression run --full` après
l'activation et utiliser son code de sortie. Les déploiements manuels sont
également détectés par empreinte. Si une mise à jour supprime le garde-fou du
compte de recette, le précontrôle bloque avant tout envoi : réinstaller le
crochet après revue de la nouvelle version, plutôt que contourner le contrôle.

Les validations de référence précédentes sont dans
`experiments/demo-chain-20261120/final-audit.json` ; le nouveau pilote ne dépend
ni de cette conversation, ni de ses identifiants de fichiers, ni des PID ou des
identifiants Docker de cette exécution historique.

## Vérifier le pilote

Depuis `/home/arnaud/HERMES/ops/kchat-regression` :

```sh
PYTHONPATH=/home/arnaud/HERMES/tools/kchat:/home/arnaud/HERMES/tools/kchat/tests:/home/arnaud/.hermes/hermes-agent /home/arnaud/HERMES/.venv/bin/python -m unittest discover -s tests -v
```

Ces tests utilisent des comptes et transports simulés. Le parcours `--full`
reste la validation réelle des moteurs, du document et du transfert WhatsApp.

## Boucle PDF corrigée le 20 novembre 2026

La demande de PDF du premier essai citait le portrait et sa vidéo. KChat
sélectionnait d'abord le profil documentaire direct, puis le remplaçait par le
profil média à raisonnement long. Hermes a détecté une répétition dans ce
raisonnement avant le premier appel à `kchat_document` et interrompu le tour.

La priorité documentaire est désormais conservée, même lorsque la demande cite
des médias. Le correctif minimal est archivé dans
`repairs/pdf-profile-precedence.patch`. Les créations de portraits et de vidéos
gardent leur profil précédent. Le contrôle de routage est exécuté avant chaque
parcours réel : si une mise à jour réintroduit ce défaut, aucune génération ni
tentative d'envoi ne commence. L'arrêt après validation du PDF est également
testé en simulant une défaillance ultérieure du modèle. Ce correctif supprime
ce conflit ; il ne constitue pas une garantie contre toute panne de modèle.

PowerPoint template selection, owner isolation, real style resources and empty
comparison columns are covered by test_powerpoint_profile.py. The preflight
also checks focused vision against good and broken layouts in the managed Hermes
runtime. Recipe tests and local LTX engine source changes now participate in the
version fingerprint; ordinary output/media files do not.

## PowerPoint and focused visual checks

The document contract gate now includes named PowerPoint selection, original media/layout preservation, empty comparison columns, owner isolation and final-version attachment handling. The managed vision check must accept a readable synthetic slide and reject a deliberately overlapping/clipped one. Fingerprints also cover contract tests and installed LTX engine code; a change to video inference can no longer inherit an old validation.

The required chat-contract precheck also includes long LTX videos: 14/21/28-second routing, foreground handoff, French/English replies, job ownership, checkpoint recovery, cancellation and one final attachment even when another reply overlaps completion. Synthetic HD media verify that missing sound is blocked unless silence was requested. These checks do not regenerate long GPU videos on every update. Real HD image/audio continuation samples and their measurements are kept privately.
