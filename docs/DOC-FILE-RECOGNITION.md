# Création Word « doc file » — 13 décembre 2026

Correctif déployé dans KChat ; demande d'origine récupérée et fichier réellement joint.

## Cause

La demande anglaise « for sure can you write me a doc file where the is the AMD good points against Nvidia ? » a bien conduit Qwen4 à appeler `kchat_document(format="docx")` deux fois. Les deux appels étaient refusés par `turn_policy.guard_document` avant toute création : `explicit_formats` reconnaissait `docx` et `Word`, mais pas `doc file`. Le contrat du tour déclarait donc une liste de formats vide. La disponibilité des applications Craft ne supprimait pas ce refus préalable de KChat.

## Changement

`turn_policy.explicit_formats` normalise maintenant les expressions courantes `doc file`, `docfile`, `fichier doc`, `fichier au format doc`, `.doc` et « a doc » vers le format Word pris en charge, DOCX. Le fichier produit garde l'extension `.docx` ; aucun binaire DOC ancien n'est simulé en renommant un fichier.

Les mêmes limites de tâche, négations, citations et blocs de code s'appliquent ensuite. Les formes anglaises de demande de code générateur et de simple question sur les formats sont également reconnues. Une nouvelle demande Word n'hérite pas d'un ancien PDF ni d'un ancien envoi WhatsApp. Le réglage Qwen4 rapide reste inchangé.

Seuls `turn_policy.py` et le nouveau test `test_doc_alias.py` sont déployés. Les services web et outils ont été redémarrés après vérification de zéro réponse et zéro tâche de fond actives. Les identifiants de démarrage du moteur Qwen4 et de LTX, ainsi que les empreintes des configurations moteur et réflexion, sont restés identiques.

## Validation

- 51 tests passent sur les fichiers déployés : alias Word, routage réel vers le profil document, outils disponibles, négations, code demandé comme livrable, format non hérité, absence d'envoi externe, documents, streaming et réflexion rapide.
- Même demande exacte dans le vrai KChat, sur compte temporaire : DOCX livré en 13,83 s ; un appel de création réussi, aucun refus, réponse en anglais malgré une interface réglée sur français. Fichier téléchargé par l'API du compte, archive Office rouverte, XML valide, texte AMD/Nvidia non vide. Aucun envoi externe. Compte et fichiers de test supprimés.
- Demande d'origine reprise via Hermes, sans nouvelle demande utilisateur artificielle dans l'interface : DOCX exporté en 12,93 s, 38 196 octets, texte rouverts et empreinte vérifiée contre le rapport de création. Un nouveau message assistant de récupération contient la pièce jointe dans la même conversation. L'ancien message d'échec est conservé.
- La récupération convertit le brouillon anglais que KChat avait déjà préparé ; aucune nouvelle vérification indépendante de ses affirmations commerciales n'est revendiquée. Le contrôle Office porte sur la structure et le contenu ; aucun rendu visuel exhaustif n'est revendiqué.
- Le premier lancement de tests avait importé le module de compte avant la configuration de la base temporaire, entraînant des erreurs d'isolation. L'ordre des imports a été corrigé. Une préférence de ton orpheline créée par cet essai a été identifiée et supprimée ; aucun compte utilisateur réel ne lui correspondait. Les 51 tests finaux passent avec l'isolation attendue.

Preuves serveur privées : `experiments/doccraft-failure-20261213/{deployment,live-result,recovery-result,final-result}.json`. Sauvegarde applicative : `production-before-doc-alias/turn_policy.py`. Ne pas publier les transcriptions privées. Le fichier récupéré est aussi disponible localement sous `AMD-vs-Nvidia.docx`.
