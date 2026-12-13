import json, sys, time, unittest
from unittest.mock import patch
import test_features
import app as a
import inline_code

sys.path.insert(0, '/home/arnaud/.hermes/hermes-agent')
from gateway.platforms.api_server_model_options import request_tool_choice_overrides as _request_reply_overrides


class InlineIntentTests(unittest.TestCase):
    def test_direct_source_requests(self):
        for text in [
            'ecrit moi le code python pour une fractale de mandelbrot',
            'Écris-moi le code Python de Tetris',
            'Can you write Python code for a Mandelbrot fractal?',
            'Donne le code ici sans l’exécuter',
            'Write a Python script, do not run it',
        ]:
            with self.subTest(text=text):
                self.assertTrue(inline_code.requested(text))

    def test_tools_and_context_tasks_stay_available(self):
        for text in [
            'Écris le code puis teste-le',
            'Écris le code et compile un binaire Windows',
            'Donne un fichier Python à télécharger',
            'Écris le code et envoie le par WhatsApp',
            'Écris le code à partir de https://example.invalid/spec',
            'Écris le code selon la dernière version de cette API',
            'Crée une application Windows de Tetris',
            'Corrige le code de mon projet',
            'Explique cette citation : « écris le code Python »',
            'Fais-moi une image de Mandelbrot',
            'Crée un PDF avec le code Python',
        ]:
            with self.subTest(text=text):
                self.assertFalse(inline_code.requested(text))
        self.assertFalse(inline_code.requested('Écris le code Python', has_context=True))

    def test_request_override_does_not_mutate_global_sampling(self):
        original = {'extra_body': {'temperature': 1.0, 'chat_template_kwargs': {'enable_thinking': True}}}
        before = json.dumps(original, sort_keys=True)
        selected = _request_reply_overrides({'tool_choice': 'none'}, original)
        self.assertEqual(selected['tool_choice'], 'none')
        selected['extra_body']['chat_template_kwargs']['enable_thinking'] = False
        self.assertEqual(json.dumps(original, sort_keys=True), before)
        self.assertIs(_request_reply_overrides({}, original), original)
        self.assertIs(_request_reply_overrides({'tool_choice': 'invalid'}, original), original)


class ChatRequestTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def test_inline_then_agent_task_do_not_leak_policy(self):
        sid = a.secrets.token_hex(16)
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'inline-' + sid, 'Code', time.time()),
            )
        captured = []

        async def stream(client, upstream, native, headers, body):
            captured.append(body)
            yield 'assistant.delta', {'delta': 'Voici du code.\n'}
            yield 'assistant.completed', {'content': 'Voici du code.', 'runtime': {'model': 'test'}}
            yield 'run.completed', {'usage': {'input_tokens': 10, 'output_tokens': 4, 'total_tokens': 14}}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'test'}),
            patch.object(a, 'headers', return_value={}),
        ):
            for text in ['ecrit moi le code python pour une fractale de mandelbrot', 'Écris le code et teste-le']:
                response = self.c.post(
                    '/api/sessions/' + sid + '/chat', json={'text': text, 'files': [], 'documents': []}, headers=self.h
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('"type": "complete"', response.text)
        self.assertEqual(captured[0]['model_options']['tool_choice'], 'none')
        self.assertIn('[LIVRABLE CODE DANS LE CHAT]', captured[0]['message'])
        self.assertNotEqual(captured[1].get('model_options', {}).get('tool_choice'), 'none')
        self.assertNotIn('[LIVRABLE CODE DANS LE CHAT]', captured[1]['message'])
        self.assertEqual(captured[0]['system_message'], captured[1]['system_message'])


if __name__ == '__main__':
    unittest.main()
