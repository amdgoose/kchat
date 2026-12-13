"""Do not record an interactive turn as complete without visible output."""

import re


class MissingResponse(ValueError):
    pass


def claims_attachment(text):
    prose = re.sub(r'```[\s\S]*?```|`[^`\n]*`', ' ', text or '')
    return bool(
        re.search(
            r'\b(?:est|sont)\s+(?:(?:bien|maintenant|désormais)\s+)?joint(?:e|s|es)?\b'
            r'|\bje\s+(?:te|vous)\s+(?:livre|joins|envoie)\b[^.!?]{0,180}\bpi[eè]ce\s+jointe\b'
            r'|\b(?:is|are)\s+(?:now\s+)?attached\b|\b(?:i(?:\x27ve| have)|we(?:\x27ve| have))\s+attached\b'
            r'|\b(?:ist|sind)\s+angehängt\b|(?:الملف|الصورة|النتيجة)\s+مرفق',
            prose,
            re.I,
        )
    )


def require_output(text, files, language='français', *, expected_artifact=False):
    if expected_artifact and not files and claims_attachment(text):
        messages = {
            'français': 'Le moteur annonce une pièce jointe, mais aucun fichier n’a été livré. Ta demande est conservée ; tu peux réessayer.',
            'anglais': 'The model claimed an attachment, but no file was delivered. Your request is saved; you can retry.',
            'allemand': 'Das Modell hat einen Anhang angekündigt, aber keine Datei geliefert. Deine Anfrage ist gespeichert; du kannst es erneut versuchen.',
            'arabe': 'أعلن النموذج عن مرفق، لكن لم يتم تسليم أي ملف. طلبك محفوظ ويمكنك المحاولة مجددًا.',
        }
        raise MissingResponse(messages.get(language, messages['anglais']))
    if str(text or '').strip() not in ('', '[SILENT]', 'NO_REPLY'):
        return text
    if files:
        captions = {
            'français': 'Voici le résultat en pièce jointe.',
            'anglais': 'The result is attached.',
            'allemand': 'Das Ergebnis ist angehängt.',
            'arabe': 'النتيجة مرفقة.',
        }
        return captions.get(language, captions['anglais'])
    messages = {
        'français': 'Le moteur n’a renvoyé ni réponse exploitable ni fichier. Ta demande est conservée ; tu peux réessayer.',
        'anglais': 'The model returned no usable answer or attachment. Your request is saved; you can retry.',
        'allemand': 'Das Modell hat weder eine nutzbare Antwort noch eine Datei geliefert. Deine Anfrage ist gespeichert; du kannst es erneut versuchen.',
        'arabe': 'لم يُرجع النموذج إجابة قابلة للاستخدام أو ملفًا. طلبك محفوظ ويمكنك المحاولة مجددًا.',
    }
    raise MissingResponse(messages.get(language, messages['anglais']))
