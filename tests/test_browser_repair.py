import unittest
from unittest.mock import patch, MagicMock
import test_features
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'browser_repair_tools', Path(__file__).resolve().parent.parent / 'sandbox_tools.py'
)
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


class BrowserAttachmentTests(unittest.TestCase):
    def test_workspace_transport_does_not_claim_attached_image_missing(self):
        spec = importlib.util.spec_from_file_location(
            'repair_public_text', Path(__file__).resolve().parent.parent / 'public_text.py'
        )
        public = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(public)
        self.assertEqual(
            public.public_final_text('[Fichier média indisponible: /workspace/images/gpu.jpg]\nSource AMD'),
            'Source AMD',
        )
        value = 'Voici le fichier.\nMEDIA:/workspace/images/gpu.jpg\nSource AMD'
        for split in range(len(value) + 1):
            stream = public.PublicTextStream()
            visible = stream.feed(value[:split]) + stream.feed(value[split:])
            self.assertNotIn('/workspace', visible)

    def test_download_and_display_exports_exact_file(self):
        download = {
            'downloaded': True,
            'path': 'images/amd.jpg',
            'content_type': 'image/jpeg',
            'url': 'https://www.amd.com/real.jpg',
        }

        def call(kind, args, native):
            self.assertEqual(native, 'own-native')
            if kind == 'browser':
                return dict(download)
            self.assertEqual(args, {'action': 'export', 'path': 'images/amd.jpg'})
            return {'attachment_id': 'owned-image', 'mime': 'image/jpeg'}

        with (
            patch.object(tools, 'inline_image_requested', return_value=True),
            patch.object(tools, 'call', side_effect=call),
        ):
            result = tools.browser({'action': 'download'}, 'own-native')
        self.assertEqual(result['attachment_id'], 'owned-image')
        self.assertEqual(result['url'], download['url'])

    def test_document_material_does_not_attach_extra_images(self):
        with (
            patch.object(tools, 'inline_image_requested', return_value=False),
            patch.object(
                tools,
                'call',
                return_value={'downloaded': True, 'path': 'materials/a.jpg', 'content_type': 'image/jpeg'},
            ) as call,
        ):
            result = tools.browser({'action': 'download'}, 'own-native')
        self.assertNotIn('attachment_id', result)
        call.assert_called_once()

    def test_failed_download_never_exports_a_stale_file(self):
        with (
            patch.object(tools, 'inline_image_requested', return_value=True),
            patch.object(tools, 'call', return_value={'error': 'HTTP 403'}) as call,
        ):
            result = tools.browser({'action': 'download'}, 'own-native')
        self.assertEqual(result['error'], 'HTTP 403')
        call.assert_called_once()

    def test_export_failure_does_not_claim_image_attached(self):
        with (
            patch.object(tools, 'inline_image_requested', return_value=True),
            patch.object(
                tools,
                'call',
                side_effect=[
                    {'downloaded': True, 'path': 'a.jpg', 'content_type': 'image/jpeg'},
                    {'error': 'Export failed'},
                ],
            ),
        ):
            result = tools.browser({'action': 'download'}, 'own-native')
        self.assertNotIn('attachment_id', result)
        self.assertEqual(result['attachment_error'], 'Export failed')

    def test_intent_is_read_only_from_owned_conversation(self):
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = ("Trouve sur AMD une image d'un GPU et affiche-la ici",)
        context = MagicMock()
        context.__enter__.return_value = db
        with (
            patch.object(tools.account, 'identity', return_value={'id': 'owner', 'session': 'owned-session'}),
            patch.object(tools.account, 'db', return_value=context),
        ):
            self.assertTrue(tools.inline_image_requested('own-native'))
        self.assertEqual(db.execute.call_args.args[1], ('owned-session',))
