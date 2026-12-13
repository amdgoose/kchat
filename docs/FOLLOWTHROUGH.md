# Livrables issus d’un script — 13 décembre 2026

Deux demandes réelles (image d’une fractale puis PPTX avec le script, l’image et
les explications) finissaient par [SILENT], traduit en réponse vide dans KChat.
Le détecteur de code seul repérait « script » même lorsqu’il était une donnée
source de l’image ou de la présentation ; il envoyait tool_choice=none.
Un second contrôle de livraison classait également l’image comme du code et
refusait son export. Les décisions utilisent maintenant l’objet demandé avant
les références au code d’entrée. Un script demandé pour produire une image
reste bien une demande de code ; une image demandée à partir d’un script reste
une demande d’image. Les restrictions d’envoi externe ne changent pas.

Une réponse vide/silencieuse sans fichier ne devient plus un message assistant
vide considéré terminé. Pour une demande d’image/document, une affirmation
explicite de pièce jointe sans fichier réel est également signalée comme échec.
Un fichier réel sans texte reçoit une légende dans la langue du tour.

Validation : 41 tests de routage, contrat de livraison, documents et streaming.
Le premier essai réel a révélé le contrôle d’export erroné et reste archivé.
Après correction du web ET du service d’outils, le même test réel a produit le
PNG attendu en 16,6 s : dimensions 64x48 et pixels RGB exacts 12,34,56. Le compte
et ses fichiers temporaires ont été supprimés. Aucun envoi externe de test.

La demande réelle de PPTX a été reprise sans ajouter de message utilisateur à
l’interface. La première version ne contenait qu’un extrait et a été complétée
par KChat à partir d’une copie exacte du script. Le fichier livré a 13 slides,
intègre l’image originale octet pour octet et toutes les lignes du programme.
Les limites géométriques des objets ont été contrôlées ; aucun rendu Office
n’était disponible sur l’hôte, donc aucune validation visuelle exhaustive n’est
affirmée. Les deux messages assistant initialement vides ont reçu leurs vrais
fichiers récupérés, avec une indication de récupération pour l’image.

Les preuves et versions rejetées sont dans le répertoire privé
experiments/request-followthrough-20261213 ; ne pas publier les transcriptions.
