# Continuité des plans mobiles — 25 novembre 2026

Un plan de présentation avec un zoom finissait en gros plan, puis repartait
au cadrage large au raccord suivant. Le keyframe complet de l'image d'origine,
ajouté pour limiter la dégradation des portraits longs, imposait aussi l'ancienne
composition. Le supprimer seul était insuffisant : le contexte Retake pouvait
encore s'écarter du cadrage au début de la partie régénérée.

Pour les nouvelles vidéos parlantes mobiles, le profil
`previous-final-frame-v1` combine les 25 images et le son du dernier tronçon
avec sa véritable dernière image, extraite de son média normalisé de 168 images.
L'image guide la frontière de génération, au numéro 25 du média Retake, avec une
force de 1. Elle ne contraint plus la fin de chaque prolongement au cadre de
l'ouverture. Chaque appel utilise le précédent immédiat, y compris le troisième.
Les portraits explicitement fixes conservent le guide d'origine plus doux.

Le nouvel endpoint privé partage la file sérialisée LTX. Son empreinte de
requête est distincte ; les anciens endpoints et empreintes restent compatibles.
Un manifeste existant conserve le profil et les paramètres admis à la reprise.
Sans actions spécifiques demandées par tronçon, les continuations héritent de
la scène déjà visible et ne répètent plus la mise en scène d'ouverture. Les
actions spécifiques explicites restent conservées. Les prompts demandent de
poursuivre pose, cadrage, trajectoire et geste, sans réinstaller le plan initial.

Les sept premières secondes du cas réel de 21 secondes ont été conservées
à l'identique comme entrée du montage. Les deux prolongements ont été refaits,
avec le même script anglais, le même découpage et les mêmes seeds. Les deux
raccords ont été examinés visuellement. Le montage FilmCraft reste de 504 images,
1280×768 à 24 i/s, avec audio natif LTX et deux fondus audio de 6 images.
Les vidéos et conversations privées restent hors du dépôt.

Validation : 77 tests isolés ; extraction de la dernière image, maintien du
contexte AV, position et force du guide, restauration du pipeline en cas
d'erreur, distinction des caches, chaîne des précédents immédiats, droits et
livraison. L'attachement corrigé est ajouté sans supprimer l'original ni
contourner le quota ; sa lecture partielle authentifiée est vérifiée.

Ce test couvre les deux raccords du cas de 21 secondes. Il ne garantit pas
l'absence de dérive des détails pendant 140 secondes, une diction parfaite ou
des logos exacts. L'utilisateur conserve le jugement sur la qualité. Aucun
traitement SoundCraft, remplacement de voix ou ralentissement audio n'est activé.
