"""Real local OCR regressions; synthetic documents, isolated account database."""

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter, PdfReader
import local_ocr
import test_features as fixtures
import app as a
import features as f


def scan_bytes(kind='PDF'):
    image = Image.new('RGB', (1600, 1100), 'white')
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 40)
    for y, line in enumerate(
        [
            'DOSSIER NEBULEUSE',
            'Le budget confirme est de 7429 euros.',
            'Responsable : Camille Martin.',
            'Reference documentaire : ORCHIDEE-862.',
        ]
    ):
        draw.text((100, 130 + y * 110), line, font=font, fill='black')
    stream = io.BytesIO()
    image.save(stream, format=kind)
    return stream.getvalue()


class OcrTests(unittest.TestCase):
    def test_scanned_pdf_and_image_real_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            for suffix, kind in [('.pdf', 'PDF'), ('.png', 'PNG')]:
                path = Path(folder) / ('scan' + suffix)
                path.write_bytes(scan_bytes(kind))
                if suffix == '.pdf':
                    self.assertFalse(PdfReader(path).pages[0].extract_text().strip())
                result = local_ocr.extract(path, suffix)
                self.assertIn('7429', result['text'])
                self.assertIn('Camille Martin', result['text'])
                self.assertEqual(result['ocr_pages'], 1)
                self.assertIn('[Page 1]', result['text'])

    def test_worker_limits_and_encrypted_document(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'encrypted.pdf'
            writer = PdfWriter()
            writer.add_blank_page(300, 300)
            writer.encrypt('test-secret')
            writer.write(path)
            with self.assertRaisesRegex(local_ocr.OcrError, 'protégé'):
                local_ocr.extract(path, '.pdf')
            path.write_bytes(scan_bytes())
            result = local_ocr.extract(path, '.pdf', 50)
            self.assertTrue(result['truncated'])
            self.assertLessEqual(len(result['text']), 50)
            with patch.object(local_ocr, 'MAX_OCR_PAGES', 0):
                with self.assertRaisesRegex(local_ocr.OcrError, '100 pages'):
                    local_ocr.worker(path, '.pdf', 10000, folder)

    def test_blank_image_does_not_index_page_marker(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'blank.png'
            Image.new('RGB', (600, 600), 'white').save(path)
            result = local_ocr.extract(path, '.png')
            self.assertEqual(result['text'], '')
            self.assertEqual(result['empty_pages'], [1])

    def test_text_pdf_does_not_need_ocr(self):
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

        with tempfile.TemporaryDirectory() as folder:
            writer = PdfWriter()
            page = writer.add_blank_page(600, 800)
            font = DictionaryObject(
                {
                    NameObject('/Type'): NameObject('/Font'),
                    NameObject('/Subtype'): NameObject('/Type1'),
                    NameObject('/BaseFont'): NameObject('/Helvetica'),
                }
            )
            page[NameObject('/Resources')] = DictionaryObject(
                {NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})}
            )
            content = DecodedStreamObject()
            content.set_data(
                b'BT /F1 12 Tf 30 700 Td (This document already contains searchable text. The project budget is 9842 euros and the team leader is Alex.) Tj ET'
            )
            page[NameObject('/Contents')] = content
            path = Path(folder) / 'text.pdf'
            writer.write(path)
            result = local_ocr.extract(path, '.pdf')
            self.assertEqual(result['ocr_pages'], 0)
            self.assertIn('9842', result['text'])
            page.mediabox.upper_right = (1600, 1100)
            page.merge_page(PdfReader(io.BytesIO(scan_bytes())).pages[0])
            writer.write(path)
            result = local_ocr.extract(path, '.pdf')
            self.assertEqual(result['ocr_pages'], 1)
            self.assertIn('7429', result['text'])
            self.assertIn('9842', result['text'])


class LibraryOcrTests(unittest.TestCase):
    setUp = fixtures.FeatureTests.setUp
    post = fixtures.FeatureTests.post

    def test_real_import_retrieval_ownership_metadata_and_delete(self):
        r = self.c.post('/api/library/upload?name=scan.pdf', content=scan_bytes(), headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        nid = r.json()['id']
        self.assertEqual(r.json()['extraction']['ocr_pages'], 1)
        context, sources = f.retrieve(self.owner, [nid], 'Quel est le budget NEBULEUSE ?')
        self.assertIn('7429', context)
        self.assertEqual(sources[0]['id'], nid)
        with self.assertRaises(a.HTTPException):
            f.retrieve('another-account', [nid], 'budget')
        self.assertEqual(self.c.get('/api/library/' + nid + '/text').json()['extraction']['pages'], 1)
        self.assertEqual(self.post('/api/library/' + nid + '/delete', {}).status_code, 200)
        with a.db() as c:
            self.assertIsNone(c.execute('SELECT * FROM library_extraction WHERE document=?', (nid,)).fetchone())

    def test_failed_ocr_leaves_no_document_or_file(self):
        before = set((a.DATA / 'files').iterdir())
        with patch.object(
            local_ocr, 'extract', side_effect=local_ocr.OcrError('OCR occupé. Réessaie dans quelques instants.')
        ):
            r = self.c.post('/api/library/upload?name=broken.pdf', content=b'not-a-pdf', headers=self.h)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(before, set((a.DATA / 'files').iterdir()))
        self.assertEqual(self.c.get('/api/library').json()['nodes'], [])


if __name__ == '__main__':
    unittest.main()
