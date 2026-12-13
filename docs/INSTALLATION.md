# Installer KChat sur un nouveau serveur

Cette procédure concerne une **installation neuve** sur Linux avec systemd utilisateur. Elle conserve le moteur Hermes et prépare un profil KChat séparé. Les scripts `legacy/` décrivent l’ancienne machine et ne doivent pas être exécutés ici.

## 1. Prérequis

- Ubuntu/Debian récent, Python **3.12**, Git, Docker Engine et Nginx.
- Un utilisateur de service non root, ici `kchat`, autorisé à utiliser Docker. Le groupe Docker donne un accès privilégié à l’hôte : réserver ce compte au service.
- Trois domaines HTTPS distincts pour KChat, l’administration Hermes et les sites publiés.
- SMTP fonctionnel avec identifiants dédiés : l’inscription exige la livraison des liens de validation.
- Hermes installé et fonctionnel : modèle/provider configurés, passerelle multiplexant ses profils, API interne accessible uniquement sur loopback. Révision de référence : `09fbc27a4a9380d44d0ceda51f4da03fa27b18b8` du dépôt `NousResearch/hermes-agent`.

Installer les dépendances système (commande exécutée par l’administrateur du nouveau serveur) :

```bash
sudo apt-get update
sudo apt-get install -y python3-venv git nginx poppler-utils tesseract-ocr \
  tesseract-ocr-fra tesseract-ocr-eng tesseract-ocr-spa tesseract-ocr-deu \
  antiword fonts-dejavu-core nodejs
```

Installer Docker suivant la procédure de la distribution, puis vérifier `docker info` depuis le compte de service. Installer Hermes depuis son dépôt et suivre sa procédure officielle pour configurer le modèle et l’API. Si l’on vise la révision de référence, vérifier qu’elle est disponible dans le clone avant de la sélectionner ; ne pas réinitialiser une installation existante.

KChat attend notamment `POST /api/sessions`, le chat SSE et l’API durable `/v1/runs`, ainsi que les plugins utilisateur et le rechargement de profils. Une ancienne version Hermes ne fournissant pas ces API n’est pas compatible.

## 2. Sources et dépendances Python

Cloner ce dépôt avec le compte GitHub autorisé. Dans le même environnement virtuel que Hermes :

```bash
/home/kchat/hermes-agent/.venv/bin/python -m pip install -r requirements.txt
/home/kchat/hermes-agent/.venv/bin/python -m pip check
python3 deploy/package_runtime.py --hermes-repo /home/kchat/hermes-agent --output sandbox/core-runtime.tar
docker build -t kchat-private-tools:application-pipeline-v8 sandbox
```

Le générateur exporte uniquement les sources suivies par Git à la révision courante de Hermes, sans profil ni fichier local non suivi. Utiliser la révision de référence indiquée dans `snapshot.json`. L'archive générée et l'image Docker restent hors Git. Les skills officielles `skills/` et `optional-skills/` du clone Hermes sont montées en lecture seule au lancement des conteneurs ; vérifier leur présence.

Le profil utilise la recherche dynamique des outils avec les outils essentiels immédiatement disponibles. Appliquer cette extension compatible au clone Hermes utilisé par la passerelle, après inspection :

```bash
git -C /home/kchat/hermes-agent apply --check "$PWD/patches/hermes-tool-search-eager.patch"
git -C /home/kchat/hermes-agent apply "$PWD/patches/hermes-tool-search-eager.patch"
```

Si le patch est déjà appliqué, ne pas le réappliquer. L'activation vérifie la présence de cette extension. Redémarrer uniquement la passerelle Hermes après modification de son code lors d'une installation ; aucun changement du serveur de modèle n'est requis.

L’image Docker contient Chromium, Playwright, Python et les bibliothèques de production de documents. Aucun secret ni document utilisateur n’est inclus dans cette image. Les exécutions montent uniquement leur socket de proxy public et leur espace temporaire.

## 3. Préparer les paramètres

```bash
cp deploy/deployment.example.toml deployment.toml
```

Adapter tous les paramètres : `root`, `hermes_home`, `hermes_repo`, `python`, identifiant administrateur exact `admin_user`, trois domaines, ports et services locaux. L’API `upstream` doit viser le profil KChat du multiplexeur, généralement `http://127.0.0.1:8642/p/kchat`.

`hermes_home` est la racine de la passerelle existante, **pas** le répertoire du nouveau profil. Les chemins sont des chemins Linux absolus, sans espaces ni caractères de commande. Le moteur vidéo doit partager le système de fichiers avec son adaptateur.

```bash
python3 deploy/prepare.py --config deployment.toml --output build/new-server
```

