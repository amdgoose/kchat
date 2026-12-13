# KChat — Projets, suivi et partage

Version du 5 novembre 2026.

## Guide utilisateur

### Attente et suivi des réponses

Le chat traite trois demandes simultanément. Les suivantes entrent dans une file
FIFO, avec une position visible et un bouton Arrêter. Une seule demande peut être
active ou en attente par compte. La file accepte 30 demandes en attente.

Les étapes affichées correspondent aux opérations réellement démarrées. Les
recherches Web, lectures de sources, calculs et créations de documents ont des
libellés distincts. Le survol de la durée indique le temps dans la file, le délai
avant le premier texte visible et la durée totale. Ces mesures sont conservées
pour chaque nouvelle réponse. Les anciennes conversations restent lisibles.

Une connexion interrompue peut laisser la réponse continuer côté serveur. Ouvrir
la conversation permet de retrouver le résultat enregistré. La file en mémoire
est interrompue lors d’un redémarrage du service et les demandes ne sont pas
rejouées automatiquement.

### Retours sur les réponses

Les boutons 👍 et 👎 apparaissent sous les réponses enregistrées. Le retour peut
être modifié. Un second clic sur 👍 retire ce vote. Les motifs disponibles sont
Incorrect, Trop lent, Demande mal comprise, Fichier inutilisable et Autre.
Une précision facultative de 1 000 caractères peut accompagner le retour.

Un retour appartient au propriétaire de la conversation. Il reste disponible
après rechargement et disparaît avec la réponse ou le compte. Le vote enregistré
n’entraîne aucune modification automatique du modèle ou de ses paramètres.

### Projets

Le sélecteur Projet et le bouton Gérer les projets se trouvent au-dessus du
champ de saisie. Un projet comporte un nom, des consignes et une sélection de
documents de la bibliothèque. Les documents sélectionnés sont utilisés à chaque
tour des conversations du projet, en plus des documents explicitement choisis.

Pour rattacher une conversation existante, l’ouvrir puis choisir son projet dans
le sélecteur. Pour commencer un travail, ouvrir le projet et choisir Nouvelle
conversation dans ce projet. La fiche réunit les conversations, les documents
consultables et les livrables encore disponibles.

Supprimer un projet détache ses conversations. Les conversations et fichiers
restent dans le compte. Les consignes de projet s’appliquent aux prochaines
demandes. Une réponse déjà en cours conserve le contexte préparé pour son tour.

### Recherche et lecture documentaire

Recherche ciblée combine BM25/FTS5 et les représentations sémantiques locales de
Qwen3-Embedding-0.6B. La fusion utilise Reciprocal Rank Fusion. Seuls les passages
des documents sélectionnés, appartenant au compte, participent au classement.
Le service d’embeddings est local. Aucun document n’est envoyé à un fournisseur
externe par cette fonction.

Les vecteurs sont mis en cache par passage, empreinte et modèle. Une requête
indexe jusqu’à 128 passages manquants, par lots de 32. L’indexation des grands
documents progresse lors des recherches suivantes. La recherche lexicale couvre
toute la sélection et reste disponible si le service sémantique échoue. Le
contexte indique la couverture de l’index sémantique.

Lecture complète parcourt tout le texte **extrait** des documents sélectionnés.
Jusqu’à 60 000 caractères de passages, le texte est fourni directement au modèle.
Au-delà, chaque partie est synthétisée puis les notes sont consolidées si
nécessaire. Les synthèses sont mises en cache par document, empreinte et modèle.
Le suivi indique le document et la partie en cours. Les sources signalent une
lecture complète et ouvrent un lecteur paginé de tous les passages extraits.

La lecture complète accepte au maximum 20 documents et 1,5 million de caractères
de passages. Elle peut prendre plusieurs minutes. Elle reste soumise aux bornes
d’import existantes, dont le million de caractères par document et les limites
PDF/OCR. Les pages sans texte reconnu et les extractions tronquées sont indiquées
dans le lecteur. Une synthèse intermédiaire reste une compression du contenu,
et ses références ne constituent pas des citations verbatim.

### Mémoire, tâches et rappels

Mon espace donne accès aux souvenirs du compte, aux tâches programmées et aux
rappels. Il permet d’ajouter ou de corriger un souvenir, de l’oublier, de suspendre
ou reprendre une programmation et de l’annuler. L’historique des exécutions des
tâches y est consultable. Les créations de rappels et de tâches restent possibles
en langage naturel dans le chat.

