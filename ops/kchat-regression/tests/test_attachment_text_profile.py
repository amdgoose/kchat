import unittest
from public_text import clean_attachment_markers


class AttachmentTextTests(unittest.TestCase):
    def test_actual_attached_video_marker_does_not_pollute_an_english_answer(self):
        fid = 'a' * 48
        text = 'Here is the video of the girl speaking.\n\n[VIDEO: ' + fid + ']'
        self.assertEqual(clean_attachment_markers(text, [{'id': fid}]), 'Here is the video of the girl speaking.')

    def test_unresolved_or_foreign_reference_is_not_silently_removed(self):
        text = '[VIDEO: ' + '1' * 48 + ']'
        self.assertEqual(clean_attachment_markers(text, [{'id': '2' * 48}]), text)

    def test_human_text_inline_references_and_code_examples_are_preserved(self):
        fid = '1' * 48
        literal = 'Example [VIDEO: ' + fid + ']\n```text\n[VIDEO: ' + fid + ']\n```'
        self.assertEqual(clean_attachment_markers(literal, [{'id': fid}]), literal)


if __name__ == '__main__':
    unittest.main()
