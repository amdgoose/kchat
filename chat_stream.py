"""Relay native chat events without a reflection timer or automatic replay."""
import json


async def stream(client, upstream, native, headers, body):
    async with client.stream('POST', upstream+'/api/sessions/'+native+'/chat/stream',
                             headers=headers, json=body) as response:
        if response.status_code != 200:
            raise RuntimeError('Upstream status '+str(response.status_code))
        name = ''
        async for line in response.aiter_lines():
            if line.startswith('event:'):
                name = line[6:].strip()
            elif line.startswith('data:'):
                try:
                    data = json.loads(line[5:])
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    yield name, data
