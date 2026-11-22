# LTX Atelier

Interface web française pour générer des vidéos avec **LTX-2.5**, à partir d’un texte, d’une image ou des deux. L’inférence s’exécute localement. Le serveur écoute sur `127.0.0.1:7860`.

## Fonctionnalités

- Prompt et image de départ facultative ; mouvement doux automatique pour une image seule.
- Formats paysage, portrait et carré, durée réglable, seed et fidélité à l’image.
- Lecture des MP4, bibliothèque locale et sauvegarde des paramètres.
- Arrêt du calcul et libération du processus GPU.
- Connexion Hugging Face et téléchargement reprenable des cinq composants officiels.
- Export SDR adapté à ROCm pour éviter la corruption observée lors de la conversion BF16 vers YUV.

## Configuration validée

Ubuntu/GNOME, Python 3.12, AMD Radeon AI PRO R9700 32 Go, environ 60 Go de RAM, ROCm et PyTorch 2.14.0+rocm7.2. Les dépendances sont verrouillées dans `uv.lock` pour Linux x86_64. D’autres configurations ne sont pas validées.

Prévoir environ **71 Go pour les modèles**, plus l’environnement Python et les vidéos. Le chargement des poids par couches depuis le disque limite la mémoire utilisée ; un SSD est recommandé. Le GPU sélectionné par défaut est `HIP_VISIBLE_DEVICES=0`.

## Installation avec uv

Installer [uv](https://docs.astral.sh/uv/getting-started/installation/), Git et un pilote ROCm compatible, puis cloner ce dépôt dans un sous-répertoire de `~/HOME` :

```bash
cd ~/HOME/ltx25-studio
./install.sh
./start.sh
```

Ouvrir **http://127.0.0.1:7860**.

`install.sh` récupère le moteur officiel dans le dossier voisin `../ltx25-source` à la révision `a95ab856bf29407b6b066ede0abe1846050db56c`. Il retire uniquement les index CUDA du manifeste de `ltx-core`, afin d’utiliser les index ROCm de ce projet. Le code du moteur n’est pas modifié. Un dossier source existant à une autre révision est refusé.

Dans **Installation**, accepter les conditions d’accès sur [la page du modèle](https://huggingface.co/Lightricks/LTX-2.5), enregistrer un token HF en lecture, puis télécharger les composants. La session du navigateur ne connecte pas automatiquement le client Python.

Les générations utilisent `HF_HUB_OFFLINE=1` et `TRANSFORMERS_OFFLINE=1`. Hugging Face intervient pour l’authentification et le téléchargement des modèles ; les prompts et images ne lui sont pas envoyés pour l’inférence. Le token est enregistré par le client Hugging Face dans son emplacement utilisateur habituel, hors du dépôt.

## Utilisation

Dans **Créer**, saisir un prompt et/ou une image, choisir le format et le nombre d’images, puis générer. À 24 i/s, 81 images correspondent à environ 3,4 secondes. Utiliser une description anglaise précise pour améliorer le suivi des consignes. La qualité et le respect du texte ne sont pas garantis, notamment pour les logos et les scènes complexes.

Le mode image seule utilise un prompt générique de mouvement doux. Le moteur est LTX-2.5 distilled, avec encodeur Gemma 4, VAE vidéo convolutionnel officiel, VAE audio et upscaler spatial. Le pipeline utilise deux étapes ; les dimensions sont multiples de 64 et le nombre d’images vaut 8n + 1.

Résultats : `outputs/<date-identifiant>/video.mp4`, `parameters.json`, `generation.log` et l’image source éventuelle. Ces données restent locales et sont ignorées par Git.

## Raccourcis GNOME facultatifs

```bash
python3 install-shortcuts.py
```

Cette commande installe deux raccourcis sur le bureau et configure le service utilisateur `ltx25-studio.service` pour cette copie du projet. Elle remplace une configuration existante portant ce nom.

- **Lancer** démarre le serveur et ouvre le navigateur.
- **Arreter** coupe le serveur et ses générations en cours, en conservant les fichiers déjà enregistrés.

Fermer l’onglet n’arrête pas le serveur. Le service ne démarre pas automatiquement à l’ouverture de session.

```bash
systemctl --user status ltx25-studio.service
journalctl --user -u ltx25-studio.service
```

## Tests et limites de validation

```bash
uv run --no-sync python -m pytest -q
```

Les tests couvrent les paramètres et l’export de 81 images BF16 non contiguës en deux blocs. Des générations locales texte-vers-vidéo et image-vers-vidéo de 9 images ont été validées. Ces tests courts ne mesurent pas la qualité de longues séquences ou les performances en HD.

Un défaut de conversion MP4 a ensuite été identifié sur des clips longs : les images brutes étaient normales, mais l’export produisait des mosaïques magenta/vertes. `video_export.py` convertit désormais les images RGB en float32 sur CPU avant la conversion FFmpeg. La réparation a été vérifiée sur les 81 images d’un clip réel. Le respect du prompt est un problème distinct de la validité technique du fichier.

## Dépendances et modèles

Le moteur et les poids ne sont pas inclus dans ce dépôt. Voir [THIRD_PARTY.md](THIRD_PARTY.md). Aucun token, modèle, vidéo ou environnement virtuel n’est versionné.
