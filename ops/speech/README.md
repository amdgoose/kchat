# Reconnaissance des vocaux WhatsApp et KChat

Les vocaux arrivaient correctement à WhatsApp, mais le fournisseur STT `local`
ne trouvait plus `faster_whisper` dans le Python géré de Hermes (3.14.9).
Le moteur existait dans le Python séparé de KChat (3.12) : le test vidéo
précédent utilisait ce dernier et ne détectait donc pas la panne du gateway.

Le fournisseur officiel de type `command`, nommé `khassoum_cpu`, est configuré
dans le profil principal et le profil KChat. Il appelle :

```text
/home/arnaud/HERMES/.venv/bin/python /home/arnaud/HERMES/ops/speech/transcribe_cpu.py --input {input_path} --output {output_path} --language {language} --model {model}
```

Le modèle Whisper `small` utilise uniquement son cache local, le CPU en int8
et quatre threads. Aucun téléchargement automatique, accès GPU ou fournisseur
cloud. Dépendances vérifiées : `faster-whisper 1.2.1`, `ctranslate2 4.8.2`.
Un verrou sérialise les transcriptions et la commande a un délai maximal de
120 secondes. La langue est détectée automatiquement. Le filtre vocal utilise
un seuil de 0,25 et 700 ms de marge pour conserver les mots faibles aux bords
des segments. Un fichier silencieux échoue sans fabriquer de demande.

Les autres paramètres sont conservés avec le writer officiel de Hermes et
les configurations d’origine sont sauvegardées en accès privé. La lecture
de configuration a été vérifiée dans le même processus avant/après : aucun
redémarrage du gateway ou des modèles n’a été nécessaire.

## Vérification après mise à jour

```sh
/home/arnaud/HERMES/.venv/bin/python /home/arnaud/HERMES/ops/speech/check_runtime.py
kchat-regression status
```

`check_runtime.py` lance le Python réellement sélectionné par le launcher de
Hermes et appelle le traitement natif des vocaux entrants. Il vérifie des
échantillons de voix synthétiques français/anglais et le rejet du silence.
Ces fichiers sont privés dans `kchat-data/regression/voice-fixtures` ; les voix
de l’utilisateur ne sont pas utilisées comme fixtures permanentes ni commitées.
Le parcours `kchat-regression` exige désormais ce contrôle avant toute génération
ou envoi. La configuration principale, le profil KChat et les scripts vocaux
font partie de l’empreinte surveillée.

Les deux vocaux en échec ont aussi été retranscrits hors ligne via le chemin
entrant de Hermes. Le premier est lisible ; le second conserve une ambiguïté
sur un mot. Cela ne garantit pas une transcription parfaite de tous les vocaux.
La réparation de reconnaissance ne rejoue pas les anciennes commandes et
ne teste pas à elle seule la génération de vidéos depuis le profil WhatsApp.

Les résultats détaillés restent dans
`/home/arnaud/HERMES/experiments/whatsapp-voice-repair-20261120`.
