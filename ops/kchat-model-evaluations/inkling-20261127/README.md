# Inkling 2 Mini face à Qwen 3.6 35B A3B — 27 novembre 2026

Décision : conserver Qwen. Inkling réussit un cas de plus sur cette petite
recette en mode rapide, mais ne remplit pas le critère de gain simultané en
qualité et rapidité sur la configuration testée.

| Mesure | Qwen 3.6 35B A3B | Inkling 2 Mini |
| --- | ---: | ---: |
| Contrats réussis | 8 / 11 | 9 / 11 |
| Durée médiane par tâche | 0,57 s | 5,02 s |
| Première sortie utile, médiane | 0,16 s | 3,56 s |
| Décodage médian, trois passages bornés | 92,4 tokens/s | 52,3 tokens/s |

Les cas couvrent JSON strict, changement français/anglais, calcul de remise et
TVA, contraintes de forme, portrait avec faute de frappe, transfert WhatsApp
d'un fichier existant, sélection du modèle PowerPoint AMD1, extraction dans
un contexte synthétique, fonction Mandelbrot, effacement des lignes Tetris et
résumé contraint. Les outils sont simulés et ne sont jamais exécutés. Les deux
fonctions Python sont exécutées avec des assertions métier dans un conteneur
CPU isolé sans réseau ; ce n'est pas une recette complète de jeu graphique.

Deux échecs Qwen concernent des réponses JSON entourées de balises Markdown,
correctes sur le fond mais incompatibles avec le contrat JSON brut. Son troisième
échec est le calcul TTC, qui a omis la TVA dans le mode rapide. Inkling atteint
la limite de génération avant toute réponse visible sur les trois lignes
contraintes et dépasse d'un mot la limite du résumé. La vérification du résumé
a été relue : « garantis trois ans » est accepté comme variante grammaticale,
ce qui corrige le score Qwen initial de 7 à 8, sans relancer les modèles.

## Protocole et limites

Qwen est le serveur de production BF16 sur les MI210 0 et 1, avec son cache
normal. Inkling est `ggml-org/Inkling-2-Mini-GGUF`, quantification IQ4_NL,
sur la MI210 3 libérée temporairement. Il utilise une compilation HIP gfx90a
de llama.cpp, commit `ca123ba76311290ec6ab041dd2058fed8d9f03d2`, dans un
environnement séparé. Le checkpoint de 17 627 940 768 octets est vérifié par
SHA-256 `cbdf3fa9dc50a4124977980f37da4f1fa764b0cfe800d275cd43d26ce2a81af4`.
Le modèle occupe environ 18,5 Go de VRAM avec ce contexte de 16 384 tokens.

Les prompts, outils, seeds et budgets de sortie sont identiques. La température
est fixée à zéro. Qwen est évalué avec `enable_thinking=false` et Inkling avec
`reasoning_effort=none`, qui n'empêche pas ses raisonnements textuels. Le cache
de prompt Inkling est désactivé pour éviter de confondre l'essai avec une
réutilisation de son état récurrent. Les tokeniseurs, précisions, runtimes,
budgets de contexte et nombres de GPU diffèrent : les résultats caractérisent
ces deux déploiements, pas une supériorité matérielle ou algorithmique générale.

KChat sélectionne réellement des profils direct/précis selon la tâche. La
recette rapide ne remplace donc pas une comparaison complète de l'agent avec
ces profils, ni une qualification multimodale, de concurrence ou à 128K tokens.
Ces limites et la latence mesurée ne permettent pas d'autoriser une migration.

Un premier réglage `--reasoning-budget 0` provoquait une boucle de balises
avec le parseur Inkling. Cet essai est écarté. Le test retenu enlève ce forçage,
conserve le réglage natif `reasoning_effort=none` et exige d'abord une vraie
réponse « Hello » terminée avant de lancer la recette. Tous les services média
initialement actifs ont été relancés et leurs endpoints vérifiés. Le conteneur
et la configuration Qwen n'ont pas été modifiés.

Sources : [fiche du modèle](https://huggingface.co/thinkingmachines/Inkling-2-Mini),
[GGUF ggml-org](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF),
[recette vLLM](https://recipes.vllm.ai/thinkingmachines/Inkling-2-Mini),
[recette SGLang](https://docs.sglang.io/cookbook/autoregressive/ThinkingMachines/Inkling-2-Mini).
Les runtimes natifs publiés ciblent notamment des plateformes plus récentes ;
l'essai MI210 passe par la variante GGUF. Aucun poids, compte, numéro, jeton,
conversation privée ou média généré n'est inclus dans le dépôt.
