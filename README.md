# KChat — Khassoum Corporation

Interface web privée et multi-utilisateur utilisant le moteur **Hermes Agent**. Le dépôt contient les sources de KChat, son interface, ses outils privés, son extension d’administration Hermes, ses adaptateurs média, les tests et les outils de préparation d’une installation sur un autre serveur.

## Fonctions

- Inscription avec validation email de 10 minutes ; profil, mot de passe, récupération email ou WhatsApp vérifié.
- Chat en continu, pièces jointes et glisser-déposer, historique privé, tableaux Markdown, statistiques et occupation du contexte.
- Cinq thèmes, couleurs personnalisables, français/anglais/espagnol/allemand.
- Bibliothèque de 500 Mo par compte, arborescence, OCR local Tesseract, recherche documentaire SQLite FTS5 sur les documents sélectionnés.
- Mémoire et historique par compte ; navigateur Chromium et exécution de code dans des conteneurs isolés.
- Images et vidéos par adaptateurs vers les services GPU locaux ; email, WhatsApp et publication de sites statiques par compte.
- Sous-agents Hermes et tâches autonomes programmées, rappels, gestion par langage naturel.
- Section **Comptes KChat** dans Hermes pour l’administrateur : liste, suppression des données et réinitialisation de mot de passe.

Les comptes ont des sessions, données, souvenirs et programmations distincts. Le modèle reste choisi par l’administrateur. Les identifiants du profil personnel de l’administrateur ne sont pas distribués aux comptes KChat.

## Installation sur un autre serveur

Lire **[INSTALLATION.md](docs/INSTALLATION.md)**, puis copier `deploy/deployment.example.toml` vers `deployment.toml` et adapter les chemins/domaines. Le préparateur génère un dossier distinct avec le code configuré, les services et Nginx ; il ne modifie aucun service existant.

```bash
python3 deploy/prepare.py --config deployment.toml --output build/new-server
```

**Hermes est une dépendance externe**, comme le modèle d’IA, les moteurs GPU et le pont WhatsApp. Le dépôt ne contient ni leurs poids, ni leurs comptes connectés. Les versions et contrats d’intégration sont détaillés dans [DEPENDENCIES.md](docs/DEPENDENCIES.md).

Pour transférer les utilisateurs et leurs documents, suivre [MIGRATION.md](docs/MIGRATION.md). Une nouvelle installation démarre sans compte ni conversation.

## Organisation

| Dossier/fichier | Rôle |
| --- | --- |
| `app.py`, `features.py` | Authentification, chat, stockage privé et RAG |
| `static/` | Interface complète et Markdown embarqué |
| `account_tools.py`, `personal_tools.py`, `agent_jobs.py` | Identité, mémoire, rappels, envois et travaux autonomes |
| `sandbox/`, `sandbox_service.py` | Navigateurs et scripts isolés par compte/exécution |
| `plugins/kchat_account/` | Outils exposés au profil Hermes KChat |
| `hermes_admin/` | Extension de gestion des comptes dans Hermes |
| `integrations/` | Adaptateurs de référence image et vidéo |
| `deploy/` | Configuration, préparation et activation sur un serveur neuf |
| `legacy/` | Installateurs historiques du serveur d’origine, conservés comme référence ; ne pas exécuter pour une nouvelle installation |
| `test_*.py`, `test_*.cjs` | Régressions backend et interface |

## Vérification

Depuis un environnement Linux disposant de Hermes et des dépendances :

```bash
PYTHONPATH=/chemin/hermes-agent python -m unittest discover -p 'test_*.py'
python -m unittest discover -s deploy -p 'test_*.py'
node test_frontend.cjs
node test_markdown.cjs
```

Les tests backend utilisent une base temporaire et des transports simulés. Les essais réels du serveur de référence ont aussi couvert deux comptes indépendants, deux sous-agents, les fichiers, une tâche exécutée après redémarrage, la récurrence et l’annulation.

## Données et droits

Aucun mot de passe, jeton API, fichier `.env`, compte, historique, document utilisateur ou média généré n’est inclus. Les valeurs de connexion sont configurées séparément sur le serveur. Les exemples de domaines et d’identifiants ne sont pas des secrets.

Le code KChat est conservé dans ce dépôt privé pour Khassoum Corporation ; aucune licence de diffusion publique supplémentaire n’est accordée ici. Les composants tiers gardent leurs licences : notamment Markdown-it (`static/vendor/markdown-it.LICENSE`) et Hermes dans son dépôt propre.
