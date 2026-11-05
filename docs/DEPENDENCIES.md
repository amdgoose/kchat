# Dépendances et services externes

## Hermes et modèle

Moteur externe : `https://github.com/NousResearch/hermes-agent`, révision de référence `09fbc27a4a9380d44d0ceda51f4da03fa27b18b8`, Python 3.12. Le serveur d’origine possède également des adaptations de voix et d’affichage de son dashboard personnel ; elles ne sont pas des sources KChat et ne sont pas appliquées par ce dépôt.

KChat ne contient ni Hermes, ni les poids du modèle, ni les clés fournisseur. Il lit le modèle administré dans `hermes_home/config.yaml`. Configurer d’abord ce modèle dans Hermes et vérifier qu’il prend en charge les outils. Le moteur de vision auxiliaire et les fournisseurs Web se configurent aussi dans Hermes. Les capacités de plugins utilisées sont définies dans `plugins/kchat_account/plugin.yaml`.

## Email

SMTP avec STARTTLS, paramètres `EMAIL_ADDRESS`, `EMAIL_PASSWORD`, `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT` dans `<root>/mail.env`. Ce service est nécessaire à l’activation des comptes. Le même transport sert aux récupérations de mot de passe et aux envois demandés.

## WhatsApp

Le pont local déjà authentifié est une dépendance distincte. Le code KChat appelle son API loopback :

- `POST /send` avec `chatId` au format `<indicatif_et_numéro>@s.whatsapp.net` et `message`.
- Pour les médias, consulter la fonction `send_whatsapp` de `account_tools.py` pour les champs et le chemin `/send-media` attendus.

Le pont doit lire le fichier privé référencé sur le même serveur et maintenir sa propre connexion WhatsApp. Son état de connexion et ses clés ne doivent pas être déposés sur GitHub. Régler `whatsapp_url` dans le fichier de déploiement. La récupération par téléphone exige sa vérification préalable dans le profil KChat.

## Images locales

`image_url` vise un service HTTP local, initialement FLUX : `POST /generate` avec `prompt`, `aspect` et éventuellement `image_path`. La réponse JSON doit fournir `file_path`, un fichier image réellement créé dans `<hermes_home>/generated-images` ou un autre répertoire explicitement autorisé dans `account_tools.MEDIA_ROOTS`.

Les modèles, le serveur d’inférence GPU et ses poids doivent être installés séparément. Le portrait officiel, s’il est souhaité, est fourni localement à `<hermes_home>/generated-images/identity/khassoum-official.png` ; il n’est pas distribué dans ce dépôt. Adapter aussi l’URL publique du portrait si cet outil est utilisé.

## Vidéos locales

`integrations/video_client.py` est inclus. Il utilise `gradio_client` vers `video_url`, initialement LTX-2.5 Studio sur le port 7862. Le contrat attendu est l’API Gradio `/generate` avec les paramètres : prompt, image de départ facultative, résolution `HD · 1280 × 768`, 161 images, 24 fps, seed -1, force 0.8. Le premier résultat désigne le fichier vidéo. L’adaptateur copie la sortie dans `<hermes_home>/generated-videos`.

Le service GPU et ses modèles restent des dépendances externes. Un autre serveur vidéo nécessite une adaptation de cet adaptateur, pas seulement un changement de port. La référence image est stockée par session et transmise effectivement pour une animation.

## OCR, documents et navigateur

OCR entièrement local : Tesseract (fra/eng/spa/deu), Poppler et antiword. Bibliothèques Python épinglées dans `requirements.txt`. La recherche RAG utilise SQLite FTS5/BM25 ; aucun service vectoriel externe n’est requis.

Le navigateur et l’exécution privée utilisent l’image `kchat-private-tools:application-pipeline-v8`, construite depuis `sandbox/Dockerfile` après génération de l'archive de code Hermes avec `deploy/package_runtime.py`. Les dépendances du runtime sont épinglées dans `sandbox/runtime-requirements.txt`. Les workers et le résolveur DNS sont ceux de l'image déployée. Un proxy contrôlé et le DNS privé autorisent uniquement les destinations publiques ; les réseaux privés et métadonnées sont bloqués. Ne pas publier le port du broker ni monter les données personnelles de l’hôte dans ces conteneurs.

Les documents PDF utilisent ReportLab et PyMuPDF ; la validation visuelle des pages et celle des images recherchées nécessitent le moteur de vision auxiliaire configuré dans Hermes. Les formats Word/Excel sont produits avec python-docx/openpyxl. Le contrôle visuel ne remplace pas la vérification des faits contenus dans les sources.

Le rendu PDF 1.1 gère les emojis avec Pillow et la police système facultative `fonts-noto-color-emoji`. Sans cette police, un libellé Unicode lisible remplace le symbole. La vérification de contenu tolère les retours à la ligne dans les identifiants techniques tout en conservant les contrôles de texte manquant, de géométrie, de liens et de rendu visuel.

