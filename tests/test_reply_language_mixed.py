import unittest
from unittest.mock import AsyncMock, patch
import reply_language_guard as guard


class MixedLanguageTests(unittest.IsolatedAsyncioTestCase):
    async def test_embedded_foreign_words_repaired_even_if_paragraph_is_french(self):
        text = 'La RAM sert au processeur ; cette mémoire专门的 accompagne le GPU.'
        with (
            patch.object(guard.detection, 'detect', return_value='français'),
            patch.object(
                guard, 'translate', AsyncMock(return_value=text.replace('mémoire专门的', 'mémoire dédiée'))
            ) as translate,
        ):
            result = await guard.enforce(text, 'français')
        translate.assert_awaited_once()
        self.assertIn('mémoire dédiée', result)
        self.assertNotIn('专门的', result)

    async def test_quoted_foreign_examples_code_and_links_unchanged(self):
        text = 'Le mot « 你好 » est cité.\n\n```python\nlabel="专门的"\n```\n\n[专门的](https://example.invalid/你好)'
        with (
            patch.object(guard.detection, 'detect', return_value='français'),
            patch.object(guard, 'translate', AsyncMock()) as translate,
        ):
            self.assertEqual(await guard.enforce(text, 'français'), text)
        translate.assert_not_awaited()

    async def test_failed_mixed_language_repair_rejected(self):
        text = 'La mémoire专门的 du GPU est spécialisée.'
        with (
            patch.object(guard.detection, 'detect', return_value='français'),
            patch.object(guard, 'translate', AsyncMock(return_value=text)),
        ):
            self.assertEqual(await guard.enforce(text, 'français'), text)


if __name__ == '__main__':
    unittest.main()
