import json
import unittest
from unittest.mock import patch, AsyncMock
import test_app
import rea_update_client as command
import rea_update
import time


class CommandTests(unittest.TestCase):
    def test_only_a_complete_human_command_matches(self):
        for text, action in [('/reaupdate', 'start'), (' /REAUPDATE check ', 'check'), ('/reaupdate status', 'status')]:
            self.assertEqual(command.parse(text), action)
        for text in ('REA update', 'explique /reaupdate', '/reaupdate https://evil.test', '/reaupdate --version 9.0.0'):
            self.assertIsNone(command.parse(text))

    def test_unpublished_release_is_reported_truthfully(self):
        text = command.render(
            {
                'state': 'completed',
                'outcome': 'awaiting_package',
                'installed': '6.5.0',
                'published': '6.5.0',
                'announced': '6.7.0',
            }
        )
        self.assertIn('6.7.0', text)
        self.assertIn('Aucune modification', text)


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_app.SecurityTests('test_activation_once_and_login')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.owner = self.fixture.activate()
        self.a = test_app.a
        self.sid = 'update-' + self.owner
        self.native = 'native-' + self.owner
        with self.a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (self.sid, self.owner, self.native, 'Update', 0),
            )

    def test_command_bypasses_llm_and_is_saved_in_chat(self):
        async def execute(native, action, progress):
            self.assertEqual((native, action), (self.native, 'check'))
            await progress('Vérification…')
            return 'REA 6.5.0 est à jour.'

        with (
            patch.object(command, 'execute', execute),
            patch.object(self.a, 'model_config', side_effect=AssertionError('No LLM should be used')),
            patch('web_image_lookup.record_turn'),
        ):
            result = self.fixture.post('/api/sessions/' + self.sid + '/chat', {'text': '/reaupdate check'})
        events = [json.loads(line[6:]) for line in result.text.splitlines() if line.startswith('data: ')]
        final = next(e for e in events if e['type'] == 'complete')
        self.assertEqual(final['stats']['workflow'], 'rea_update')
        self.assertEqual(final['stats']['total_tokens'], 0)
        self.assertIn('à jour', final['text'])

    def test_nonoperator_cannot_start_a_global_update(self):
        import sandbox_service as service
        from fastapi.testclient import TestClient

        with (
            patch.object(service, 'authorize'),
            patch.object(rea_update, 'allowed', return_value=False),
            patch.object(service.UPDATER, 'start') as start,
        ):
            response = TestClient(service.app).post('/rea/update', json={'native': self.native, 'action': 'start'})
        self.assertEqual(response.status_code, 403)
        start.assert_not_called()

    def test_busy_workspace_is_not_restarted_by_an_update(self):
        import sandbox_service as service

        box = {'image': 'kchat-private-tools:rea-v2', 'active_calls': 1, 'used': time.time() - 30}
        with (
            patch.dict(service.boxes, {self.owner: box}, clear=True),
            patch.object(
                rea_update, 'descriptor', return_value={'image': 'kchat-private-tools:rea-update-6.6.0-' + 'b' * 12}
            ),
            patch.object(service, 'stop') as stop,
        ):
            self.assertIs(service.ensure(self.owner), box)
            stop.assert_not_called()

    def test_snapshot_failure_keeps_the_original_workspace(self):
        import sandbox_service as service

        box = {
            'image': 'kchat-private-tools:rea-v2',
            'active_calls': 0,
            'used': time.time() - 30,
            'native_initialized': True,
        }
        with (
            patch.dict(service.boxes, {self.owner: box}, clear=True),
            patch.object(
                rea_update, 'descriptor', return_value={'image': 'kchat-private-tools:rea-update-6.6.0-' + 'b' * 12}
            ),
            patch.object(service, 'worker_call', side_effect=[{'running': False}, {'data': 'snapshot'}]),
            patch.object(service.runtime_state, 'save', side_effect=ValueError('quota')),
            patch.object(service, 'stop') as stop,
        ):
            self.assertIs(service.ensure(self.owner), box)
            stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
