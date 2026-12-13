import asyncio
import unittest
from unittest.mock import patch
import chat_stream


class StreamTests(unittest.IsolatedAsyncioTestCase):
    def test_media_stage_stays_visible_and_does_not_expose_tool_arguments(self):
        for name in ('kchat_generate_video', 'khassoum_generate_video', 'video_generate'):
            status = chat_stream.tool_status(
                'tool.started',
                {'tool_name': name, 'preview': '/private/image.png', 'args': {'image': '/private/image.png'}},
            )
            self.assertTrue(status['persistent'])
            self.assertIn('vidéo', status['text'])
            self.assertNotIn('/private', str(status))

    def test_tool_end_or_failure_releases_pinned_activity(self):
        for event in ('tool.completed', 'tool.failed'):
            self.assertFalse(chat_stream.tool_status(event, {'tool_name': 'kchat_generate_video'})['persistent'])
        self.assertTrue(chat_stream.tool_status('tool.started', {'tool_name': 'web_search'})['persistent'])
        self.assertFalse(chat_stream.tool_status('tool.completed', {'tool_name': 'web_search'})['persistent'])

    async def test_long_reflection_is_relayed_without_stop_or_replay(self):
        requests = []
        closed = []

        class Response:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                closed.append(True)

            async def aiter_lines(self):
                yield 'event: tool.progress'
                yield 'data: {"tool_name":"_thinking"}'
                # Simulate elapsed wall time beyond both former thresholds.
                with patch('time.monotonic', return_value=base + 300):
                    yield 'event: assistant.delta'
                    yield 'data: {"delta":"Bonjour"}'
                    yield 'event: run.completed'
                    yield 'data: {}'

        class Client:
            def stream(self, *args, **kwargs):
                requests.append((args, kwargs))
                return Response()

        import time

        base = time.monotonic()
        result = [event async for event in chat_stream.stream(Client(), 'http://local', 'sid', {}, {})]
        self.assertEqual([event[0] for event in result], ['tool.progress', 'assistant.delta', 'run.completed'])
        self.assertEqual(len(requests), 1)
        self.assertEqual(closed, [True])

    async def test_disconnect_propagates_without_replaying_action(self):
        requests = []

        class Response:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def aiter_lines(self):
                yield 'event: tool.completed'
                yield 'data: {"tool_name":"kchat_send_message"}'
                raise ConnectionError('Disconnected')

        class Client:
            def stream(self, *args, **kwargs):
                requests.append(True)
                return Response()

        with self.assertRaises(ConnectionError):
            async for _ in chat_stream.stream(Client(), 'http://local', 'sid', {}, {}):
                pass
        self.assertEqual(len(requests), 1)


if __name__ == '__main__':
    unittest.main()
