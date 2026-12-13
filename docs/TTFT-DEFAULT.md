# Réflexion rapide Qwen4 par défaut — 13 décembre 2026

Déployé dans KChat. Qwen4-35B-A3B est conservé. Les tours ordinaires et le code utilisent désormais le niveau natif `reasoning_effort=low`, auparavant réservé aux créations de sites/jeux. Les tâches directes gardent la réflexion désactivée. Garde-fou de réflexion : 8 192 tokens par appel ; aucune réduction de la capacité de réponse ni des outils.

Le profil Hermes KChat reçoit aussi un `agent.reasoning_overrides.qwen4-35b-a3b: low`. Le fichier principal Hermes, les autres modèles, le moteur GPU, la compression d'historique déjà corrigée et LTX restent inchangés. Seule l'interface web a été redémarrée, après vérification de zéro réponse et zéro tâche de fond actives.

## Délai réellement visible

Mesuré depuis l'envoi jusqu'au premier fragment de réponse visible dans le flux KChat, sur comptes synthétiques et conversations neuves. Environ 25 000 tokens d'entrée avec le contexte système réel, même serveur et modèle. Le streaming fonctionnait déjà avant le correctif : il ne retenait pas toute la réponse jusqu'à sa fin.

| Demande | Avant | Candidat final | Contrôle en production |
|---|---:|---:|---:|
| Explication RAM/VRAM | 2,520 s | 2,176 s | 2,808 s |
| Fonction Mandelbrot | 3,460 s | 2,404 s | 2,421 s |
| Script Mandelbrot complet | 17,701 s | 3,467 s | — |
| Calcul combinatoire | 8,498 s | 8,312 s | — |

Ces observations sont des essais individuels, pas des moyennes statistiques ni une garantie. La réponse simple ne montre pas de gain régulier. Le gain principal observé concerne la longue réflexion avant le code complet : 4 281 caractères de raisonnement interne avant, 512 après. Le calcul complexe bénéficie peu du réglage. Historiques longs, cache, charge et outils peuvent encore retarder l'arrivée du résultat.

## Qualité et vérifications

- 52 tests passent sur les fichiers déployés : routage, réflexion, streaming, langue, documents et livraison des résultats.
- Le calcul donne correctement 110. Les fonctions Mandelbrot passent sept cas numériques ; un huitième cas complexe supplémentaire et l'exécution réelle du rendu PNG ont aussi réussi dans un conteneur sans réseau. Dimensions et pixels non uniformes du rendu vérifiés.
- Un premier essai rapide avait ajouté un résultat numérique faux dans une explication facultative, malgré une fonction correcte. Ce résultat a été conservé dans les preuves. Le contexte des demandes de code demande maintenant de rester centré sur le code et d'éviter les résultats numériques d'exemples non demandés. Les deux essais de code suivants passent, ainsi que le contrôle en production. Ce n'est pas une preuve d'absence universelle d'erreurs.
- Un contrôle après déploiement a repéré des caractères chinois insérés dans un paragraphe français. L'ancien détecteur jugeait le paragraphe globalement français. Le contrôle final reconnaît maintenant ces mélanges, tout en préservant les citations, le code et les liens ; sa traduction corrective désactive explicitement la réflexion Qwen4. La correction de la réponse réellement fautive a réussi en 2,443 s. Les réponses déjà conformes n'effectuent pas cet appel supplémentaire.
- La demande réelle de création d'une image à partir d'un script a livré le PNG demandé dans KChat en 22,13 s, avec dimensions 64×48 et chaque pixel RGB (12,34,56). Cette durée comprend l'exécution et la livraison ; ce n'est pas une mesure de décodage texte.
- Les comptes temporaires, connexions, conversations et fichiers associés ont été supprimés ; le serveur d'essai sur 9125 a été arrêté.

## Fichiers et reprise

Modifications applicatives : `app.py`, `turn_generation.py`, contexte de `inline_code.py`, `reply_language_guard.py`, tests associés. Aucun changement de modèle, d'image vLLM, de configuration GPU, de format vidéo ou de poids LTX.

Preuves : `before-kchat.json`, `before_more-kchat.json`, `after-kchat.json` (premiers essais conservés), `after_source_checked-kchat.json`, `live_smoke-kchat.json` (mélange de langue détecté), `live_verified-kchat.json`, `quality-validation.json`, `image-qa-result.json`, `deployment.json`, `cleanup.json`.

Sauvegardes privées serveur : `experiments/ttft-default-low-20261213/production-before-default-low`. Le fichier de configuration sauvegardé contient des secrets : ne pas le publier. Toute restauration doit attendre la fin des réponses actives, restaurer uniquement les fichiers concernés et redémarrer seulement `kchat-web.service`.
