---
name: wordcraft
description: Créer et retoucher Word et PDF avec WordCraft.
---

Utilise ce pilote lorsque l'utilisateur demande WordCraft ou Craft pour un document. Le moteur est installé, headless, dans le runtime privé. Pour une demande ordinaire, conserve le circuit kchat_document. Aucun compte cloud ni interface graphique requis.

## Création : trajet rapide recommandé

Pour créer un document complet, prépare UN plan JSON avec write_file puis exécute `python /opt/craft/run_plan.py /workspace/plan-word.json` avec terminal (timeout 120). Ce script utilise la vraie passerelle MCP, vérifie tous les paramètres avant la première modification et exécute les étapes dans une seule session. Il évite un aller-retour au modèle pour chaque paragraphe. Ses noms et paramètres ci-dessous ont été validés sur les versions installées : inutile de redécouvrir chaque schéma pour cette recette. Ne remplace pas le moteur par python-docx ou reportlab.

Exemple de plan à adapter au contenu intégral de l'utilisateur :
```json
{"app":"wordcraft","steps":[
 {"tool":"new_document","arguments":{"template":"blank"}},
 {"tool":"execute","arguments":{"command":"layout.size","params":{"name":"A4"}}},
 {"tool":"type_text","arguments":{"text":"Bilan de démonstration\nDonnées fictives pour valider le pilote.\n","paragraphs":true}},
 {"tool":"insert_table","arguments":{"header":true,"values":[["Étape","Documents"],["Création",12],["Retouche",7],["Export",19]]}},
 {"tool":"execute","arguments":{"command":"caret.docEnd"}},
 {"tool":"type_text","arguments":{"text":"\nTotal : 38 documents.","paragraphs":true}},
 {"tool":"select_text","arguments":{"text":"Bilan de démonstration"}},
 {"tool":"execute","arguments":{"command":"para.style","params":{"style":"Title"}}},
 {"tool":"save_document","arguments":{"path":"/workspace/bilan.docx"}},
 {"tool":"execute","arguments":{"command":"file.exportPdf","params":{"path":"/workspace/bilan.pdf","strict":true}}},
 {"tool":"execute","arguments":{"command":"file.exportPng","params":{"path":"/workspace/bilan-apercu.png","page":1,"scale":1.2,"strict":true}}},
 {"tool":"open_document","arguments":{"path":"/workspace/bilan.docx"}},
 {"tool":"get_text","arguments":{}}
]}
```
Le fichier `plan-word.result.json` contient les résultats, notamment le texte rouvert : lis-le et compare le contenu. Pour le rendu, appelle `vision_analyze` avec `image_url="/workspace/bilan-apercu.png"` et `question="Vérifie la lisibilité, les accents, le tableau 12/7/19 et tout chevauchement ou texte tronqué."`. read_file ne peut pas lire un PNG : son refus n'est jamais un contrôle visuel. Si la vision échoue, annonce « contrôle visuel non réalisé » ; ne prétends pas avoir vu le PNG. Puis exporte les fichiers demandés avec kchat_workspace. Si PDF non demandé, enlève son étape. Le script ferme sa session à la fin : une retouche ultérieure doit commencer par open_document sur le fichier enregistré. Un plan invalide ne modifie rien ; un échec après démarrage conserve les actions précédentes et indique failed_step : inspecte avant reprise.

## Connexion MCP

1. `kchat_hermes action=search query="craft"` trouve les quatre outils MCP de la passerelle privée kchat-craft. Garde leurs noms exacts.
2. `action=describe names=[...]` donne leurs schémas : craft_list_apps, craft_find_tools, craft_describe_tool, craft_call_tool.
3. Pour découvrir un outil Word : craft_find_tools `{app:"wordcraft",query:"save export"}`. Scope toujours app pour ne pas lancer les autres logiciels.
4. craft_describe_tool `{app:"wordcraft",tool:"type_text"}` donne son vrai schéma.
5. craft_call_tool `{app:"wordcraft",tool:"type_text",arguments:{text:"...",paragraphs:true},timeoutSeconds:60}` exécute l'outil. À travers kchat_hermes, mets ces paramètres dans args avec le nom MCP exact.

Les paramètres imbriqués sont des objets JSON, pas des chaînes JSON. Les erreurs doivent être corrigées ; ne confirme pas un export sur une intention.

## Création et retouche

- new_document `{template:"blank"}` renvoie l'id du document. Passe `doc:id` aux outils suivants quand plusieurs documents sont ouverts.
- execute `{command:"layout.size",params:{name:"A4"}}` règle le papier.
- type_text `{text:"Titre\nTexte",paragraphs:true}` crée des paragraphes ; sans paragraphs, les sauts restent dans un paragraphe.
- select_text `{text:"Titre"}`, puis execute `{command:"para.style",params:{style:"Title"}}` ou `{command:"para.heading1"}` formatent le paragraphe sélectionné. Pour continuer à écrire, execute `{command:"caret.docEnd"}` puis text.newParagraph si nécessaire.
- insert_table `{header:true,values:[["Étape","Nombre"],["Création",12]]}` préserve les données en un appel. Ne retape pas chaque cellule.
- list_commands `{query:"..."}` fournit les vrais ids et paramètres des commandes avancées. execute lance une commande et batch une séquence : lire leur schéma avant usage.
- open_document `{path:"/workspace/rapport.docx"}` rouvre un fichier persistant, sans réinventer son contenu.
- inspect_document et get_text vérifient le contenu. Réutilise le texte ou le fichier de l'utilisateur intégralement pour les corrections.

## Enregistrement, vérification et livraison

Travaille uniquement dans /workspace. Importe les pièces jointes avec kchat_workspace action=import avant ouverture. La lecture et l'écriture MCP sont limitées à /workspace, symlinks résolus.

1. save_document `{path:"/workspace/rapport.docx"}` enregistre le Word.
2. execute `{command:"file.exportPdf",params:{path:"/workspace/rapport.pdf",strict:true}}` produit un PDF si demandé. strict refuse les glyphes ou images manquants.
3. execute `{command:"file.exportPng",params:{path:"/workspace/apercu.png",page:1,scale:1.2,strict:true}}` produit une page à inspecter. Contrôle toutes les pages pertinentes, tableaux et chiffres ; un contrôle de contenu ne prouve pas la qualité du rendu. La vision du runtime peut lire ce PNG. N'annonce pas de contrôle visuel sans l'avoir réalisé.
4. Réouvre le DOCX et compare les données importantes. Puis `kchat_workspace action=export path="rapport.docx"` (et PDF si demandé) joint les fichiers réels au chat.

Sauvegarde avant les opérations longues. Un timeout de la passerelle arrête le logiciel et perd les modifications non enregistrées : vérifie le fichier avant toute reprise, ne rejoue pas aveuglément une mutation. Les fichiers persistent entre sessions, les documents ouverts en mémoire ne survivent pas au redémarrage : rouvre le dernier fichier enregistré.

Ce pilote alpha n'est pas une garantie de fidélité pour tout fichier Office. Les outils click/key/screenshot/ui_inspect nécessitant la fenêtre native ne sont pas pris en charge sur ce serveur. Utilise les commandes headless et les exports/render_page. Ne propose aucun envoi email, WhatsApp ou publication sans demande explicite.
