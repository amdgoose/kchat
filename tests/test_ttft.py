import unittest
from unittest.mock import patch
import reply_language_guard as guard
from public_text import PublicTextStream
from gateway.platforms.api_server_model_options import request_tool_choice_overrides
import turn_generation
import turn_queue
from types import SimpleNamespace
from unittest.mock import MagicMock


class StreamTests(unittest.TestCase):
    def test_short_french_sentence_is_visible_before_final(self):
        for text in ['Bonjour ! ', 'Je suis prêt à vous aider. ', 'Le résultat demandé est trente-deux. ']:
            stream = guard.Stream('français')
            out = ''.join(stream.feed(c) for c in text)
            self.assertEqual(out, text)
        self.assertEqual(guard.Stream('français').feed('La capitale de l’Italie est Rome. '), '')

    def test_greeting_does_not_unlock_foreign_remainder(self):
        for foreign in ['Die Hauptstadt von Italien ist Rom. ' * 4, 'The capital of Italy is Rome. ' * 4]:
            stream = guard.Stream('français')
            out = ''.join(stream.feed(c) for c in 'Bonjour ! ' + foreign)
            self.assertEqual(out, 'Bonjour ! ')

    def test_code_streams_and_following_prose_is_checked(self):
        source = '```python\ndef is_even(n):\n    return n % 2 == 0\n```\n'
        foreign = 'Die Hauptstadt von Italien ist Rom. ' * 4
        for split in range(len(source) + 1):
            stream = guard.Stream('français')
            out = stream.feed(source[:split]) + stream.feed(source[split:]) + stream.feed(foreign)
            self.assertEqual(out, source, split)

    def test_wrong_language_stays_blocked_until_reset(self):
        stream = guard.Stream('français')
        self.assertEqual(stream.feed('The capital of Italy is Rome. ' * 4), '')
        self.assertEqual(stream.feed('Bonjour ! '), '')
        stream.reset()
        self.assertEqual(stream.feed('Bonjour ! '), 'Bonjour ! ')

    def test_large_delta_keeps_exact_text_without_recursion(self):
        text = 'Bonjour ! ' * 1200
        self.assertEqual(guard.Stream('français').feed(text), text)

    def test_privacy_filter_remains_before_language_stream(self):
        for ref in ['MEDIA: /home/arnaud/private.png', 'file:///tmp/private.png', 'sandbox:/mnt/data/private.png']:
            privacy = PublicTextStream()
            language = guard.Stream('français')
            text = 'Voici le résultat demandé.\n' + ref + '\nBonne journée !\n'
            out = ''.join(language.feed(privacy.feed(c)) for c in text)
            self.assertNotIn('private', out)
            self.assertNotIn('MEDIA', out)
            self.assertNotIn('/home', out)

    def test_budget_is_copied_validated_and_does_not_change_visible_cap(self):
        base = {'extra_body': {'max_tokens': 32768, 'chat_template_kwargs': {'enable_thinking': True}}}
        result = request_tool_choice_overrides({'thinking_token_budget': 512}, base)
        self.assertEqual(result['extra_body']['thinking_token_budget'], 512)
        self.assertEqual(result['extra_body']['max_tokens'], 32768)
        self.assertNotIn('thinking_token_budget', base['extra_body'])
        for value in [-1, 8193, True, '512', 1.5]:
            self.assertIs(request_tool_choice_overrides({'thinking_token_budget': value}, base), base)

    def test_brief_information_keeps_difficult_requests_reasoning(self):
        for text in [
            'Quelle est la capitale de l’Italie ? Réponds en une phrase, sans outil.',
            'Quelle est la capitale de l’Italie ? Réponds en une seule phrase, sans outil.',
            'Explique en quatre phrases pourquoi le ciel est bleu. Sans outil.',
            'In English, explain in three sentences why the sky is blue. Do not use any tools.',
        ]:
            self.assertEqual(turn_generation.profile(text), 'direct', text)
        for text in [
            'Quelle est la solution de cette équation en une phrase, sans outil : 2*x=8 ?',
            'Explique la preuve du théorème en trois phrases, sans outil.',
            'Explique mon diagnostic médical en une phrase, sans outil.',
            'Quel investissement financier choisir ? En une phrase sans outil.',
            'Explique cet algorithme en quatre phrases sans outil.',
            'Explique pourquoi le ciel est bleu.',
            'Analyse en profondeur le problème.',
        ]:
            self.assertNotEqual(turn_generation.profile(text), 'direct', text)
        self.assertIsNone(turn_generation.thinking_budget(None, 'another-model'))
        self.assertIsNone(turn_generation.thinking_budget('direct', 'qwen3.6-35b-a3b'))
        self.assertIsNone(turn_generation.thinking_budget(None, 'qwen3.6-35b-a3b'))
        self.assertGreater(turn_generation.thinking_budget('precise', 'qwen3.6-35b-a3b'), 0)


class TimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_only_reply_records_actual_first_text(self):
        app = SimpleNamespace(db=MagicMock())
        app.db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
        with patch.object(turn_queue.time, 'monotonic', side_effect=[100.0, 103.0]):
            q = turn_queue.TurnEvents(app, 'own-session')
            q.admitted = 101.0
            event = {'type': 'complete', 'text': 'Bonjour !'}
            await q.put(event)
        self.assertEqual(event['stats']['first_text_seconds'], 3.0)
        self.assertEqual(event['stats']['queue_seconds'], 1.0)

    async def test_completion_does_not_replace_first_streamed_text(self):
        app = SimpleNamespace(db=MagicMock())
        app.db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
        with patch.object(turn_queue.time, 'monotonic', side_effect=[100.0, 102.0, 105.0]):
            q = turn_queue.TurnEvents(app, 'own-session')
            q.admitted = 100.0
            await q.put({'type': 'delta', 'text': 'Bonjour'})
            event = {'type': 'complete', 'text': 'Bonjour !'}
            await q.put(event)
        self.assertEqual(event['stats']['first_text_seconds'], 2.0)


if __name__ == '__main__':
    unittest.main()
