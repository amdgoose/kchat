'use strict';
// UI strings only. Conversation text, document names and user data are never translated by this layer.
const UI_STRINGS = {
 'Simulateur':['Simulator','Simulador','Simulator'],
 'Simulateur de performance (nouvel onglet)':['Performance simulator (new tab)','Simulador de rendimiento (nueva pestaña)','Leistungssimulator (neuer Tab)'],
 'Supprimer la conversation':['Delete conversation','Eliminar conversación','Unterhaltung löschen'],
 'Supprimer cette conversation ?':['Delete this conversation?','¿Eliminar esta conversación?','Diese Unterhaltung löschen?'],
 'Cette suppression est définitive. Les fichiers de ta bibliothèque sont conservés.':['This deletion is permanent. Files in your library are kept.','Esta eliminación es definitiva. Se conservan los archivos de tu biblioteca.','Diese Löschung ist endgültig. Dateien in deiner Bibliothek bleiben erhalten.'],
 'Attends la fin de la réponse avant de supprimer cette conversation.':['Wait for the response to finish before deleting this conversation.','Espera a que termine la respuesta antes de eliminar la conversación.','Warte auf das Ende der Antwort, bevor du die Unterhaltung löschst.'],
 'Suppression indisponible. Réessaie dans un instant.':['Deletion unavailable. Try again shortly.','No se puede eliminar ahora. Inténtalo de nuevo en un momento.','Löschen derzeit nicht verfügbar. Versuche es gleich erneut.'],
 'Cette conversation est en cours de suppression.':['This conversation is being deleted.','Se está eliminando esta conversación.','Diese Unterhaltung wird gerade gelöscht.'],
 'Contexte':['Context','Contexto','Kontext'],
 'Contexte utilisé':['Context used','Contexto utilizado','Genutzter Kontext'],
 'Estimation du contexte actif':['Estimated active context','Estimación del contexto activo','Geschätzter aktiver Kontext'],
 'Dernière mesure du contexte actif':['Latest active context measurement','Última medición del contexto activo','Letzte Messung des aktiven Kontexts'],
 'Mesure disponible après la première réponse':['Measurement available after the first response','Medición disponible después de la primera respuesta','Messung nach der ersten Antwort verfügbar'],
 'OCR local automatique pour les PDF scannés et les images. 50 Mo par fichier, 100 pages OCR maximum.':['Automatic local OCR for scanned PDFs and images. 50 MB per file, up to 100 OCR pages.','OCR local automático para PDF escaneados e imágenes. 50 MB por archivo, hasta 100 páginas OCR.','Automatische lokale OCR für gescannte PDFs und Bilder. 50 MB pro Datei, maximal 100 OCR-Seiten.'],
 'Importation, OCR local si nécessaire, puis indexation…':['Uploading, local OCR if needed, then indexing…','Importando, OCR local si es necesario e indexación…','Import, bei Bedarf lokale OCR, dann Indexierung…'],
 'Import terminé. Vérifie le statut et l’aperçu des documents.':['Import complete. Check document status and previews.','Importación terminada. Revisa el estado y la vista previa.','Import abgeschlossen. Prüfe Status und Vorschau der Dokumente.'],
 'Extraction partielle':['Partial extraction','Extracción parcial','Teilweise Extraktion'],
 'Texte reconnu par OCR : vérifie les passages importants.':['OCR text: check important passages.','Texto OCR: verifica los pasajes importantes.','OCR-Text: Prüfe wichtige Passagen.'],
 'Extraction limitée à un million de caractères.':['Extraction limited to one million characters.','Extracción limitada a un millón de caracteres.','Extraktion auf eine Million Zeichen begrenzt.'],
 'Pages sans texte reconnu':['Pages without recognized text','Páginas sin texto reconocido','Seiten ohne erkannten Text'],
 'OCR occupé. Réessaie dans quelques instants.':['OCR busy. Try again shortly.','OCR ocupado. Inténtalo en unos momentos.','OCR ausgelastet. Versuche es gleich erneut.'],
 'OCR trop long. Divise le document en fichiers plus petits.':['OCR timed out. Split the document into smaller files.','El OCR tardó demasiado. Divide el documento en archivos más pequeños.','OCR-Zeitlimit erreicht. Teile das Dokument in kleinere Dateien.'],
 'Lecture OCR impossible. Vérifie le fichier ou divise-le en fichiers plus petits.':['OCR failed. Check the file or split it into smaller files.','El OCR falló. Revisa el archivo o divídelo en archivos más pequeños.','OCR fehlgeschlagen. Prüfe die Datei oder teile sie in kleinere Dateien.'],
 '100 pages OCR maximum. Divise le document avant de l’importer.':['Up to 100 OCR pages. Split the document before importing.','Máximo de 100 páginas OCR. Divide el documento antes de importarlo.','Maximal 100 OCR-Seiten. Teile das Dokument vor dem Import.'],
 '500 pages maximum. Divise le PDF avant de l’importer.':['Up to 500 pages. Split the PDF before importing.','Máximo de 500 páginas. Divide el PDF antes de importarlo.','Maximal 500 Seiten. Teile das PDF vor dem Import.'],
 'PDF protégé. Retire son mot de passe avant de l’importer.':['Protected PDF. Remove its password before importing.','PDF protegido. Quita la contraseña antes de importarlo.','Geschütztes PDF. Entferne das Passwort vor dem Import.'],
 'élément sélectionné':['selected item','elemento seleccionado','ausgewähltes Element'],
 'Connexion':['Sign in','Iniciar sesión','Anmelden'], 'Créer un compte':['Create an account','Crear una cuenta','Konto erstellen'],
 'Content de te retrouver.':['Welcome back.','Qué alegría verte.','Schön, dass du wieder da bist.'],
 'Ton espace et tes conversations t’attendent.':['Your space and conversations are waiting.','Tu espacio y tus conversaciones te esperan.','Dein Bereich und deine Gespräche warten auf dich.'],
 'Fais comme chez toi.':['Make yourself at home.','Siéntete como en casa.','Fühl dich wie zu Hause.'],
 'Crée ton compte gratuit en quelques instants.':['Create your free account in a few moments.','Crea tu cuenta gratuita en unos instantes.','Erstelle dein kostenloses Konto in wenigen Schritten.'],
 'Prénom':['First name','Nombre','Vorname'], 'Nom':['Last name','Apellidos','Nachname'], 'Adresse email':['Email address','Correo electrónico','E-Mail-Adresse'],
 'Mot de passe':['Password','Contraseña','Passwort'], 'Au moins 10 caractères.':['At least 10 characters.','Al menos 10 caracteres.','Mindestens 10 Zeichen.'],
 'Je souhaite recevoir des messages WhatsApp':['I want to receive WhatsApp messages','Quiero recibir mensajes por WhatsApp','Ich möchte WhatsApp-Nachrichten erhalten'],
 'Facultatif':['Optional','Opcional','Optional'], 'Téléphone':['Phone number','Teléfono','Telefonnummer'],
 'Utilisé uniquement pour l’option WhatsApp.':['Used for the WhatsApp option only.','Se utiliza solo para la opción de WhatsApp.','Wird nur für die WhatsApp-Option verwendet.'],
 'Se connecter':['Sign in','Iniciar sesión','Anmelden'], 'Créer mon compte':['Create my account','Crear mi cuenta','Mein Konto erstellen'],
 'Mot de passe oublié ?':['Forgot password?','¿Has olvidado tu contraseña?','Passwort vergessen?'],
 'Renvoyer le lien d’activation':['Resend activation link','Reenviar el enlace de activación','Aktivierungslink erneut senden'],
 'Retour à la connexion':['Back to sign in','Volver al inicio de sesión','Zurück zur Anmeldung'],
 'Compte gratuit. Conversations privées.':['Free account. Private conversations.','Cuenta gratuita. Conversaciones privadas.','Kostenloses Konto. Private Gespräche.'],
 'Lien d’activation valable 10 minutes.':['Activation link valid for 10 minutes.','Enlace de activación válido durante 10 minutos.','Aktivierungslink 10 Minuten gültig.'],
 'Un esprit. Mille possibilités.':['One mind. Endless possibilities.','Una mente. Mil posibilidades.','Ein Geist. Tausend Möglichkeiten.'],
 'BIENVENUE DANS KCHAT':['WELCOME TO KCHAT','BIENVENIDO A KCHAT','WILLKOMMEN BEI KCHAT'],
 'Une idée ?':['Got an idea?','¿Una idea?','Eine Idee?'], 'On en parle.':['Let’s talk.','Hablemos.','Reden wir darüber.'],
 'Un espace pour réfléchir, créer et avancer.':['A space to think, create and move forward.','Un espacio para pensar, crear y avanzar.','Ein Ort zum Denken, Gestalten und Weiterkommen.'],
 'Avec la petite touche Khassoum.':['With a touch of Khassoum.','Con el toque Khassoum.','Mit einer Prise Khassoum.'],
 '« Laisse-moi faire, j’ai presque tout prévu. »':['“Leave it to me. I’ve thought of almost everything.”','«Déjamelo a mí. Lo tengo casi todo previsto.»','„Überlass es mir. Ich habe fast an alles gedacht.“'],
 'Un peu d’intelligence. Beaucoup de personnalité.':['A little intelligence. Plenty of personality.','Un poco de inteligencia. Mucha personalidad.','Ein wenig Intelligenz. Viel Persönlichkeit.'],
 'On te remet les clés.':['Let’s get you back in.','Vamos a recuperar tu acceso.','Wir helfen dir wieder hinein.'],
 'Tu recevras un lien pour choisir un nouveau mot de passe.':['You’ll receive a link to choose a new password.','Recibirás un enlace para elegir una nueva contraseña.','Du erhältst einen Link für ein neues Passwort.'],
 'Envoyer le lien':['Send link','Enviar enlace','Link senden'], 'Un nouveau départ.':['A fresh start.','Un nuevo comienzo.','Ein neuer Anfang.'],
 'Demande un nouveau lien d’activation valable 10 minutes.':['Request a new activation link valid for 10 minutes.','Solicita un nuevo enlace válido durante 10 minutos.','Fordere einen neuen, 10 Minuten gültigen Aktivierungslink an.'],
 'Renvoyer le lien':['Resend link','Reenviar enlace','Link erneut senden'], 'Bienvenue chez Khassoum.':['Welcome to Khassoum.','Bienvenido a Khassoum.','Willkommen bei Khassoum.'],
 'Confirme l’activation de ton compte pour commencer.':['Confirm your account activation to get started.','Confirma la activación de tu cuenta para empezar.','Bestätige die Aktivierung deines Kontos.'],
 'Activer mon compte':['Activate my account','Activar mi cuenta','Mein Konto aktivieren'],
 'Un nouveau mot de passe.':['A new password.','Una nueva contraseña.','Ein neues Passwort.'],
 'Choisis au moins 10 caractères.':['Choose at least 10 characters.','Elige al menos 10 caracteres.','Wähle mindestens 10 Zeichen.'],
 'Enregistrer le mot de passe':['Save password','Guardar contraseña','Passwort speichern'],
 'Nouvelle conversation':['New conversation','Nueva conversación','Neues Gespräch'], 'Conversations':['Conversations','Conversaciones','Gespräche'],
 'Afficher ou masquer les conversations':['Show or hide conversations','Mostrar u ocultar conversaciones','Gespräche ein- oder ausblenden'],
 'Se déconnecter':['Sign out','Cerrar sesión','Abmelden'], 'Dépose tes idées ici.':['Drop your ideas here.','Suelta tus ideas aquí.','Zieh deine Ideen hierher.'],
 'Images, documents, texte, code…':['Images, documents, text, code…','Imágenes, documentos, texto, código…','Bilder, Dokumente, Text, Code…'],
 'TON ESPACE DE RÉFLEXION':['YOUR SPACE TO THINK','TU ESPACIO PARA PENSAR','DEIN RAUM ZUM DENKEN'],
 'On fait quoi':['What shall we make','¿Qué hacemos','Was machen wir'], 'de brillant aujourd’hui ?':['brilliant today?','de brillante hoy?','heute Großartiges?'],
 'Une question, une idée, un document.':['A question, an idea, a document.','Una pregunta, una idea, un documento.','Eine Frage, eine Idee, ein Dokument.'],
 'Khassoum s’occupe de la suite.':['Khassoum takes it from there.','Khassoum se encarga del resto.','Khassoum kümmert sich um den Rest.'],
 'Développer une idée':['Develop an idea','Desarrollar una idea','Eine Idee entwickeln'], 'Trouver les bons mots':['Find the right words','Encontrar las palabras','Die richtigen Worte finden'],
 'Explorer un document':['Explore a document','Explorar un documento','Ein Dokument erkunden'],
 'Aide-moi à transformer mon idée en un plan concret.':['Help me turn my idea into a practical plan.','Ayúdame a convertir mi idea en un plan concreto.','Hilf mir, aus meiner Idee einen konkreten Plan zu machen.'],
 'Aide-moi à rédiger un texte. Commençons par préciser le sujet et le ton.':['Help me write a text. Let’s start with the topic and tone.','Ayúdame a redactar un texto. Empecemos por el tema y el tono.','Hilf mir beim Schreiben. Beginnen wir mit Thema und Ton.'],
 'Ton message':['Your message','Tu mensaje','Deine Nachricht'], 'Demande à Khassoum… ou dépose un fichier ici.':['Ask Khassoum… or drop a file here.','Pregunta a Khassoum… o suelta un archivo aquí.','Frag Khassoum… oder zieh eine Datei hierher.'],
 'Joindre':['Attach','Adjuntar','Anhängen'], 'Joindre des fichiers':['Attach files','Adjuntar archivos','Dateien anhängen'],
 'Entrée pour envoyer':['Enter to send','Intro para enviar','Enter zum Senden'], 'Maj + Entrée pour une nouvelle ligne':['Shift + Enter for a new line','Mayús + Intro para una nueva línea','Umschalt + Enter für eine neue Zeile'],
 'Envoyer le message':['Send message','Enviar mensaje','Nachricht senden'], 'Arrêter la réponse':['Stop response','Detener respuesta','Antwort stoppen'],
 'Prêt':['Ready','Listo','Bereit'], 'En cours':['Working','En curso','In Bearbeitung'], 'Import…':['Uploading…','Subiendo…','Wird hochgeladen…'],
 'Modèle choisi par l’administrateur':['Model selected by the administrator','Modelo elegido por el administrador','Vom Administrator gewähltes Modell'],
 'Espace privé':['Private space','Espacio privado','Privater Bereich'],
 'Khassoum peut se tromper. Garde ton esprit critique, il aime ça.':['Khassoum can make mistakes. Keep thinking critically.','Khassoum puede equivocarse. Mantén tu espíritu crítico.','Khassoum kann sich irren. Bleib kritisch.'],
 'Chaque grande idée':['Every great idea','Toda gran idea','Jede große Idee'], 'commence par un échange.':['starts with a conversation.','empieza con una conversación.','beginnt mit einem Gespräch.'],
 'AUJOURD’HUI':['TODAY','HOY','HEUTE'], 'PRÉCÉDEMMENT':['EARLIER','ANTERIORES','FRÜHER'],
 'Tes conversations apparaîtront ici. La première n’attend que toi.':['Your conversations will appear here. Start your first one.','Tus conversaciones aparecerán aquí. Empieza la primera.','Deine Gespräche erscheinen hier. Starte dein erstes.'],
 'Copier':['Copy','Copiar','Kopieren'], 'Copié':['Copied','Copiado','Kopiert'],
 'Le conseil des anciens délibère…':['The council of elders is deliberating…','El consejo de sabios está deliberando…','Der Ältestenrat berät sich…'],
 'Je mets mon génie en ordre…':['Putting my genius in order…','Poniendo en orden mi genialidad…','Ich ordne mein Genie…'],
 'Une seconde, je consulte mon immense sagesse…':['One second, consulting my immense wisdom…','Un segundo, consulto mi inmensa sabiduría…','Einen Moment, ich befrage meine unermessliche Weisheit…'],
 'Ça mijote. Le talent prend son temps…':['It’s brewing. Talent takes its time…','Se está cocinando. El talento necesita tiempo…','Es reift. Talent braucht seine Zeit…'],
 'Je vérifie deux fois. Même moi, ça m’arrive.':['Checking twice. Even I do that sometimes.','Lo compruebo dos veces. Hasta yo lo hago.','Ich prüfe zweimal. Selbst mir passiert das.'],
 'Lecture des pièces jointes…':['Reading attachments…','Leyendo los adjuntos…','Anhänge werden gelesen…'],
 'Khassoum réfléchit…':['Khassoum is thinking…','Khassoum está pensando…','Khassoum denkt nach…'],
 'Khassoum consulte ses outils…':['Khassoum is using his tools…','Khassoum consulta sus herramientas…','Khassoum nutzt seine Werkzeuge…'],
 'Mon profil':['My profile','Mi perfil','Mein Profil'], 'Apparence':['Appearance','Apariencia','Darstellung'], 'Bibliothèque':['Library','Biblioteca','Bibliothek'],
 'Fermer':['Close','Cerrar','Schließen'], 'Langue':['Language','Idioma','Sprache'], 'Enregistrer':['Save','Guardar','Speichern'],
 'Email non modifiable':['Email cannot be changed','El correo no se puede modificar','E-Mail-Adresse kann nicht geändert werden'],
 'Informations personnelles':['Personal information','Datos personales','Persönliche Angaben'],
 'Mot de passe actuel':['Current password','Contraseña actual','Aktuelles Passwort'], 'Nouveau mot de passe':['New password','Nueva contraseña','Neues Passwort'],
 'Confirmer le mot de passe':['Confirm password','Confirmar contraseña','Passwort bestätigen'], 'Modifier le mot de passe':['Change password','Cambiar contraseña','Passwort ändern'],
 'Vérifier mon téléphone':['Verify my phone','Verificar mi teléfono','Telefonnummer bestätigen'],
 'Code WhatsApp':['WhatsApp code','Código de WhatsApp','WhatsApp-Code'], 'Valider le code':['Confirm code','Validar código','Code bestätigen'],
 'Vérifié':['Verified','Verificado','Bestätigt'], 'Non vérifié':['Not verified','Sin verificar','Nicht bestätigt'],
 'Vérifie ton numéro pour pouvoir récupérer ton compte par WhatsApp.':['Verify your number to recover your account through WhatsApp.','Verifica tu número para recuperar tu cuenta por WhatsApp.','Bestätige deine Nummer, um dein Konto per WhatsApp wiederherzustellen.'],
 'Téléphone vérifié requis. Le code est envoyé sur WhatsApp.':['A verified phone is required. The code is sent on WhatsApp.','Se necesita un teléfono verificado. El código se envía por WhatsApp.','Eine bestätigte Telefonnummer ist erforderlich. Der Code kommt per WhatsApp.'],
 'Par email':['By email','Por correo','Per E-Mail'], 'Par WhatsApp':['By WhatsApp','Por WhatsApp','Per WhatsApp'], 'Envoyer le code':['Send code','Enviar código','Code senden'],
 'Thème':['Theme','Tema','Design'], 'Khassoum':['Khassoum','Khassoum','Khassoum'], 'Années 80':['Eighties','Años 80','80er Jahre'], 'Minitel':['Minitel','Minitel','Minitel'], 'Futuriste':['Futuristic','Futurista','Futuristisch'], 'Classique':['Classic','Clásico','Klassisch'],
 'Couleur d’accent':['Accent color','Color de acento','Akzentfarbe'], 'Citron':['Lime','Lima','Limette'], 'Bleu':['Blue','Azul','Blau'], 'Violet':['Violet','Violeta','Violett'], 'Rose':['Pink','Rosa','Rosa'], 'Orange':['Orange','Naranja','Orange'], 'Turquoise':['Teal','Turquesa','Türkis'],
 'Tes préférences sont conservées sur ton compte.':['Your preferences are saved to your account.','Tus preferencias se guardan en tu cuenta.','Deine Einstellungen werden in deinem Konto gespeichert.'],
 'Nouveau dossier':['New folder','Nueva carpeta','Neuer Ordner'], 'Importer des fichiers':['Upload files','Subir archivos','Dateien hochladen'],
 'Tout désélectionner':['Clear selection','Deseleccionar todo','Auswahl aufheben'], 'Utiliser la sélection':['Use selection','Usar selección','Auswahl verwenden'],
 'Mes fichiers':['My files','Mis archivos','Meine Dateien'], 'Dossier de destination':['Destination folder','Carpeta de destino','Zielordner'],
 'Nom du dossier':['Folder name','Nombre de la carpeta','Ordnername'], 'Créer':['Create','Crear','Erstellen'],
 'Renommer':['Rename','Renombrar','Umbenennen'], 'Déplacer':['Move','Mover','Verschieben'], 'Supprimer':['Delete','Eliminar','Löschen'],
 'Aperçu du texte':['Text preview','Vista previa del texto','Textvorschau'], 'Télécharger':['Download','Descargar','Herunterladen'],
 'Indexé':['Indexed','Indexado','Indexiert'], 'Aucun texte lisible':['No readable text','Sin texto legible','Kein lesbarer Text'],
 'Coche des fichiers ou des dossiers pour les utiliser dans cette conversation.':['Check files or folders to use them in this conversation.','Marca archivos o carpetas para usarlos en esta conversación.','Wähle Dateien oder Ordner für dieses Gespräch aus.'],
 'PDF, TXT, Word, Excel, PowerPoint et code. 50 Mo par fichier. Les documents scannés nécessitent du texte OCR.':['PDF, TXT, Word, Excel, PowerPoint and code. 50 MB per file. Scans require OCR text.','PDF, TXT, Word, Excel, PowerPoint y código. 50 MB por archivo. Los escaneos necesitan texto OCR.','PDF, TXT, Word, Excel, PowerPoint und Code. 50 MB pro Datei. Scans benötigen OCR-Text.'],
 'Ta bibliothèque est vide. Importe un document ou crée un dossier.':['Your library is empty. Upload a document or create a folder.','Tu biblioteca está vacía. Sube un documento o crea una carpeta.','Deine Bibliothek ist leer. Lade ein Dokument hoch oder erstelle einen Ordner.'],
 'Sources documentaires':['Document sources','Fuentes documentales','Dokumentquellen'], 'Sélection':['Selection','Selección','Auswahl'],
 'éléments sélectionnés':['items selected','elementos seleccionados','Elemente ausgewählt'], 'Aucun document sélectionné':['No documents selected','Ningún documento seleccionado','Keine Dokumente ausgewählt'],
 'Enregistré.':['Saved.','Guardado.','Gespeichert.'], 'Les mots de passe ne correspondent pas.':['Passwords do not match.','Las contraseñas no coinciden.','Die Passwörter stimmen nicht überein.'],
 'Confirmer la suppression ?':['Confirm deletion?','¿Confirmar eliminación?','Löschen bestätigen?'],
 'Le dossier et son contenu seront supprimés de ta bibliothèque.':['The folder and its contents will be deleted from your library.','La carpeta y su contenido se eliminarán de tu biblioteca.','Der Ordner und sein Inhalt werden aus deiner Bibliothek gelöscht.'],
 'Annuler':['Cancel','Cancelar','Abbrechen'], 'Chargement…':['Loading…','Cargando…','Wird geladen…'],
 'Importation et indexation…':['Uploading and indexing…','Subiendo e indexando…','Hochladen und Indexieren…'],
 'Documents prêts.':['Documents ready.','Documentos listos.','Dokumente bereit.'],
 'Connexion interrompue. Réessaie dans un instant.':['Connection interrupted. Please try again shortly.','Conexión interrumpida. Inténtalo de nuevo.','Verbindung unterbrochen. Versuche es gleich erneut.'],
 'Vérifie les informations saisies.':['Check the information you entered.','Revisa los datos introducidos.','Prüfe deine Eingaben.'],
 'Connecte-toi pour continuer.':['Sign in to continue.','Inicia sesión para continuar.','Melde dich an, um fortzufahren.'],
 'Mot de passe actuel incorrect.':['Current password is incorrect.','La contraseña actual es incorrecta.','Das aktuelle Passwort ist falsch.'],
 'Mot de passe modifié. Les autres appareils ont été déconnectés.':['Password changed. Other devices have been signed out.','Contraseña cambiada. Se cerró la sesión en los demás dispositivos.','Passwort geändert. Andere Geräte wurden abgemeldet.'],
 'Mot de passe modifié. Tu peux te connecter.':['Password changed. You can sign in.','Contraseña cambiada. Ya puedes iniciar sesión.','Passwort geändert. Du kannst dich anmelden.'],
 'Téléphone vérifié. La récupération par WhatsApp est activée.':['Phone verified. WhatsApp recovery is enabled.','Teléfono verificado. La recuperación por WhatsApp está activada.','Telefonnummer bestätigt. Wiederherstellung per WhatsApp ist aktiviert.'],
 'Si ce numéro est associé à un compte vérifié, un code a été envoyé sur WhatsApp.':['If this number belongs to a verified account, a code has been sent on WhatsApp.','Si este número está asociado a una cuenta verificada, se ha enviado un código por WhatsApp.','Falls diese Nummer zu einem bestätigten Konto gehört, wurde ein Code per WhatsApp gesendet.'],
 'Code invalide ou expiré. Demande un nouveau code.':['Invalid or expired code. Request a new code.','Código inválido o caducado. Solicita otro.','Ungültiger oder abgelaufener Code. Fordere einen neuen an.'],
 'Code invalide, expiré ou numéro indisponible.':['Invalid or expired code, or unavailable number.','Código inválido, caducado o número no disponible.','Ungültiger oder abgelaufener Code oder Nummer nicht verfügbar.'],
 'Envoi WhatsApp indisponible. Utilise la récupération par email ou réessaie plus tard.':['WhatsApp delivery is unavailable. Use email recovery or try later.','WhatsApp no está disponible. Usa el correo o inténtalo más tarde.','WhatsApp-Versand nicht verfügbar. Nutze E-Mail oder versuche es später.'],
 'La sélection ne contient aucun document indexé.':['Your selection contains no indexed documents.','La selección no contiene documentos indexados.','Die Auswahl enthält keine indexierten Dokumente.'],
 'La limite de stockage de 500 Mo est atteinte. Supprime des fichiers pour libérer de la place.':['The 500 MB storage limit has been reached. Delete files to free space.','Se ha alcanzado el límite de 500 MB. Elimina archivos para liberar espacio.','Das Speicherlimit von 500 MB ist erreicht. Lösche Dateien, um Platz zu schaffen.'],
 'Fichier ou dossier introuvable.':['File or folder not found.','Archivo o carpeta no encontrados.','Datei oder Ordner nicht gefunden.'],
 'Email ou mot de passe incorrect, ou compte non activé.':['Incorrect email or password, or account not activated.','Correo o contraseña incorrectos, o cuenta sin activar.','E-Mail oder Passwort falsch oder Konto nicht aktiviert.'],
 'Si ce compte existe, un lien valable 10 minutes a été envoyé.':['If this account exists, a link valid for 10 minutes has been sent.','Si la cuenta existe, se ha enviado un enlace válido durante 10 minutos.','Falls das Konto existiert, wurde ein 10 Minuten gültiger Link gesendet.'],
 'Ton compte est activé. Tu peux maintenant te connecter.':['Your account is activated. You can sign in.','Tu cuenta está activada. Ya puedes iniciar sesión.','Dein Konto ist aktiviert. Du kannst dich anmelden.'],
 'Ce lien a expiré ou a déjà été utilisé. Demande un nouveau lien.':['This link has expired or was already used. Request a new link.','El enlace ha caducado o ya se ha usado. Solicita otro.','Dieser Link ist abgelaufen oder wurde bereits verwendet. Fordere einen neuen an.'],
 'Réponse interrompue.':['Response stopped.','Respuesta interrumpida.','Antwort abgebrochen.'],
 'La réponse n’a pas pu aboutir. Tu peux réessayer ; les messages déjà enregistrés sont conservés.':['The response could not finish. You can try again; saved messages are preserved.','La respuesta no pudo completarse. Puedes reintentarlo; los mensajes guardados se conservan.','Die Antwort konnte nicht abgeschlossen werden. Gespeicherte Nachrichten bleiben erhalten.']
};
// Product workspace, feedback and sharing controls.
Object.assign(UI_STRINGS, {
  "Projet": [
    "Project",
    "Proyecto",
    "Projekt"
  ],
  "Projet de la conversation": [
    "Conversation project",
    "Proyecto de la conversación",
    "Gesprächsprojekt"
  ],
  "Documents": [
    "Documents",
    "Documentos",
    "Dokumente"
  ],
  "Recherche ciblée": [
    "Targeted search",
    "Búsqueda específica",
    "Gezielte Suche"
  ],
  "Lecture complète": [
    "Full reading",
    "Lectura completa",
    "Vollständige Lektüre"
  ],
  "Mon espace": [
    "My space",
    "Mi espacio",
    "Mein Bereich"
  ],
  "Gérer les projets": [
    "Manage projects",
    "Gestionar proyectos",
    "Projekte verwalten"
  ],
  "Sans projet": [
    "No project",
    "Sin proyecto",
    "Ohne Projekt"
  ],
  "Mes projets": [
    "My projects",
    "Mis proyectos",
    "Meine Projekte"
  ],
  "Nouveau projet": [
    "New project",
    "Nuevo proyecto",
    "Neues Projekt"
  ],
  "Modifier le projet": [
    "Edit project",
    "Editar proyecto",
    "Projekt bearbeiten"
  ],
  "Nom du projet": [
    "Project name",
    "Nombre del proyecto",
    "Projektname"
  ],
  "Consignes du projet": [
    "Project instructions",
    "Instrucciones del proyecto",
    "Projektanweisungen"
  ],
  "Documents du projet": [
    "Project documents",
    "Documentos del proyecto",
    "Projektdokumente"
  ],
  "Ouvrir le projet": [
    "Open project",
    "Abrir proyecto",
    "Projekt öffnen"
  ],
  "Supprimer le projet": [
    "Delete project",
    "Eliminar proyecto",
    "Projekt löschen"
  ],
  "Nouvelle conversation dans ce projet": [
    "New conversation in this project",
    "Nueva conversación en este proyecto",
    "Neues Gespräch in diesem Projekt"
  ],
  "Tous les projets": [
    "All projects",
    "Todos los proyectos",
    "Alle Projekte"
  ],
  "Conversations": [
    "Conversations",
    "Conversaciones",
    "Gespräche"
  ],
  "Livrables": [
    "Deliverables",
    "Entregables",
    "Ergebnisse"
  ],
  "Mémoire": [
    "Memory",
    "Memoria",
    "Erinnerungen"
  ],
  "Tâches et rappels": [
    "Tasks and reminders",
    "Tareas y recordatorios",
    "Aufgaben und Erinnerungen"
  ],
  "Partages": [
    "Shared results",
    "Resultados compartidos",
    "Geteilte Ergebnisse"
  ],
  "Ajouter un souvenir": [
    "Add a memory",
    "Añadir un recuerdo",
    "Erinnerung hinzufügen"
  ],
  "Modifier le souvenir": [
    "Edit memory",
    "Editar recuerdo",
    "Erinnerung bearbeiten"
  ],
  "Nom du souvenir": [
    "Memory name",
    "Nombre del recuerdo",
    "Name der Erinnerung"
  ],
  "Souvenir": [
    "Memory",
    "Recuerdo",
    "Erinnerung"
  ],
  "Oublier": [
    "Forget",
    "Olvidar",
    "Vergessen"
  ],
  "Partager": [
    "Share",
    "Compartir",
    "Teilen"
  ],
  "Partager ce résultat": [
    "Share this result",
    "Compartir este resultado",
    "Dieses Ergebnis teilen"
  ],
  "Expiration": [
    "Expiration",
    "Caducidad",
    "Ablauf"
  ],
  "Créer le lien": [
    "Create link",
    "Crear enlace",
    "Link erstellen"
  ],
  "Lien de partage": [
    "Share link",
    "Enlace para compartir",
    "Freigabelink"
  ],
  "Copier le lien": [
    "Copy link",
    "Copiar enlace",
    "Link kopieren"
  ],
  "Ouvrir le lien": [
    "Open link",
    "Abrir enlace",
    "Link öffnen"
  ],
  "Révoquer le lien": [
    "Revoke link",
    "Revocar enlace",
    "Link widerrufen"
  ],
  "Réponse utile": [
    "Helpful response",
    "Respuesta útil",
    "Hilfreiche Antwort"
  ],
  "Signaler un problème": [
    "Report a problem",
    "Informar de un problema",
    "Problem melden"
  ],
  "Quel problème as-tu rencontré ?": [
    "What went wrong?",
    "¿Qué problema has encontrado?",
    "Was ist schiefgelaufen?"
  ],
  "Incorrect": [
    "Incorrect",
    "Incorrecto",
    "Falsch"
  ],
  "Trop lent": [
    "Too slow",
    "Demasiado lento",
    "Zu langsam"
  ],
  "Demande mal comprise": [
    "Misunderstood request",
    "Solicitud mal entendida",
    "Anfrage missverstanden"
  ],
  "Fichier inutilisable": [
    "Unusable file",
    "Archivo inutilizable",
    "Datei unbrauchbar"
  ],
  "Précision facultative": [
    "Optional details",
    "Detalles opcionales",
    "Optionale Angaben"
  ],
  "Envoyer le retour": [
    "Send feedback",
    "Enviar comentarios",
    "Feedback senden"
  ],
  "Retour enregistré.": [
    "Feedback saved.",
    "Comentario guardado.",
    "Feedback gespeichert."
  ],
  "Tâches programmées": [
    "Scheduled tasks",
    "Tareas programadas",
    "Geplante Aufgaben"
  ],
  "Rappels": [
    "Reminders",
    "Recordatorios",
    "Erinnerungen"
  ],
  "Historique des exécutions": [
    "Run history",
    "Historial de ejecuciones",
    "Ausführungsverlauf"
  ],
  "Suspendre": [
    "Pause",
    "Pausar",
    "Pausieren"
  ],
  "Reprendre": [
    "Resume",
    "Reanudar",
    "Fortsetzen"
  ],
  "Révoqué": [
    "Revoked",
    "Revocado",
    "Widerrufen"
  ],
  "Expiré": [
    "Expired",
    "Caducado",
    "Abgelaufen"
  ],
  "À venir": [
    "Upcoming",
    "Próximo",
    "Anstehend"
  ],
  "Suspendu": [
    "Paused",
    "Pausado",
    "Pausiert"
  ],
  "Annulé": [
    "Cancelled",
    "Cancelado",
    "Abgebrochen"
  ],
  "Terminé": [
    "Completed",
    "Completado",
    "Abgeschlossen"
  ],
  "Échec": [
    "Failed",
    "Error",
    "Fehlgeschlagen"
  ],
  "Envoi en cours": [
    "Sending",
    "Enviando",
    "Wird gesendet"
  ],
  "Interrompu": [
    "Interrupted",
    "Interrumpido",
    "Unterbrochen"
  ],
  "À vérifier": [
    "Needs review",
    "Requiere revisión",
    "Prüfung erforderlich"
  ],
  "Annulation demandée": [
    "Cancellation requested",
    "Cancelación solicitada",
    "Abbruch angefordert"
  ],
  "Arrêt en cours": [
    "Stopping",
    "Deteniendo",
    "Wird beendet"
  ],
  "Démarrage": [
    "Starting",
    "Iniciando",
    "Wird gestartet"
  ],
  "Attends la fin de la réponse.": [
    "Wait for the response to finish.",
    "Espera a que termine la respuesta.",
    "Warte auf das Ende der Antwort."
  ],
  "Aucune conversation.": [
    "No conversations.",
    "No hay conversaciones.",
    "Keine Gespräche."
  ],
  "Aucun souvenir enregistré.": [
    "No saved memories.",
    "No hay recuerdos guardados.",
    "Keine gespeicherten Erinnerungen."
  ],
  "Aucun lien de partage.": [
    "No share links.",
    "No hay enlaces compartidos.",
    "Keine Freigabelinks."
  ],
  "Aucune exécution.": [
    "No runs yet.",
    "No hay ejecuciones.",
    "Noch keine Ausführungen."
  ],
  "Aucune consigne de projet.": [
    "No project instructions.",
    "Sin instrucciones del proyecto.",
    "Keine Projektanweisungen."
  ],
  "Crée ton premier projet pour commencer.": [
    "Create your first project to get started.",
    "Crea tu primer proyecto para empezar.",
    "Erstelle dein erstes Projekt, um loszulegen."
  ],
  "Oublier ce souvenir ?": [
    "Forget this memory?",
    "¿Olvidar este recuerdo?",
    "Diese Erinnerung vergessen?"
  ],
  "Regroupe tes conversations, tes documents et tes livrables autour d’un même travail.": [
    "Keep conversations, documents and deliverables together for each project.",
    "Agrupa conversaciones, documentos y entregables de un mismo trabajo.",
    "Bündle Gespräche, Dokumente und Ergebnisse für jedes Projekt."
  ],
  "Importe des documents dans la bibliothèque pour les ajouter au projet.": [
    "Import documents into the library to add them to the project.",
    "Importa documentos a la biblioteca para añadirlos al proyecto.",
    "Importiere Dokumente in die Bibliothek, um sie dem Projekt hinzuzufügen."
  ],
  "Les fichiers créés dans les conversations apparaîtront ici.": [
    "Files created in these conversations will appear here.",
    "Los archivos creados en estas conversaciones aparecerán aquí.",
    "Dateien aus diesen Gesprächen werden hier angezeigt."
  ],
  "Ces souvenirs sont utilisés entre tes conversations. Tu peux les corriger ou les oublier.": [
    "These memories are used across your conversations. You can edit or forget them.",
    "Estos recuerdos se utilizan entre tus conversaciones. Puedes corregirlos u olvidarlos.",
    "Diese Erinnerungen werden in deinen Gesprächen verwendet. Du kannst sie bearbeiten oder löschen."
  ],
  "Toute personne disposant du lien pourra lire cette réponse et télécharger les fichiers cochés.": [
    "Anyone with the link can read this answer and download the selected files.",
    "Cualquier persona con el enlace podrá leer esta respuesta y descargar los archivos seleccionados.",
    "Jede Person mit dem Link kann diese Antwort lesen und die ausgewählten Dateien herunterladen."
  ],
  "Tu peux révoquer ce lien dans Mon espace → Partages.": [
    "You can revoke this link in My space → Shared results.",
    "Puedes revocar este enlace en Mi espacio → Resultados compartidos.",
    "Du kannst diesen Link unter Mein Bereich → Geteilte Ergebnisse widerrufen."
  ],
  "Demande un rappel ou une tâche programmée dans le chat pour commencer.": [
    "Ask for a reminder or a scheduled task in the chat to get started.",
    "Pide un recordatorio o una tarea programada en el chat para empezar.",
    "Bitte im Chat um eine Erinnerung oder eine geplante Aufgabe, um loszulegen."
  ],
  "Supprimer le projet ? Les conversations et les fichiers seront conservés.": [
    "Delete this project? Conversations and files will be kept.",
    "¿Eliminar el proyecto? Se conservarán las conversaciones y los archivos.",
    "Projekt löschen? Gespräche und Dateien bleiben erhalten."
  ]
});