Le dossier de sortie doit être vide. Il contient `app/`, `deployment.json`, `activate.py`, les deux services et `nginx.conf`. Les chemins, domaines, ports, destinataire de l’administration et consignes de `SOUL.md` y sont adaptés. Aucun compte ni clé n’est copié. Examiner le résultat avant activation.

## 4. SMTP et activation

Créer le répertoire racine configuré (exemple ci-dessous), puis remplir le fichier SMTP **sur le serveur**, jamais dans Git :

```bash
mkdir -p /home/kchat/KCHAT
cp deploy/mail.env.example /home/kchat/KCHAT/mail.env
chmod 600 /home/kchat/KCHAT/mail.env
```

Renseigner l’adresse, le mot de passe et le serveur SMTP. Le code utilise STARTTLS sur le port 587, ou TLS implicite sur le port 465.

```bash
/home/kchat/hermes-agent/.venv/bin/python build/new-server/activate.py
/home/kchat/hermes-agent/.venv/bin/python build/new-server/activate.py --apply --admin
```

Sans `--apply`, le script affiche seulement les destinations. Avec `--apply`, il refuse une application, des données ou un profil KChat déjà présents. Il génère des clés privées distinctes, crée la base vide et installe les unités utilisateur, **sans démarrer les services**. `--admin` est facultatif et installe l’extension d’administration, en sauvegardant d’abord la configuration principale Hermes.

Compléter `<hermes_home>/profiles/kchat/.env` avec les clés des fournisseurs IA et de recherche nécessaires. Elles ne sont volontairement pas reprises du profil personnel. Contrôler les presets copiés `providers.yaml` et `custom_providers.yaml` : leurs URL, chemins et références de secrets doivent convenir au nouveau serveur. Le fichier `.env` du nouveau profil reçoit sa propre clé `API_SERVER_KEY` ; ne jamais l’exposer dans Nginx ou dans l’interface.

Faire relire les profils et outils à la passerelle déjà en service :

```python
# Exécuter avec le Python de Hermes, en adaptant la racine.
from pathlib import Path
from gateway.control_socket import rescan_gateway_profiles, reload_gateway_plugins

home = Path('/home/kchat/.hermes')
rescan_gateway_profiles(home)
reload_gateway_plugins(home, profile_home=home / 'profiles/kchat')
```

Puis activer KChat et maintenir les services utilisateur après déconnexion :

```bash
sudo loginctl enable-linger kchat
systemctl --user enable --now kchat-web kchat-tools
curl --fail http://127.0.0.1:9120/health
curl --fail http://127.0.0.1:9121/health
```

Adapter les ports si modifiés. Pour l’extension **Comptes KChat**, recharger/redémarrer le service du **dashboard Hermes**, dont le nom dépend de l’installation. Il faut une session interactive `basic` avec l’identifiant `admin_user` configuré. Ne pas redémarrer le serveur de modèle pour cette opération.

## 5. HTTPS et sites publiés

Créer les DNS vers le nouveau serveur. Obtenir les certificats TLS pour les domaines KChat et sites (par exemple via Certbot), puis installer le `nginx.conf` généré dans un hôte dédié. Ne pas écraser un hôte existant. Valider avec `sudo nginx -t` avant rechargement.

Les sites statiques utilisent `<root>/sites`. Nginx doit pouvoir traverser les dossiers parents et lire les seuls sites publics ; accorder ces droits avec des ACL ou un groupe dédié. **Ne pas rendre lisibles les dossiers `data`, `media`, le profil Hermes ou le fichier SMTP.** Le domaine des sites doit rester séparé du domaine KChat. Garder la CSP `sandbox` fournie, sans `allow-same-origin`, et interdire le listing.

Les cookies KChat sont `Secure` : une simple URL HTTP distante ne suffit pas à tester la connexion. Les API du moteur, du navigateur, des scripts et des canaux restent sur `127.0.0.1` ; seul Nginx est exposé.

## 6. Services facultatifs et validation

Voir [DEPENDENCIES.md](DEPENDENCIES.md) pour WhatsApp, la vision, FLUX et LTX. Sans ces services, le chat, la bibliothèque et l’OCR peuvent fonctionner, mais les outils concernés échouent explicitement. Les poids GPU et sessions WhatsApp ne font pas partie du dépôt.

Valider sur un compte de test : inscription et réception du lien, connexion, chat, tableau, pièce jointe, PDF scanné et RAG, mémoire dans une seconde conversation, absence de cette mémoire dans un autre compte, navigateur, fichier exporté, tâche planifiée, suppression du compte et des fichiers. Tester les canaux uniquement vers vos propres coordonnées. Contrôler le site depuis un poste extérieur, certains serveurs ne pouvant pas joindre leur propre domaine public.

La préparation sur chemins alternatifs et la suite de régression sont testées ; un déploiement complet sur une seconde machine neuve reste à valider avec ses fournisseurs, DNS et secrets propres.
