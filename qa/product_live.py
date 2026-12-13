"""Real model acceptance. Run only with operator-prepared disposable accounts.

The fixture file contains base_url and at least four temporary login cookies.
Native conversations created here are deleted in finally. No outbound messages
or scheduled executions are requested by this test.
"""

import asyncio
import json
from pathlib import Path
import sys
import time

import httpx


async def run(fixtures):
    base = fixtures['base_url']
    clients = [
        httpx.AsyncClient(
            base_url=base,
            cookies={'kchat_session': token},
            headers={'Origin': base, 'X-KChat-Request': '1'},
            timeout=300,
            trust_env=False,
        )
        for token in fixtures['cookies']
    ]
    sessions = []
    report = {}

    async def post(client, path, data):
        response = await client.post('/api' + path, json=data)
        response.raise_for_status()
        return response.json()

    async def create(client):
        session = await post(client, '/sessions', {})
        sessions.append((client, session['id']))
        return session['id']

    async def chat(client, sid, payload):
        result = None
        statuses = []
        async with client.stream('POST', '/api/sessions/' + sid + '/chat', json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith('data: '):
                    continue
                event = json.loads(line[6:])
                if event['type'] == 'error':
                    raise AssertionError(event['text'])
                if event['type'] == 'status':
                    statuses.append(event)
                if event['type'] == 'complete':
                    result = event
        assert result and result['message_id'], 'Missing durable result'
        return result, statuses

    try:
        client = clients[0]
        deadline = time.monotonic() + 30
        while True:
            try:
                response = await client.get('/health')
                response.raise_for_status()
                break
            except httpx.HTTPError:
                if time.monotonic() >= deadline:
                    raise
                await asyncio.sleep(0.25)
        documents = []
        for name, text in [
            ('aa-transport.txt', 'Le véhicule électrique est une automobile bleue.'),
            (
                'zz-devoir.txt',
                'La date limite de remise du devoir est le 12 décembre. Le code du dossier est VERVEINE-742.',
            ),
        ]:
            response = await client.post('/api/library/upload', params={'name': name}, content=text.encode())
            response.raise_for_status()
            documents.append(response.json()['id'])
        project = await post(
            client,
            '/projects',
            {'name': 'QA modèle réel', 'instructions': 'Commence ta réponse par ATLAS.', 'documents': [documents[1]]},
        )
        sid = await create(client)
        await post(client, '/sessions/' + sid + '/project', {'project': project['id']})
        result, statuses = await chat(
            client,
            sid,
            {
                'text': 'Quel est le code du dossier dans le document du projet ? Réponds en une phrase sans outil.',
                'files': [],
                'documents': [],
            },
        )
        assert 'ATLAS' in result['text'] and 'VERVEINE-742' in result['text'], result['text']
        assert result['stats']['model'] == 'qwen3.6-35b-a3b'
        assert result['stats']['total_seconds'] > 0
        assert result['stats']['first_text_seconds'] is not None
        report['project_document'] = {
            'model': result['stats']['model'],
            'seconds': result['stats']['total_seconds'],
            'answer': result['text'],
        }

        long_text = (
            'Ce guide décrit une procédure de contrôle. Les étapes doivent être vérifiées avec soin.\n' * 850
        ) + '\n[Page 99]\nLe code final à retenir est PIVOINE-991.'
        response = await client.post(
            '/api/library/upload', params={'name': 'lecture-complete.txt'}, content=long_text.encode()
        )
        response.raise_for_status()
        long_id = response.json()['id']
        sid = await create(client)
        result, statuses = await chat(
            client,
            sid,
            {
                'text': 'Lis le document entièrement et donne son code final à retenir. Réponds en une phrase sans outil.',
                'files': [],
                'documents': [long_id],
                'document_mode': 'complete',
            },
        )
        assert 'PIVOINE-991' in result['text'], result['text']
        assert result['sources'][0]['complete']
        assert any('partie' in item['text'] for item in statuses)
        report['complete_read'] = {
            'seconds': result['stats']['total_seconds'],
            'covered_excerpts': result['sources'][0]['covered_excerpts'],
            'answer': result['text'],
        }

        queue_sessions = [await create(client) for client in clients[:4]]
        results = await asyncio.gather(
            *(
                chat(
                    client,
                    sid,
                    {
                        'text': 'Écris tous les nombres de 1 à 100, séparés par une virgule. Aucun outil, aucun fichier.',
                        'files': [],
                        'documents': [],
                    },
                )
                for client, sid in zip(clients, queue_sessions)
            )
        )
        queued = [result for result, statuses in results if any('position' in item for item in statuses)]
        assert queued and max(result['stats']['queue_seconds'] for result, statuses in results) > 0
        report['fifo_live'] = {
            'completed': len(results),
            'queued': len(queued),
            'queue_seconds': [result['stats']['queue_seconds'] for result, statuses in results],
        }
        report['status'] = 'PASS'
        return report
    finally:
        for client, sid in reversed(sessions):
            response = await client.post('/api/sessions/' + sid + '/delete', json={})
            assert response.status_code == 200, response.text
        for client in clients:
            await client.aclose()


if __name__ == '__main__':
    result = asyncio.run(run(json.loads(Path(sys.argv[1]).read_text())))
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False))
