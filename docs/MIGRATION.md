# Réinstallation et transfert des données

**Le dépôt est une sauvegarde du logiciel, pas des comptes utilisateurs.** Une installation neuve démarre vide. Les données doivent être transférées séparément, chiffrées et hors GitHub, uniquement si vous voulez retrouver les comptes existants.

## Éléments à sauvegarder

- Répertoire KChat `data/` complet : SQLite, pièces jointes et clés du broker/administration.
- Les états privés du runtime Hermes sont aussi conservés dans la table `account_runtime_states` de la base KChat. Ces archives binaires contiennent le profil propre à chaque compte et doivent rester dans la sauvegarde privée, hors Git. Ne pas les traiter comme des pièces jointes publiques.
- Profil Hermes KChat complet : configuration, `.env`, `state.db`, sessions et plugins. Ne pas copier le profil personnel d’un autre utilisateur.
- `media/` : références d’images liées aux conversations.
- Sites publiés et médias générés appartenant aux comptes ; conserver les chemins nécessaires ou prévoir leur migration.
- Fichier SMTP et paramètres des services locaux, à conserver dans un coffre privé.
- Paramètres du modèle et providers indispensables au nouveau serveur, sans mélanger les mémoires et comptes de l’administration.
- État des exécutions durables de Hermes : son journal peut être partagé entre profils ; ne transférer que les entrées KChat nécessaires et ne pas écraser celui d’un serveur existant.

Sur le serveur d’origine, les chemins sont ceux indiqués dans les installateurs historiques de `legacy/`. Sur une installation préparée, lire `deployment.json`.

## Procédure

1. Choisir une fenêtre de maintenance. Attendre les chats et livraisons en cours. Suspendre les tâches programmées et arrêter les services KChat avant la copie finale. Empêcher de nouvelles requêtes sur l’ancien domaine.
2. Sauvegarder SQLite avec l’API de sauvegarde SQLite ou un outil compatible WAL. Ne pas copier seulement le fichier `.sqlite3` pendant des écritures ; conserver les fichiers et la base dans un état cohérent.
3. Installer et tester d’abord la nouvelle machine avec des comptes temporaires. Pour restaurer, arrêter ses services et travailler sur une copie des sauvegardes.
4. Restaurer données et profil KChat avec permissions privées. Les chemins absolus dans les origines de médias, les références d’images et les réglages provider doivent être adaptés si l’arborescence change. Vérifier chaque chemin avant toute suppression de compte. La migration de ces données n’est pas automatisée par `prepare.py`, qui ne transforme que les sources et configurations de déploiement.
5. Réassocier les services SMTP/WhatsApp/GPU à cette machine, recharger le profil KChat, puis démarrer les services. **Ne pas faire tourner simultanément deux planificateurs sur une copie des mêmes comptes**, sous peine de doublons.
6. Vérifier les historiques, documents, droits entre deux comptes, sites, mot de passe et canaux. Reprendre explicitement les tâches suspendues seulement après ce contrôle. Une exécution interrompue ou une livraison incertaine ne doit pas être rejouée automatiquement.
7. Basculer les DNS. Révoquer les anciennes connexions si nécessaire et garder une sauvegarde privée vérifiée pour revenir en arrière.

Les messages déjà envoyés chez les destinataires et les sauvegardes externes ont leur propre conservation. Ils ne sont pas effacés par la suppression d’un compte dans la base active.
