import base64, io, unittest
from unittest.mock import patch, MagicMock
from PIL import Image
import test_features
import web_image_lookup as lookup
import sandbox_service as service
import native_capabilities

REQUEST = "Peux tu me trouver sur le site AMD une image d'un GPU et tu me l'affiche ici"


class WebImageLookupTests(unittest.TestCase):
    def test_creation_documents_and_private_uploads_do_not_match(self):
        self.assertEqual(lookup.intent(REQUEST)['domain'], 'amd.com')
        self.assertEqual(lookup.intent('Find a picture on example.org and show it here')['domain'], 'example.org')
        for text in (
            'Génère une image de GPU AMD',
            'Trouve des images AMD pour un document PDF et affiche-le ici',
            'Retouche cette image AMD et affiche-la ici',
            'Lis mon fichier',
        ):
            self.assertIsNone(lookup.intent(text))
        self.assertFalse(lookup.owned('amd.com.attacker.invalid', 'amd.com'))
        self.assertTrue(lookup.owned('newsroom.amd.com', 'amd.com'))

    def exercise(self, invalid=False, redirect=False, subject=True):
        context = MagicMock()
        db = context.__enter__.return_value
        db.execute.return_value.fetchone.return_value = (REQUEST,)
        source = 'https://newsroom.amd.com/news/gpu'
        image = 'https://newsroom.amd.com/images/gpu.png'
        data = io.BytesIO()
        Image.new('RGB', (640, 360), 'blue').save(data, format='JPEG')
        raw = b'<html>error</html>' if invalid else data.getvalue()
        calls = []

        def command(user, args):
            self.assertEqual(user['id'], 'owner')
            calls.append(args)
            if args['action'] == 'navigate':
                return {'url': source, 'images': [{'src': image, 'alt': 'GPU product', 'width': 640, 'height': 360}]}
            return {
                'downloaded': True,
                'path': 'images/site-image-download.bin',
                'url': 'https://attacker.invalid/image' if redirect else image,
            }

        with (
            patch.object(lookup, 'matches_subject', return_value=subject),
            patch.object(lookup.account, 'identity', return_value={'id': 'owner', 'session': 'own-session'}),
            patch.object(lookup.account, 'db', return_value=context),
            patch.object(native_capabilities, 'dispatch', return_value={'data': {'web': [{'url': source}]}}),
            patch.object(service, 'run_command', side_effect=command),
            patch.object(service, 'native_file_bytes', return_value=raw),
            patch.object(
                service, 'export', return_value={'attachment_id': 'owned-image', 'mime': 'image/jpeg'}
            ) as export,
        ):
            result = lookup.lookup('own-native')
        self.assertEqual(db.execute.call_args.args[1], ('own-session',))
        return result, export, calls

    def test_actual_bytes_verified_and_jpeg_named_correctly(self):
        result, export, calls = self.exercise()
        self.assertTrue(result['success'], result)
        self.assertEqual(result['source_page'], 'https://newsroom.amd.com/news/gpu')
        args = export.call_args.args
        self.assertEqual(args[0]['id'], 'owner')
        self.assertEqual(args[1]['name'], 'amd-image.jpg')
        self.assertTrue(base64.b64decode(args[1]['data']).startswith(b'\xff\xd8'))

    def test_unrelated_image_never_attached(self):
        result, export, calls = self.exercise(subject=False)
        self.assertFalse(result['success'])
        export.assert_not_called()

    def test_html_download_never_attached_as_image(self):
        result, export, calls = self.exercise(invalid=True)
        self.assertFalse(result['success'])
        export.assert_not_called()

    def test_redirect_to_another_source_never_substituted(self):
        result, export, calls = self.exercise(redirect=True)
        self.assertFalse(result['success'])
        export.assert_not_called()


if __name__ == '__main__':
    unittest.main()