## Création d'applications
Le runtime Applications préinstalle Rust/Cargo (1.85.1 sur l'image de référence), cc/make, musl-tools, file, Python et Node.js/npm. Les versions d'une reconstruction dépendent des paquets de la distribution de base. Les dépendances additionnelles restent soumises au proxy public et aux versions des compilateurs.
Les comptes disposent de 3 Gio de RAM, 2 CPU et 768 Mio de /workspace temporaire exécutable. TMPDIR=/workspace/.tmp et CARGO_TARGET_DIR=/workspace/.build/cargo permettent la compilation sans rendre /tmp exécutable. Les répertoires .build, .tmp, target, node_modules et caches Cargo registry/git sont exclus de la persistance ; les sources, fichiers de verrouillage et livrables dist restent privés et persistés dans les limites du compte. Les exécutables restaurés conservent uniquement les droits privés nécessaires.
Pour Ubuntu, livrer les sources et préciser l'architecture. Une compilation statique d'un petit programme Rust peut éviter une dépendance à la glibc Debian ; vérifier réellement la liaison. Les bibliothèques graphiques natives, Windows/macOS et les paquets mobiles nécessitent leurs chaînes de compilation propres. KChat ne dispose pas d'un bureau Ubuntu interactif pour valider une fenêtre native.
Test de runtime (exécuter dans l'image privée, avec /workspace et /tmp montés comme le broker) : python /opt/test_application_runtime.py, après montage de sandbox/test_application_runtime.py en lecture seule dans /opt. Ce test compile réellement Rust, lance le binaire, contrôle la liaison statique, la persistance des droits et l'exclusion des caches.

Le profil KChat autorise 60 itérations d’outils par tour afin de terminer la compilation, les corrections et la livraison. Le délai gateway_timeout reste un délai d’inactivité, pas une garantie de durée totale ; la génération de gros projets avec Qwen peut prendre plusieurs minutes. Les tests applicatifs doivent vérifier les échanges HTTP/JSON et les interactions de l’interface, pas seulement la compilation.

Playwright utilise par défaut le Chromium système via des alias installés dans /opt/playwright ; PLAYWRIGHT_BROWSERS_PATH est transmis aux outils privés. Aucun téléchargement de navigateur n’est requis dans un compte. Le runtime initialise TMPDIR avant toute navigation et inclut la police Noto Color Emoji. Le test de runtime couvre aussi le lancement Playwright sans executable_path et une interaction réelle.

La commande privée `python /opt/application_build.py --project /workspace/projet --static` finalise un paquet Rust : tests, compilation, résolution des vrais chemins Cargo, contrôle de liaison et ZIP sources + README + binaires. Elle exclut caches et fichiers privés usuels, conserve les droits exécutables et refuse les archives supérieures à 20 Mio. Elle ne prétend pas valider l'interface et n'est pas une obligation exclusive pour les autres langages. Retirer --static si une dépendance native exige une liaison dynamique et documenter alors ses bibliothèques.
Validation applicative : projet démineur écrit puis corrigé par Qwen à partir de retours de tests, 13 tests Rust réussis, grille/premier clic/drapeau/nouvelle partie vérifiés indépendamment sous Chromium, lancement du binaire et requête HTTP sous Ubuntu 24.04. Le binaire du ZIP réellement joint par KChat correspond exactement au binaire testé. La première tentative complète a atteint l'ancienne limite de 30 itérations ; la reprise a demandé des corrections guidées. Ces contrôles ne garantissent pas qu'un projet arbitraire sera correct en une seule demande.

## Binaires Windows
La cible Windows disponible est x86_64-pc-windows-gnu. Rust officiel 1.85.1 hôte et bibliothèques standard Linux/Windows sont installés ensemble depuis static.rust-lang.org, après contrôle SHA-256 de chaque archive officielle. Le linker est MinGW-w64 POSIX. Le moteur Qwen est inchangé.
Commande : `python /opt/application_build.py --project /workspace/projet --platform windows`. Le ZIP `projet-windows-x86_64.zip` contient sources, .exe dans dist/windows-x86_64, README-WINDOWS.txt et BUILD-INFO.json. `--platform linux --static` produit un ZIP séparé. Les anciens binaires d'autres plateformes ne sont pas empaquetés. Les DLL Windows système sont inspectées ; des DLL additionnelles non fournies provoquent une erreur explicite, au lieu de livrer un fichier incomplet.
Le helper lance les tests Linux et compile les tests Windows sans les exécuter. Il ne prétend pas avoir testé Windows ni l'interface. Wine est volontairement absent du runtime final : sa validation a échoué à l'initialisation dans ce conteneur. Une vérification native Windows doit être effectuée séparément.
Validation de référence : cinq tests du runtime privé réussis ; démineur compilé en PE x86_64 sans DLL tierce, ses treize tests unitaires exécutés avec succès sur un vrai poste Windows, démarrage masqué du .exe avec --no-browser et vérifications HTTP de grille, premier clic sûr, dix mines, drapeau et redémarrage. Aucun test de fenêtre Windows n'est revendiqué. Les binaires de démonstration et les données de comptes ne sont pas dans Git.
Source de référence de la cible : https://doc.rust-lang.org/rustc/platform-support/windows-gnu.html

## Applications Windows desktop natives
Le runtime fournit `/opt/desktop_scaffold.py --project /workspace/projet --template counter` (base générique modifiable) et `--template minesweeper` (démineur natif). Sources Rust sans dépendances Cargo : logique métier distincte du backend Win32, fenêtre autonome, contrôles Windows, aucun serveur ni navigateur. Les modèles sont Windows uniquement ; Linux permet les tests métier mais ne fournit pas leur interface graphique. Pour Ubuntu choisir un autre backend natif.
Construire et empaqueter avec `/opt/application_build.py --project /workspace/projet --platform windows --desktop`. Le mode desktop exige un descripteur desktop.json, le sous-système PE Windows GUI, les imports CreateWindowEx et GetMessage/PeekMessage. Ces contrôles détectent un lanceur console/web mais ne constituent pas un test visuel ni une garantie de toutes les fonctionnalités d'une application arbitraire. Le rapport inclut interface et ne revendique pas une exécution UI. Exporter le ZIP retourné avec kchat_workspace.
Validation : trois tests d'intégration du runtime (deux modèles compilés, protection des chemins et fichiers existants, faux desktop console rejeté) ; huit tests du moteur de démineur exécutés sur Windows ; vraie fenêtre vérifiée sur Windows par premier clic sûr, propagation, mode drapeau et nouvelle partie. Les binaires de démonstration restent exclus de Git.

Le parcours Qwen réel dans KChat a été testé depuis une demande naturelle de démineur desktop Windows jusqu'au téléchargement authentifié du ZIP : vrai PE GUI, sources et BUILD-INFO native-desktop. Une ambiguïté de schéma faisait envoyer file=chemin au lieu de path=chemin ; le broker normalise cet alias d'export et refuse les chemins contradictoires ou absents. Le champ file d'import reste un identifiant de pièce jointe du compte. Le contrôle safe_path du worker reste obligatoire et inchangé. Quatre tests ciblés et un test réel de construction/export avec alias, téléchargement et refus de /etc/passwd et ../outside.zip sont passés. Aucun message email/WhatsApp n'a été envoyé par les tests.

## Canvas natif et Tetris Windows
Le modèle `desktop_scaffold.py --template canvas` fournit une vraie fenêtre Win32 avec clavier, timer 40 ms, dessin GDI en double tampon et contrôles conditionnels Windows dans native_canvas.rs. Les modèles métier utilisent CanvasApplication (title, key, tick, draw), Canvas.rect et Canvas.text. Le moteur reste testable sous Linux. Le modèle `--template tetris` ajoute un jeu complet testé : grille 10×20, sept pièces, rotation, collision, effacement de lignes contiguës, score/niveau/vitesse, aperçu, ombre, pause et redémarrage. C'est un modèle préimplémenté modifiable, pas une garantie que Qwen sait écrire n'importe quelle application sans erreurs. Le meilleur score est conservé en mémoire durant l'exécution uniquement.
La demande Tetris initiale avait produit un projet incohérent (cible Cargo supprimée, imports Win32 non protégés, signatures erronées, règles de jeu défectueuses). La correction apporte un backend réutilisable et un modèle complet, préserve les anciennes sources du compte, et évite de réécrire le moteur pour une demande standard. Un essai Qwen depuis le canvas vide restait trop long et sujet aux erreurs ; il a été arrêté. Le nouvel essai naturel avec le modèle complet a compilé et exporté un vrai ZIP natif dans KChat en 31,6 secondes, téléchargement authentifié compris. Aucun envoi email/WhatsApp.
Le build détecte désormais un [[bin]].path absent avant compilation et explique l'isolation conditionnelle Windows lors d'un échec des tests hôte. Quatre tests d'intégration couvrent le canvas, la cible Cargo absente, le modèle Tetris et son packaging ; quatorze tests métier du jeu ont aussi passé sur un vrai Windows. Le processus GUI réparé a créé une fenêtre Windows détectée ; la capture Computer Use a expiré, donc aucun contrôle visuel ou test clavier Windows n'est revendiqué. Les binaires, sauvegardes privées et historiques des comptes sont exclus de Git.

## Parcours générique de création d’applications Windows

Une demande naturelle de création d’application Windows dans le chat utilise un parcours dédié `kchat_application`, avec Qwen et le fournisseur configuré. Il ne dépend pas d’un modèle de jeu particulier. Le backend Win32 et l’entrée du programme restent immuables ; Qwen produit la logique métier Rust, ses tests et le README. Les callbacks clavier, caractères, souris, déplacement, molette et timer sont documentés dans chaque appel de génération, de correction et de revue.

Le serveur crée un projet privé neuf, compile les tests Linux, vérifie leur résultat, compile les tests Windows et le vrai exécutable Windows, vérifie son sous-système graphique et ses imports, puis demande une revue fonctionnelle indépendante. Les scénarios de cette revue rejouent les callbacks du même modèle Rust et ses commandes de dessin sous Linux ; ils contrôlent le contenu initial, les changements d’image et les textes attendus. Ce rejeu ne constitue pas une exécution native de l’interface sur Windows. Un échec déclenche des modifications ciblées par lignes avec conservation des diagnostics précédents, dans une limite de douze tentatives et quinze minutes. Une réparation qui casse une version compilée et testée est annulée avant la prochaine tentative. Un échec final ne livre aucun ancien fichier ni binaire non validé.

L’archive privée exportée après validation contient les sources, README, BUILD-INFO et le `.exe` dans `dist/windows-x86_64`. Aucun envoi email/WhatsApp ni publication automatique. Le dossier métier est limité à ses propres sources ; les chemins, dépendances et marqueurs de propriété sont vérifiés. Le code généré tourne uniquement dans le conteneur privé habituel du compte.

Le raisonnement Qwen est limité par requête (`thinking_token_budget=2048`) pour réserver des tokens au code et aux modifications. Cette option a été vérifiée avec le vLLM installé. Le modèle et le serveur GPU ne changent pas. Les corrections ne garantissent pas que toute demande arbitraire produira une application sans défaut ; seuls les contrôles réellement exécutés sont annoncés.

Tests de régression : routage direct du chat, propriété des demandes, isolation des sources, réparation de compilation, export idempotent, annulation de requête modèle, modifications numérotées, contrat SDK reçu lors des corrections et normalisation des scénarios. Les tests privés du runtime couvrent compilation croisée, diagnostics d’assertion, packaging, callbacks et détection d’un rendu masqué malgré une compilation réussie.

Les scénarios peuvent utiliser `B libellé`, `TYPE texte` et `KEY ENTER/BACKSPACE/ESCAPE/SPACE`. Le contrôleur résout les boutons dans les commandes de dessin du cadre initial réel et rejoue les vrais callbacks ; il ne demande plus au modèle de deviner leurs coordonnées. TYPE/KEY rejouent keydown et WM_CHAR. Cinq tests du runtime couvrent ce comportement, y compris deux libellés identiques dans un résultat et un bouton.
Le champ `text_region` limite les assertions à la zone réelle du résultat : les libellés du clavier ne peuvent pas valider un résultat incorrect. La revue doit couvrir la saisie clavier lorsque la demande humaine la requiert, et un contrôle serveur refuse les scénarios qui omettent cette modalité. Validation : 171 tests serveur et cinq tests runtime passent.

Les anciens diagnostics de compilation/test résolus restent dans le rapport privé mais ne sont plus réinjectés comme contraintes actives dans les réparations. La source numérotée courante, les exigences humaines et le dernier diagnostic priment ; les défauts fonctionnels précédents restent disponibles pour éviter une régression. Cela évite de réintroduire une ancienne assertion erronée à la place de corriger une interaction.
Les scénarios de revue utilisent des objets JSON typés (bouton, saisie, touche, déplacement, molette), convertis par le serveur avant le rejeu. Un calcul complet sans clic souris est obligatoire pour vérifier le clavier d’une calculatrice. Les assertions numériques excluent les correspondances partielles : 146 ou -46 ne valident pas un résultat attendu de 46.
Validation de bout en bout avec Qwen : fractale Mandelbrot et calculatrice générées depuis des demandes naturelles, compilation Windows GUI, export du ZIP et téléchargement authentifié réussis. Le rejeu vérifie zoom/déplacement de la fractale, quatre opérations de calcul entièrement au clavier, erreurs et remise à zéro à la souris. Les quatre tests métier de la fractale et les huit de la calculatrice ont également passé sur un vrai Windows. Aucune exécution visuelle native de la fenêtre Windows n’est revendiquée.

La mise à jour Projets/suivi/partage réutilise httpx, PyYAML et SQLite déjà présents. Le service sémantique local est optionnel et se configure dans un fichier privé. Les recettes navigateur utilisent Playwright/Chromium. Les tests Lua facultatifs utilisent lupa, installé uniquement dans un environnement de test.
