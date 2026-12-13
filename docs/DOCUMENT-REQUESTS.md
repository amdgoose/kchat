# Demandes de documents naturelles — 13 décembre 2026

Déployé dans KChat. Les demandes de PDF, Excel et PowerPoint sont maintenant interprétées avec un vocabulaire commun au contrat du tour, au choix des outils et au profil de génération. Le correctif Word précédent est conservé.

## Reconnaissance

- PDF : `PDF`, `pfd`, `pdff`, sélection courte « en pfd ».
- Excel/XLSX : Excel, tableur, classeur, feuille de calcul, spreadsheet, workbook, xls/xlsx ; fautes simples comme exel, excle, spreasheet et xslx.
- PowerPoint/PPTX : PowerPoint, power point, présentation, diaporama, diapo/slide, slide deck/show, ppt/pptx ; fautes simples comme powepoint, powerpiont, présentaton et ppxt.
- Quelques fautes de verbes en début de demande, par exemple « Fai moi un pfd », « Can you craete an exel » ou « Please wrtie a slide deck », sont corrigées uniquement pour le routage.
- Les formulations sans impératif, comme « Un fichier Excel avec ces ventes » et « A slide deck about RAM », sont aussi prises en charge.

La demande d'origine reste intacte. La normalisation ne réécrit pas le contenu du document, les valeurs, les destinataires, les références de modèles ou le dialogue demandé. Les mots longs de format acceptent une seule insertion, suppression, substitution ou transposition ; les sigles courts ont une petite liste explicite pour éviter de transformer « PDG » ou « XML » en format de fichier.

Les questions sur les formats, les négations, les citations, le code fourni comme donnée et les anciennes demandes ne deviennent pas des demandes de génération ni d'envoi externe. Un script demandé pour produire un PDF reste du code ; un PDF demandé avec du code reste un document. Les nouvelles tâches ne récupèrent pas un ancien format ou un ancien envoi WhatsApp. Le réglage de réflexion rapide Qwen4 est conservé.

## Création et livraison

Une consigne courte fournit le format compris et le bon chemin de création. PDF/Word/Excel passent par `kchat_document`, avec le contenu complet. PowerPoint passe par la création de présentation puis un vrai export PPTX ; aucun appel `kchat_document(format="pptx")`, que cet outil ne prend pas en charge, n'est encouragé. Les modèles privés PowerPoint sélectionnés continuent de s'appliquer.

Les premiers essais Excel ont révélé un défaut supplémentaire : un tableau fourni par le modèle sans sa ligne Markdown de séparation était conservé comme paragraphe, puis placé dans une cellule. Pour XLSX, les tableaux à séparateurs `|`, clairement rectangulaires et dépourvus de cette seule ligne, sont maintenant reconnus avant la mise en page. Les cellules et les valeurs ne sont pas changées. Les tableaux valides, le code, les barres échappées et les cas ambigus ont leurs tests. Les chaînes de cellules restent protégées contre une interprétation spontanée comme formule.

## Résultats réels dans KChat

Six demandes avec fautes, via le vrai Hermes et les vrais outils, sur un compte temporaire. Interface réglée sur français pour vérifier aussi le passage à l'anglais.

| Format | Français | Anglais | Contrôles |
|---|---:|---:|---|
| PDF | 6,28 s | 6,46 s | Téléchargement réel, réouverture PDF, texte et page présents |
| XLSX | 4,72 s | 4,72 s | Réouverture Excel, trois paires produit/quantité dans les bonnes lignes et colonnes |
| PPTX | 23,22 s | 13,68 s | Réouverture du package, trois diapositives et contenu RAM/VRAM/stockage présents |

Les six réponses ont la langue attendue et un fichier du bon type est joint. Ce sont des mesures individuelles de petits documents sans recherche Web, pas des garanties de durée. La vérification PPTX porte sur la structure et le texte ; aucun rendu visuel exhaustif Office n'est affirmé.

84 tests passent sur les fichiers déployés : vocabulaire et fautes, routage, négations, questions, code/document, profils, streaming, structure Excel, rendu PDF et idempotence. La dernière extension aux demandes nominales conserve exactement le routage des six demandes réelles réussies ; ces cas ont été comparés avant/après et les tests de routage de l'interface repassent.

## Déploiement et nettoyage

Fichiers applicatifs : nouveau `document_requests.py`, adaptations de `turn_policy.py`, `inline_code.py`, `app.py` et `document_agent.py`, plus `test_document_requests.py`.

Les redémarrages des services web et outils ont attendu la fin des réponses actives, notamment la correction du casse-brique de l'utilisateur. Qwen4, sa configuration de réflexion rapide et LTX ne sont pas modifiés ni redémarrés. Les services sont actifs. Aucun message externe de test n'a été envoyé.

Les comptes, connexions, conversations et fichiers associés aux essais ont été supprimés. Les copies synthétiques et traces d'essai restent dans le répertoire privé `experiments/document-intents-20261213`. Les premiers échecs et un essai interrompu avant chargement du correctif Excel sont conservés comme preuves d'essai, sans les compter comme succès. Les sauvegardes applicatives permettent une restauration ciblée après attente des réponses actives.
