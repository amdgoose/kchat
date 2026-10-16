# Version de référence

Sources issues du KChat en service, mises à jour le 16 octobre 2026. `snapshot.json` identifie le runtime déployé et la révision Hermes. Les installateurs historiques sont conservés dans `legacy/` pour retrouver l’organisation initiale ; leurs chemins ne doivent pas être utilisés tels quels sur une nouvelle machine.

Le conditionnement GitHub ajoute les dépendances explicites, les adaptateurs `media_context.py` et `video_client.py` auparavant externes, leur chargement local, un générateur de configuration de déploiement, les services/Nginx et la documentation. Il ne modifie pas le KChat actuellement en production.

Hermes externe : `NousResearch/hermes-agent`, commit `09fbc27a4a9380d44d0ceda51f4da03fa27b18b8`. Les fichiers `requirements.txt` et `sandbox/Dockerfile` donnent les versions des bibliothèques utilisées. Les dépendances GPU, SMTP et WhatsApp se configurent séparément.

Validation de cette copie : 149 tests backend sur une application relocalisée avec profil et base temporaires, deux contrôles de préparation sur chemins alternatifs, tests frontend et Markdown, audit des sources sans secret détecté et export du runtime Hermes depuis les seuls fichiers suivis par Git. Le PDF, les images et les transports sont testés avec fichiers synthétiques et fournisseurs simulés. Aucun service de production n'a été redémarré pour cette copie ; la construction complète de l'image sur un second serveur reste à valider.

Limites connues : le RAG est lexical (FTS5/BM25), les contenus du modèle ne sont pas garantis exacts, les sous-agents sont limités à deux simultanés et les tâches programmées à une exécution simultanée, avec quinze minutes minimum entre occurrences. Les nouvelles installations doivent valider les services externes et les permissions locales avant ouverture au public.
