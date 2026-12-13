import unittest
from unittest.mock import AsyncMock, patch
import reply_language_guard as guard


class ReplyLanguageImageTests(unittest.IsolatedAsyncioTestCase):
    async def test_image_alt_text_is_repaired_after_already_correct_first_paragraph(self):
        target = 'attachment://' + 'a' * 48
        text = "Here is the requested portrait:\n\n![Portrait d'une petite fille de 6 ans](" + target + ")"

        def translate(masked, language):
            self.assertIn("Portrait d'une petite fille", masked)
            self.assertNotIn(target, masked)
            return masked.replace("Portrait d'une petite fille de", 'Portrait of a little girl aged').replace(
                ' ans]', ']'
            )

        with (
            patch.object(
                guard.detection, 'detect', side_effect=lambda text: 'français' if 'petite fille' in text else 'anglais'
            ),
            patch.object(guard, 'translate', AsyncMock(side_effect=translate)) as repair,
        ):
            result = await guard.enforce(text, 'anglais')
        repair.assert_awaited_once()
        self.assertIn(target, result)
        self.assertIn('aged 6', result)
        self.assertNotIn('petite fille', result)

    async def test_code_and_normal_link_names_remain_protected(self):
        text = 'Here is the code.\n\n```python\n# petite fille\nprint(6)\n```\n\n[petite fille.pdf](https://example.invalid/file.pdf)'
        with (
            patch.object(
                guard.detection,
                'detect',
                side_effect=lambda value: 'français' if 'petite fille' in value else 'anglais',
            ),
            patch.object(guard, 'translate', AsyncMock()) as repair,
        ):
            result = await guard.enforce(text, 'anglais')
        self.assertEqual(result, text)
        repair.assert_not_awaited()

    async def test_missing_protected_reference_rejects_repair(self):
        text = "Portrait d'une petite fille de 6 ans\n\n![Image](attachment://" + 'a' * 48 + ')'
        with (
            patch.object(
                guard.detection,
                'detect',
                side_effect=lambda value: 'français' if 'petite fille' in value else 'anglais',
            ),
            patch.object(guard, 'translate', AsyncMock(return_value='An English portrait.')),
        ):
            result = await guard.enforce(text, 'anglais')
        self.assertEqual(result, text)


if __name__ == '__main__':
    unittest.main()
