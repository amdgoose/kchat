# Latence des créations de sites avec Qwen4 — 13 décembre 2026

La demande Pac-Man observée a duré environ 19 min 24 s. Le premier appel
moteur a consacré 12 min 37 s à sa réflexion avant son premier outil :
environ 22 998 tokens de raisonnement, recomptés avec le tokenizer installé.
Le site a ensuite nécessité une correction JavaScript, puis des contrôles.

## Réglage retenu

Pour Qwen4-35B-A3B, les tours de site web et les suites Pac-Man/Tetris utilisent
le niveau natif `reasoning_effort=low`, avec un garde-fou de 8 192 tokens de
réflexion par appel. La réflexion reste active. La capacité de sortie des
fichiers et des arguments d'outils ne change pas. Les autres tâches conservent
leur politique ; les documents et les réponses directes sont exclus.

L'essai initial d'un plafond global à 2 048 a été rejeté : le test complet
synthétique a écrasé un fichier JavaScript par une ébauche et n'a pas terminé
avant son arrêt à sept minutes. Ce résultat ne démontre pas à lui seul que le
plafond causait le défaut, mais ne justifie pas son activation générale.

## Validation

Le second essai a utilisé les mêmes mots de demande sur un compte temporaire,
via Hermes et les outils KChat, avec les options retenues. Il a créé, publié et
contrôlé le site en environ 351,7 s. La première réflexion a atteint le garde-fou
à 8 192 tokens ; la limite n'est donc pas une garantie de réponse instantanée.
Le compte, ses connexions, son historique et son site de test ont été supprimés.
Aucun message n'a été envoyé à un tiers.

Dans un navigateur isolé sous la politique réelle du site : démarrage, clavier,
score, pause, collisions, perte de vie, fantômes vulnérables, niveau suivant et
rejouer réussissent. Les 270 cellules alimentaires sont atteignables. Les
fonctions testées sont inchangées ; des accesseurs ont seulement été ajoutés
à une copie de test pour contrôler leur état interne.

Les 19 tests de routage, profils, documents et premier affichage passent.

Ces durées ne constituent PAS un A/B apparié : la conversation d'origine était
longue, le test était neuf, les contextes injectés différaient et le moteur
servait également une autre réponse. Aucun gain chiffré imputable au seul
réglage, ni équivalence générale de qualité avec Qwen3.6, n'est affirmé.

Les preuves et essais rejetés sont conservés dans le répertoire privé
`experiments/pacman-delay-20261213`. Ne pas publier les transcriptions privées.

## Résumé d'historique — correctif complémentaire

Une compression d'historique a aussi été observée durant plusieurs minutes
pendant la correction du labyrinthe. Cette voie auxiliaire utilisait toujours
l'ancien alias Qwen3.6, désormais servi par Qwen4, sans réglage de réflexion
explicite. Le profil KChat pointe maintenant explicitement vers Qwen4 et désactive
la réflexion pour cette seule tâche de résumé. Aucun plafond supplémentaire de
sortie de résumé n'a été ajouté. Le réglage est relu à chaque appel auxiliaire.

Test via le vrai client auxiliaire Hermes et le profil configuré : entrée
synthétique de 25 745 tokens, environ 5,5 s, zéro token de réflexion, onze faits
et contraintes conservés. Une première comparaison littérale rejetait trois
paraphrases/variantes typographiques ; la revue sémantique et le second essai
les confirment. Cela ne prouve pas une fidélité universelle des futurs résumés.

## Contrôles après déploiement

Le redémarrage de l'interface a attendu zéro réponse active. Le moteur Qwen4 et
LTX n'ont pas été redémarrés. La publication d'une page Bonjour depuis le vrai
KChat s'est terminée en 15,2 s ; le compte temporaire et son site ont été supprimés.
Le nouveau Pac-Man publié par KChat a été vérifié séparément dans un navigateur :
grille 28x31, 244 aliments atteignables, clavier, score, pause et traversée
continue du tunnel dans les deux sens, sans erreur JavaScript.
