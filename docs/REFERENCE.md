# Version de référence

Sources issues du KChat en service, rassemblées le 28 septembre 2026. Les installateurs historiques sont conservés dans `legacy/` pour retrouver l’organisation initiale ; leurs chemins ne doivent pas être utilisés tels quels sur une nouvelle machine.

Le conditionnement GitHub ajoute les dépendances explicites, les adaptateurs `media_context.py` et `video_client.py` auparavant externes, leur chargement local, un générateur de configuration de déploiement, les services/Nginx et la documentation. Il ne modifie pas le KChat actuellement en production.

Hermes externe : `NousResearch/hermes-agent`, commit `09fbc27a4a9380d44d0ceda51f4da03fa27b18b8`. Les fichiers `requirements.txt` et `sandbox/Dockerfile` donnent les versions des bibliothèques utilisées. Les dépendances GPU, SMTP et WhatsApp se configurent séparément.

Validation fonctionnelle précédente : 83 tests backend et essais réels sur deux comptes temporaires couvrant mémoire, navigateur, fichiers, délégation, exécution programmée après redémarrage, récurrence et annulation. Les tests de préparation vérifient en plus les chemins/domaines/ports alternatifs et le refus d’écraser une installation existante.

Limites connues : le RAG est lexical (FTS5/BM25), les contenus du modèle ne sont pas garantis exacts, les sous-agents sont limités à deux simultanés et les tâches programmées à une exécution simultanée, avec quinze minutes minimum entre occurrences. Les nouvelles installations doivent valider les services externes et les permissions locales avant ouverture au public.
