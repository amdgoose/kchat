import json, secrets, time, unittest
from unittest.mock import patch
import test_features
import app as a


class WebsiteRoutingTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def options(self, prompt):
        sid = secrets.token_hex(16)
        with a.db() as d:
            d.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'site-' + sid, 'QA', time.time()),
            )
        bodies = []

        async def stream(client, upstream, native, headers, body):
            bodies.append(body)
            yield 'assistant.completed', {'content': 'Voici le résultat.'}
            yield 'run.completed', {}

        with (
            patch.object(a.chat_stream, 'stream', stream),
            patch.object(a, 'model_config', return_value={'default': 'qwen4-35b-a3b'}),
            patch.object(a, 'headers', return_value={}),
        ):
            response = self.c.post('/api/sessions/' + sid + '/chat', json={'text': prompt}, headers=self.h)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(bodies), 1)
        return bodies[0].get('model_options', {})

    def test_pacman_creation_and_layout_followup_use_native_low(self):
        for prompt in [
            'fais moi une jeu de pac man et publie le sur un site web',
            "le board qui n'est pas celui de pacman original",
        ]:
            with self.subTest(prompt=prompt):
                options = self.options(prompt)
                self.assertEqual(options['reasoning_effort'], 'low')
                self.assertEqual(options['thinking_token_budget'], 8192)
                self.assertNotEqual(options.get('tool_choice'), 'none')

    def test_ordinary_and_code_turns_default_to_fast_thinking(self):
        for prompt in [
            'Explique la différence entre RAM et VRAM.',
            'Résous cette équation : x + 3 = 9.',
            'Écris le code Python de Mandelbrot.',
        ]:
            with self.subTest(prompt=prompt):
                options = self.options(prompt)
                self.assertEqual(options['reasoning_effort'], 'low')
                self.assertEqual(options['thinking_token_budget'], 8192)

    def test_direct_tasks_keep_thinking_off(self):
        for prompt in ['Bonjour', 'Fais un PDF qui explique le site web et les images.']:
            with self.subTest(prompt=prompt):
                self.assertEqual(self.options(prompt)['reasoning_effort'], 'none')


if __name__ == '__main__':
    unittest.main()
