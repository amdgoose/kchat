# Suite ArtCraft pour KChat / Hermes

Les 15 applications supplémentaires sont installées dans le runtime privé,
aux côtés de WordCraft et DeckCraft. Le chemin `/tools/craft-pilot` est conservé
pour la compatibilité des espaces existants.

| Usage | Applications ajoutées |
| --- | --- |
| Documents et tableurs | PdfCraft, GridCraft, DesignCraft |
| Images, vectoriel et interfaces | PhotoCraft, VectorCraft, LightCraft, FigCraft |
| Audio, montage et animation | FilmCraft, EffectCraft, AniCraft, SoundCraft |
| CAD, textures et matériaux | CADCraft, TextureCraft, MaterialCraft |
| Rapports d’analyse | Craft Anything |

Les applications s’exécutent en mode headless dans le conteneur privé de chaque
compte, sans réseau direct ni périphérique GPU. Les outils de fenêtre sont
refusés par le validateur. Les modèles IA optionnels ne sont pas installés.
Craft Anything utilise `mcp --restricted`, sans exécution de programme,
pilotage d’appareil, capture de bureau ou navigation externe.

Le catalogue exposé à Hermes reste limité aux quatre outils de passerelle :
`craft_list_apps`, `craft_find_tools`, `craft_describe_tool`, `craft_call_tool`.
Les 934 outils applicatifs sont découverts à la demande. Chaque application
possède un guide KChat avec une recette issue des opérations réellement testées.
Les paramètres métier vont dans `arguments`. TextureCraft et MaterialCraft
exigent des chemins relatifs. SoundCraft exprime les positions numériques en
échantillons, pas en secondes.

Les sources et SHA-256 sont figés dans `release-manifest.json` sur le serveur ;
les archives ont été comparées aux sommes publiées par chaque dépôt officiel.
Le registre privé est migré de deux à 17 applications au prochain démarrage,
en conservant les autres serveurs MCP, les réglages et les guides personnalisés.
Les guides WordCraft/DeckCraft existants, dont les modèles AMD1, sont conservés.
Un choix utilisateur remplaçant une application gérée n’est pas écrasé.

## Vérification

Les 17 applications ont effectué de vraies opérations via la passerelle dans un
conteneur sans GPU. Les fichiers ont été rouverts ou contrôlés indépendamment :
conteneurs ZIP Office, formule Excel calculée à 38, PDF tourné à 90 degrés avec
texte conservé, SVG valides, PNG décodables et pixels attendus, textures
exportées, WAV d’une seconde avec signal non nul.

Deux essais passent par le vrai chat KChat, dans le même compte temporaire :
GridCraft crée un XLSX avec formule de somme ; PdfCraft corrige un PDF joint.
Les fichiers et la langue française sont contrôlés. Aucun envoi externe n’est
autorisé pour ce compte, qui est supprimé après les essais.

Le parcours post-mise-à-jour `kchat-regression` vérifie désormais aussi le
registre et la réponse MCP des 17 applications avant portrait, vidéo, PDF et
WhatsApp. La disponibilité d’un outil ne garantit pas toutes ses fonctions ou
la fidélité de tous les formats : les essais complets ci-dessus sont archivés,
et les fonctions nécessitant une fenêtre restent indisponibles sur ce serveur.

Les scripts et rapports de cette installation sont sous
`/home/arnaud/HERMES/experiments/artcraft-expansion-20261120` ; les sources
reviewables sont aussi archivées sous `ops/artcraft-mcp`. Les scripts de
déploiement contiennent les chemins de cette installation. Ils vérifient
l’absence de tâches actives et sauvegardent les espaces privés avant de
redémarrer uniquement KChat Web et son broker. Ils n’actualisent pas les deux
paquets WordCraft/DeckCraft et ne redémarrent aucun modèle.
