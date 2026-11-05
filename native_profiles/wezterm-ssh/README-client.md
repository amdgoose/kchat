# KChat SSH pour Windows

Interface native WezTerm, sans navigateur embarqué. Démarrer avec
`Start-KChat-SSH.vbs` (double-clic, sans fenêtre console), ou
`wezterm-gui.exe --config-file kchat.lua start` depuis ce dossier.

- Ctrl+Maj+N : ajouter un profil SSH (nom, hôte, utilisateur et port).
- Ctrl+Maj+S : rechercher une session et l'ouvrir dans un nouvel onglet.
- Ctrl+Maj+T : ouvrir un autre onglet dans le domaine courant.
- Ctrl+Maj+W : fermer un onglet, avec confirmation.
- Ctrl+Maj+C / V : copier / coller.
- Ctrl+Tab / Ctrl+Maj+Tab : passer entre les onglets (raccourcis WezTerm).

Les profils sont enregistrés dans `sessions.json` à côté de `kchat.lua`.
Extraire dans un dossier où l'utilisateur peut écrire. Pour modifier ou supprimer
un profil, éditer ce JSON ; la configuration est rechargée automatiquement.
Les hôtes de `%USERPROFILE%\.ssh\config` sont également proposés.
La connexion est en SSH simple : rien à installer sur le serveur distant.

Ne stocker aucun mot de passe, clé privée ni passphrase dans les profils.
L'authentification et la vérification de la clé du serveur utilisent WezTerm
sur le PC de l'utilisateur. Ne pas désactiver la vérification des clés d'hôte.

Cette première version personnalise WezTerm ; elle conserve son moteur,
ses exécutables et ses attributions. Aucun X11, RDP ou SFTP graphique ajouté.
Le ZIP contient la configuration et le manifeste de reconstruction ; les sources
Rust amont sont récupérées au commit exact indiqué dans `project.json`.
La compilation ne prouve pas une connexion SSH ni la recette visuelle : suivre
la procédure de recette fournie avec le worker sur deux serveurs de test.