Ces contrôles utilisent les mêmes données et validations que les outils du chat.
Une livraison engagée garde les protections existantes contre les doublons. Une
reprise après une date ponctuelle passée nécessite une nouvelle programmation.

### Partager un résultat

Partager ouvre un aperçu de la réponse et une liste de ses pièces jointes.
Aucun fichier n’est coché initialement. Les liens expirent après 1, 7 ou 30 jours.
Toute personne qui dispose du lien peut lire cette réponse et télécharger les
fichiers explicitement cochés. Le partage ne publie pas la conversation entière.

Le texte est figé à la création du lien. Les liens peuvent être révoqués dans
Mon espace → Partages. Un compte peut avoir 100 liens actifs. La liste présente
d’abord les liens actifs puis les derniers liens expirés ou révoqués.

Le contenu est rendu en Markdown avec HTML échappé et images distantes désactivées.
Les téléchargements utilisent Content-Disposition attachment. Les réponses
publiques portent no-store, no-referrer et noindex. Seule l’empreinte du jeton
aléatoire de 256 bits est enregistrée. La suppression de la réponse ou du compte
invalide ses partages par les contraintes référentielles.

## Exploitation et migration

Les nouvelles tables SQLite sont créées avec CREATE TABLE IF NOT EXISTS au
démarrage. Les tables historiques gardent leurs colonnes. Les nouvelles relations
utilisent ON DELETE CASCADE. Les tests couvrent les conversations antérieures,
les suppressions et les contrôles d’accès entre propriétaires.

Le service Web doit conserver **un seul processus Uvicorn**. La file FIFO et la
limite par compte sont communes aux requêtes de ce processus. Plusieurs workers
nécessiteraient une file et des réservations partagées avant activation.

Le fichier privé `$KCHAT_DATA/search-provider.json`, mode 0600, configure le
service sémantique. Il contient les champs `url`, `model` et `key`. `url` désigne
la base compatible OpenAI du service local. Le chemin `/embeddings` est ajouté
par le client. Sans ce fichier, la recherche lexicale reste disponible. Les
sources, exemples et commits ne doivent contenir aucune valeur de clé réelle.

Avant déploiement, sauvegarder la base via sqlite3.Connection.backup, les sources
remplacées et la configuration nginx. Attendre la fin des conversations actives.
Déployer ensemble les modules Python et les fichiers static, puis redémarrer le
service Web. Vérifier /health et une conversation réelle. Le chargement du modèle
vLLM ne fait pas partie de cette migration.

Configurer nginx pour désactiver les journaux d’accès de `/s/`, y compris ceux
des téléchargements. Le reste des directives proxy de KChat s’applique à cette
location. Le journal d’accès Uvicorn filtre également les chemins de partage. Les collecteurs externes éventuels doivent également masquer ces URL.

En cas de retour à la version précédente, arrêter le service, remettre les sources
et nginx sauvegardés, valider nginx -t puis relancer. Les tables additives peuvent
rester présentes. Révoquer les liens actifs avant un retour arrière si cette
fonction doit être retirée durablement. Restaurer une base sauvegardée nécessite
de tenir compte des messages créés depuis cette sauvegarde.

## Vérifications

```sh
python -m pytest -q -rs
node tests/test_frontend.cjs
node tests/test_markdown.cjs
```

`test_product_suite.py` vérifie les projets et leurs contrôles d’accès, les
retours persistants, les opérations sur la mémoire et les rappels, la recherche
sémantique et son repli, la lecture de la fin des documents longs, les partages,
les pièces jointes choisies, l’expiration, la révocation et les suppressions.
Les tests asynchrones couvrent l’ordre FIFO, la capacité et l’annulation.

`qa/product_browser.py` utilise Chromium/Playwright avec deux comptes temporaires
préparés par l’opérateur. Il teste les parcours réels sur ordinateur et mobile,
le rendu Markdown public, l’isolation, les retours, la révocation et le changement
de langue. `qa/product_live.py` vérifie les consignes de projet avec le vrai modèle,
la lecture complète d’un document long et quatre requêtes simultanées. Son fichier
de préparation doit contenir quatre cookies temporaires et rester privé. Les
conversations natives de ces essais sont supprimées à la fin.

