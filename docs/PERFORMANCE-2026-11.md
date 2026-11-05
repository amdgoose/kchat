# Latence hors moteur — 5 novembre 2026

La correction réduit le temps hors vLLM sur les deux tours de suivi mesurés en
production de **2,76–3,06 s à 1,17–1,30 s**. Ce petit échantillon vérifie la
correction ; il ne constitue ni un percentile de charge ni un engagement de latence.

## Causes observées

Les spans instrumentés sur une copie isolée attribuent environ 1,6–2,2 secondes
par tour aux validations et fermetures des connexions SQLite KChat. Chaque accès
utilise sa propre connexion ; lorsque la dernière ferme, SQLite effectue le
checkpoint et supprime le journal WAL. Sur le stockage Btrfs du serveur, cette
répétition de synchronisations est coûteuse.

La base native Hermes utilisait en outre le journal DELETE. Ce repli était
volontaire : le runtime Python embarquait SQLite 3.50.4 et Hermes protège cette
version contre le bug WAL-reset. Il ne fallait donc pas forcer WAL dans la
configuration. Le correctif officiel de ce bug est décrit dans les
[notes SQLite 3.51.3](https://sqlite.org/releaselog/3_51_3.html) et la
[documentation WAL](https://sqlite.org/wal.html#walresetbug).

## Modification

Le lifespan FastAPI conserve une connexion ouverte pendant la vie du processus.
Elle ne garde aucune transaction ni aucun curseur de lecture actif. Les accès
continuent d'utiliser des connexions et transactions indépendantes ; le keeper
évite simplement de redevenir le dernier client à chaque requête. À l'arrêt, sa
fermeture permet le nettoyage normal du WAL. Les checkpoints automatiques restent
actifs à 1 000 pages et `synchronous=FULL` reste conservé.

Sur hiserver, le runtime a été remplacé par un autre build de **CPython 3.12.13**,
avec **SQLite 3.53.1**. Les 318 distributions Python installées sont identiques
avant et après (empreinte des noms/versions inchangée). Hermes active alors WAL
par son mécanisme normal, sans contourner sa protection. Le modèle, le prompt,
le raisonnement et les réglages d'inférence ne changent pas.

Ce changement de runtime est une opération d'exploitation distincte du petit
correctif Python du dépôt. Mettre seulement `app.py` à jour ne corrige pas la
version SQLite embarquée par Python. Vérifier `sqlite3.sqlite_version` dans le
runtime exact des services, pas uniquement la version de l'exécutable `sqlite3`.

## Mesures de production

Chaque essai est un calcul identique dans une conversation réutilisée, avec les
outils réels et environ 23–24 k tokens d'entrée. Les sondes sont séquentielles,
attendent une fenêtre sans trafic et cèdent la place aux utilisateurs. Le coût
hors moteur est le temps HTTP complet moins l'incrément de la métrique cumulée
`vllm:e2e_request_latency_seconds_sum`. Les tours ci-dessous ont chacun exactement
un appel vLLM et aucune attente dans sa file.

| Tour | Avant : total / vLLM / hors moteur | Après : total / vLLM / hors moteur |
|---|---|---|
| Suivi 1 | 5,446 / 2,684 / **2,762 s** | 3,177 / 1,878 / **1,299 s** |
| Suivi 2 | 4,241 / 1,176 / **3,065 s** | 2,334 / 1,164 / **1,169 s** |

La moyenne hors moteur de ces deux mesures diminue de 2,913 à 1,234 seconde,
soit environ **58 %**. La durée totale varie avec le nombre de tokens de
raisonnement générés. Le premier message garde un coût de préparation supérieur ;
la génération du titre ajoute aussi un appel modèle, ce qui exclut ce tour de la
comparaison simple ci-dessus. Il reste donc un coût hors moteur à examiner si une
optimisation supplémentaire devient nécessaire.

## Validation avant bascule

- 376 tests KChat réussis et 66 sous-tests, dont quatre nouveaux tests du cycle de
  vie de la base : visibilité des commits, rollback, écritures concurrentes et
  checkpoint sans lecteur bloquant.
- 56 tests Hermes réussis sur le runtime SQLite, la protection WAL-reset et le repli
  de journalisation ; suites Node frontend et Markdown réussies.
- Copies cohérentes des bases réelles : intégrité, clés étrangères, nombres de
  lignes et index FTS vérifiés avec le runtime candidat, sans exporter les données.
- Recette réelle isolée : souvenir espagnol, langue d'interface sans souvenir,
  pièce jointe synthétique, vote persistant, création et téléchargement d'un PDF,
  refus du téléchargement sans authentification.
- Retour arrière répété sur une copie : WAL checkpointé avec le runtime corrigé,
  conversion vers DELETE hors ligne, puis réouverture avec l'ancien runtime.
  Les écritures faites après la bascule sont conservées.

## Bascule et retour arrière

Un relais temporaire local, testé sur le streaming, les cookies multiples, le
corps des requêtes et l'absence de rejeu, fait patienter les nouvelles requêtes.
Les connexions KChat des anciens workers nginx sont d'abord laissées finir.
La passerelle passe en drain réversible ; le compteur réel doit indiquer zéro
tâche active, et les travaux KChat ainsi que la file vLLM doivent être vides.

Tous les processus susceptibles d'ouvrir les bases natives sont ensuite arrêtés
proprement : KChat Web, son courtier d'outils, le dashboard Hermes et la passerelle.
Une vérification des descripteurs empêche la promotion si un autre détenteur de
base subsiste. Les sauvegardes SQLite cohérentes sont rafraîchies à cet instant.
Le runtime et `app.py` sont remplacés, les services démarrent, puis la santé et les
connexions des plateformes sont contrôlées avant de libérer les requêtes.

La fenêtre de retenue a duré environ **24 secondes**. Les 120 contrôles HTTPS
externes effectués pendant l'opération ont tous reçu HTTP 200 ; l'un a attendu la
fin de cette fenêtre. Les PID de vLLM et du service vision sont restés identiques.

Pour revenir à l'ancien runtime, arrêter tous les clients des bases, utiliser le
runtime SQLite corrigé pour `wal_checkpoint(TRUNCATE)`, puis rétablir hors ligne
les modes de journalisation d'origine avant de restaurer le runtime et les
sources. Ne pas ouvrir une base WAL avec l'ancien runtime vulnérable et ne pas
écraser les bases par les sauvegardes si de nouveaux messages ont été créés.

La recette fonctionnelle a aussi réussi après déploiement : mémoire, langue, pièce jointe, vote et PDF privé. Les comptes et conversations de recette ont été supprimés ; les 16 comptes réels sont conservés.

Les scripts, sauvegardes, cookies et traces de recette restent dans le dossier
d'exploitation privé. Aucun secret ni contenu utilisateur n'est ajouté au dépôt.
