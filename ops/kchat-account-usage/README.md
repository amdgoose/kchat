# Consommation cumulée du compte KChat

Le bas du composeur affiche les tokens cumulés du compte et un équivalent cloud
estimé en dollars américains. Ce cumul est distinct du contexte actif et du
dernier relevé de réponse. Il ne comporte pas de durée d'amortissement.

Le volet dépliable donne l'entrée, la sortie, le fournisseur de référence,
les tarifs, leur date de vérification et les limites de l'estimation. Les
libellés et les nombres suivent la langue d'interface (français, anglais,
espagnol, allemand). Le compteur est vérifié sur ordinateur et mobile.

## Calcul et conservation

Le compte est obtenu exclusivement par la session authentifiée. L'endpoint
`GET /api/usage` n'accepte aucun compte cible. Les relevés natifs Hermes sont
rattachés aux conversations et aux agents du compte, y compris leurs rotations
de compression. Les appels auxiliaires disponibles (titres, compression,
analyse, revue) sont inclus. Les appels directs consignés dans les rapports
documentaires et applicatifs sont aussi repris. Le raisonnement, déjà inclus
dans les tokens de sortie, n'est pas ajouté une deuxième fois.

Les tables `account_usage_bindings` et `account_usage_sources` conservent les
maximums observés par source, sans transcript. Un rafraîchissement ne facture
pas de nouveau les mêmes tokens. Un relevé est pris avant suppression d'une
conversation et après un tour, y compris interrompu. Les totaux survivent à la
suppression de conversations et au redémarrage du Web. Ils sont effacés lors
de la suppression du compte grâce aux clés étrangères.

La reprise porte sur l'historique et les mesures encore disponibles à
l'activation. Les conversations déjà supprimées et les appels dont aucun relevé
n'a été conservé ne peuvent pas être reconstitués. Si le relevé natif est
indisponible, le dernier cumul est conservé et signalé comme périmé ; un total
inconnu est affiché par un tiret plutôt que par un faux zéro.

## Référence cloud

Référence vérifiée le 27 novembre 2026 : Alibaba Cloud Model Studio, Qwen3.6
35B A3B, déploiement Global à Francfort. Le tarif standard est de 0,248 USD par
million de tokens d'entrée et de 1,485 USD par million de tokens de sortie :

`équivalent USD = entrée × 0,248 / 1 000 000 + sortie × 1,485 / 1 000 000`

[Tarifs officiels](https://www.alibabacloud.com/help/en/model-studio/model-pricing).
Il s'agit d'une estimation du même volume au tarif de référence, sans remise de
cache ni de lots. Les coûts de génération d'images, de vidéos et d'audio, ainsi
que l'électricité et les frais du serveur local, ne sont pas inclus. Ce n'est
ni une facture ni une économie nette ou un calcul d'amortissement. La référence
est versionnée dans `account_usage.REFERENCE` ; elle n'est pas modifiée par le
modèle ni par un paramètre fourni par l'utilisateur.

## Validation

93 tests isolés du contrat applicatif passent, dont 13 contrôles dédiés au
cumul et à son isolation. Trois tests HTTP vérifient l'authentification,
l'impossibilité de choisir un autre compte et la stabilité lors d'un nouveau
chat. Les contrôles JavaScript couvrent le formatage, les langues, la connexion
d'un autre compte et la déconnexion, ainsi que les contrôles existants du
composeur et du Markdown.

Une recette privée a créé deux vraies conversations KChat, constaté deux
hausses du cumul, supprimé la première et ouvert un chat vide sans réinitialiser
le total. Le navigateur a vérifié le composeur aux largeurs 1440 et 390 dans
les quatre langues, sans erreur JavaScript ni débordement du compteur. Le
compte temporaire et sa consommation ont ensuite été supprimés.

Les fichiers installés sont `account_usage.py`, les raccords dans `app.py` et
`static/app.js`, et les nouveaux composants `static/usage.js`, `static/usage.css`
et le balisage de `static/index.html`. Seul `kchat-web` doit être relancé pour ce
changement ; le broker, Hermes et le moteur Qwen restent en place.

La recette réelle a aussi révélé un marqueur `[VIDEO:identifiant]` redondant
dans une réponse anglaise. Ce paragraphe opaque faussait le contrôle de langue.
`public_text.clean_attachment_markers` retire uniquement les marqueurs isolés
qui correspondent à une pièce réellement jointe, avant l'enregistrement et le
contrôle du texte final. Les références inconnues, le texte ordinaire et les
exemples de code sont conservés. Trois contrôles dédiés couvrent cette limite.

## Sources

Les copies des sources KChat qui accompagnaient cette note ont été retirées : elles
doublaient les fichiers de la racine du dépôt (ou de `integrations/` et
`plugins/kchat_account/`). Les versions à jour sont à la racine ; l'instantané
d'origine reste consultable dans l'historique Git.
