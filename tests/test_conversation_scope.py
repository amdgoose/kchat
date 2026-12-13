import json, secrets, time, unittest
from unittest.mock import patch
import test_features
import app as a
import conversation_scope as scope
import inline_code


class IntentTests(unittest.TestCase):
    def test_greeting_only_does_not_capture_real_tasks_or_context(self):
        for text in ['salut', 'Bonjour !', 'Bonsoir Khassoum', 'hello 👋']:
            self.assertTrue(scope.greeting_only(text), text)
        for text in [
            'Salut, crée une calculatrice',
            'Bonjour, reprends mon projet',
            'Salut et affiche le code',
            'Quelle heure est-il ?',
            'Merci, continue',
            'Explique « salut »',
        ]:
            self.assertFalse(scope.greeting_only(text), text)
        self.assertFalse(scope.greeting_only('salut', has_context=True))

    def test_source_request_variants_match_real_user_phrasing(self):
        for text in [
            "tu m'affiche le code d'une fractale de mandelbrot ?",
            'tu peux me faire le code python pour un jeu de tetris',
            'Peux-tu afficher le code Python ici ?',
        ]:
            self.assertTrue(inline_code.requested(text), text)
        for text in [
            'Tu peux me faire le code et le compiler ?',
            'Affiche le code du fichier joint',
            'Fais-moi une application Windows',
        ]:
            self.assertFalse(inline_code.requested(text), text)


class ChatScopeTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def test_new_conversation_does_not_reactivate_other_session_or_memory(self):
        old, new = secrets.token_hex(16), secrets.token_hex(16)
        with a.db() as db:
            for sid in (old, new):
                db.execute(
                    'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                    (sid, self.owner, 'scope-' + sid, 'QA', time.time()),
                )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (old, 'user', 'Crée une calculatrice en C# WinForms', '[]', time.time()),
            )
            db.execute(
                'INSERT INTO personal_notes VALUES (?,?,?,?)',
                (self.owner, 'previous_project', 'Le dernier projet était une calculatrice C# WinForms.', time.time()),
            )
        captured = []

        async def stream(client, upstream, native, headers, body):
            captured.append(body)
            yield 'assistant.completed', {'content': "Salut ! Comment je peux t’aider ?"}
            yield 'run.completed', {}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            for text in ['salut', 'Reprends explicitement mon ancien projet de calculatrice']:
                response = self.c.post(
                    '/api/sessions/' + new + '/chat', json={'text': text, 'files': [], 'documents': []}, headers=self.h
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('"type": "complete"', response.text)
        self.assertIn('premier message', captured[0]['message'])
        self.assertIn('seulement une salutation', captured[0]['message'])
        self.assertEqual(captured[0]['model_options']['tool_choice'], 'none')
        self.assertNotIn('Crée une calculatrice', captured[0]['message'])
        self.assertIn('previous_project', captured[0]['system_message'])
        self.assertEqual(captured[1]['model_options']['generation_profile'], 'precise')
        self.assertNotIn('tool_choice', captured[1]['model_options'])
        self.assertNotIn('premier message', captured[1]['message'])
        self.assertEqual(captured[0]['system_message'], captured[1]['system_message'])
        for body in captured:
            self.assertEqual(body['message'], body['message'].rstrip())