Les dossiers de données QA, cookies, clés, rapports privés et captures ne doivent
pas être ajoutés au dépôt. Les tests de transports ne doivent envoyer aucun email
ou WhatsApp à un utilisateur réel.

## Recette de cette version

Validation du 5 novembre 2026 sur le serveur existant et sur une copie isolée.

- 365 tests serveur et préparation d’installation réussis, avec 62 sous-tests. Les tests Lua ont été activés avec lupa 2.8 dans un répertoire QA isolé.
- Vérifications Node du frontend et du rendu Markdown réussies.
- Parcours Chromium réels sur ordinateur et mobile 390 px, dans les quatre langues, réussis sans erreur JavaScript.
- Projets, mémoire, rappels, retours persistants, partage anonyme et révocation vérifiés sur le site publié avec deux comptes temporaires distincts.
- Recherche sémantique vérifiée avec une question utilisant des synonymes.
- Qwen3.6-35B-A3B a appliqué les consignes du projet et retrouvé un fait à la fin d’un document de 40 passages après lecture complète.
- Quatre demandes réelles ont terminé, dont une après attente dans la file.
- Contrôles HTTPS depuis un poste extérieur réussis. Les comptes de recette en production et leurs données ont été supprimés après vérification.

Les tests `sandbox/test_*` visent le système de fichiers et les compilateurs de leur image Docker. Ils se lancent séparément dans cette image, et sont exclus de la commande de tests hôte par `pytest.ini`.

### Correction du rafraîchissement des retours

Le rafraîchissement automatique à cinq secondes reconstruit désormais les messages avec le même rendu que l’historique, incluant les boutons de retour et de partage ainsi que le vote enregistré. Le curseur de suivi avance dès la réponse terminée pour éviter une reconstruction inutile. Le test frontend couvre une nouvelle réponse en arrière-plan, un rafraîchissement sans changement et la réouverture de l’historique. `qa/feedback_refresh.py` vérifie deux réponses réelles, dont un tableau Markdown, deux cycles de rafraîchissement, la persistance du vote, l’absence de doublons et les vues ordinateur/mobile.

### Langue des réponses et disposition des contrôles

La langue de réponse est résolue pour chaque nouveau tour dans cet ordre : demande explicite du message courant, consigne de langue du projet, préférence de langue mémorisée la plus récente, puis langue choisie dans l’interface. Une question saisie en français ne force pas une réponse française. Sans souvenir de langue, les interfaces anglaise, espagnole et allemande donnent respectivement des réponses dans ces langues. Une exception ponctuelle ne change pas le souvenir. Oublier ce souvenir rétablit la langue de l’interface.

Les formulations courantes de préférence sont reconnues dans les souvenirs et les consignes. Une simple information comme « J’apprends l’espagnol » ou une citation de cours ne définit pas la langue des réponses. Les souvenirs restent des données du compte et ne donnent aucune autorisation d’action ou d’envoi. La langue sélectionnée est rappelée explicitement au tour courant afin que les anciens messages ne prolongent pas une exception. Le tutoiement ou vouvoiement règle le ton des réponses françaises, sans imposer le français. Les statuts et menus suivent la langue de l’interface.

Les contrôles Projet et Documents se trouvent sous la zone de saisie. Le modèle est affiché dans la barre inférieure et ne se répète plus à côté des boutons de retour et de partage.

Recette : 372 tests serveur et 66 sous-tests, treize réponses réelles couvrant l’historique français, le souvenir espagnol, la nouvelle conversation, l’exception ponctuelle, l’oubli, l’isolation et les quatre langues d’interface. Les vues ordinateur/mobile vérifient la position des contrôles et l’unique libellé du modèle. Scripts de recette : `qa/memory_language_live.py` et `qa/product_layout_browser.py`.

Les treize scénarios ont également réussi sur le service de production. La recette navigateur passe sur le domaine HTTPS public en vues ordinateur et mobile, sans erreur JavaScript. Les comptes et conversations de recette ont été supprimés.

### Réduction de la latence hors moteur

Le cycle de vie SQLite de KChat conserve désormais le journal WAL entre les transactions. La mise à niveau contrôlée du runtime de hiserver permet aussi à Hermes de réactiver WAL avec une version SQLite corrigée. Les mesures, la recette et la procédure de retour arrière sont décrites dans [PERFORMANCE-2026-11.md](PERFORMANCE-2026-11.md).