const I18N = (() => {
  let lang = localStorage.getItem('kchat-language') || 'fr';
  if (!['fr','en','es','de'].includes(lang)) lang='fr';
  const originals=new WeakMap(), attributes=new WeakMap();
  const canonical=new Map();for(const [key,values]of Object.entries(UI_STRINGS))for(const value of values)canonical.set(value,key);
  const index=()=>({en:0,es:1,de:2})[lang];
  const t=text=>lang==='fr'?text:(UI_STRINGS[text]?.[index()]||text);
  const excluded=e=>e?.closest('#messages .message-content,#messages .message-files,.session-item,#account-name,#account-avatar,#library-tree .node-name,#library-preview-text,.source-title,.product-user-text,.product-session');
  function textNode(n){
    if(excluded(n.parentElement)||['SCRIPT','STYLE'].includes(n.parentElement?.tagName)||(n.parentElement?.tagName==='OPTION'&&n.parentElement.closest('.language-select')))return;
    let original=originals.get(n);
    if(!original||n.textContent!==original.last){const trimmed=n.textContent.trim();const source=canonical.get(trimmed);original={base:source?n.textContent.replace(trimmed,source):n.textContent,last:n.textContent};originals.set(n,original);}
    const trimmed=original.base.trim();
    if(!UI_STRINGS[trimmed])return;
    const value=original.base.replace(trimmed,t(trimmed));original.last=value;if(n.textContent!==value)n.textContent=value;
  }
  function apply(root=document.body){
    if(root.nodeType===3){textNode(root);return;}
    const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let n;while(n=walk.nextNode())textNode(n);
    if(root.querySelectorAll)for(const e of root.querySelectorAll('[title],[placeholder],[aria-label]')){
      if(excluded(e))continue;let memo=attributes.get(e)||{};
      for(const attr of ['title','placeholder','aria-label']){
        const raw=e.getAttribute(attr);if(!raw)continue;
        if(!memo[attr]||raw!==memo[attr].last)memo[attr]={base:raw,last:raw};
        const translated=t(memo[attr].base);memo[attr].last=translated;if(raw!==translated)e.setAttribute(attr,translated);
      }attributes.set(e,memo);
    }
  }
  function set(value){if(!['fr','en','es','de'].includes(value))return;lang=value;localStorage.setItem('kchat-language',lang);document.documentElement.lang=lang;apply();document.querySelectorAll('.language-select').forEach(e=>e.value=lang);}
  document.addEventListener('DOMContentLoaded',()=>{set(lang);new MutationObserver(records=>{for(const r of records){if(r.type==='characterData')textNode(r.target);else for(const n of r.addedNodes)if(n.nodeType===1||n.nodeType===3)apply(n);}}).observe(document.body,{subtree:true,childList:true,characterData:true});});
  return {t,set,apply,get lang(){return lang},get locale(){return {fr:'fr-FR',en:'en-GB',es:'es-ES',de:'de-DE'}[lang]}};
})();
