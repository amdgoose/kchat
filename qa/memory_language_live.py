"""Real-model regression for remembered reply language with French UI settings."""

import asyncio
import json
from pathlib import Path
import re
import sys
import unicodedata

import httpx


def plain(text):
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()


def spanish(text):
    value = plain(text)
    assert re.search(r'\b(hola|estoy|como|gracias|ayudarte|puedo|encuentro|todo|necesitas|listo|y tu)\b', value), text
    assert not re.search(r'\b(et|toi|vous|comment|puis.je|aujourd.hui|je|t.aider|bonjour|salut|merci|ici)\b', value), (
        text
    )


def french(text):
    value = plain(text)
    assert re.search(r'\b(je|toi|vous|merci|bonjour|salut|tout|ca va|t.aider)\b', value), text
    assert not re.search(r'\b(hola|estoy|ayudarte|puedo|gracias)\b', value), text


def english(text):
    value = plain(text)
    assert re.search(r'\b(i|thanks|thank|you|well|doing|help|ready|good|fine)\b', value), text
    assert not re.search(r'\b(merci|bonjour|je|puis|toi|vous)\b', value), text


def german(text):
    value = plain(text)
    assert re.search(r'\b(mir|ich|danke|dir|helfen|geht|gut|bereit)\b', value), text
    assert not re.search(r'\b(merci|bonjour|je|puis|toi|vous)\b', value), text


async def run(fixture):
    base = fixture['base_url']
    clients = [
        httpx.AsyncClient(
            base_url=base,
            cookies={'kchat_session': token},
            headers={'Origin': base, 'X-KChat-Request': '1'},
            timeout=240,
            trust_env=False,
        )
        for token in fixture['cookies']
    ]
    sessions = []
    report = []

    async def post(client, path, payload):
        response = await client.post('/api' + path, json=payload)
        response.raise_for_status()
        return response.json()

    async def session(client):
        value = await post(client, '/sessions', {})
        sessions.append((client, value['id']))
        return value['id']

    async def answer(client, sid, label, text, validate):
        final = None
        async with client.stream(
            'POST', '/api/sessions/' + sid + '/chat', json={'text': text, 'files': [], 'documents': []}
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith('data: '):
                    continue
                event = json.loads(line[6:])
                if event['type'] == 'error':
                    raise AssertionError(event['text'])
                if event['type'] == 'complete':
                    final = event
        assert final, label
        print(json.dumps({'case': label, 'answer': final['text']}, ensure_ascii=False), flush=True)
        validate(final['text'])
        report.append({'case': label, 'answer': final['text'], 'model': final['stats']['model']})

    try:
        for client in clients:
            await post(client, '/profile/preferences', {'language': 'fr', 'theme': 'khassoum', 'color': 'lime'})
        client = clients[0]
        await post(client, '/personal/memory', {'action': 'forget', 'name': 'Langue'})
        old = await session(client)
        await answer(client, old, 'before_memory_french_history', 'Comment vas-tu ?', french)
        await post(
            client,
            '/personal/memory',
            {'action': 'save', 'name': 'Langue', 'text': 'Je veux que tu me repondes en espagnol'},
        )
        await answer(client, old, 'spanish_in_existing_french_conversation', 'comment vas tu ?', spanish)
        fresh = await session(client)
        await answer(client, fresh, 'spanish_in_new_conversation', 'comment vas tu ?', spanish)
        await answer(
            client,
            fresh,
            'current_turn_explicit_french',
            'Réponds en français pour cette réponse. Comment vas-tu ?',
            french,
        )
        await answer(
            client, fresh, 'spanish_preference_still_applies_next_turn', 'Et maintenant, comment vas-tu ?', spanish
        )
        await answer(clients[1], await session(clients[1]), 'other_account_stays_french', 'Comment vas-tu ?', french)
        await post(client, '/personal/memory', {'action': 'forget', 'name': 'Langue'})
        await answer(
            client, await session(client), 'forgotten_preference_returns_to_french', 'Comment vas-tu ?', french
        )
        for code, validate in [('en', english), ('de', german), ('es', spanish)]:
            await post(clients[1], '/profile/preferences', {'language': code, 'theme': 'khassoum', 'color': 'lime'})
            for question in ['Comment vas-tu ?', 'comment vas tu ?']:
                await answer(
                    clients[1],
                    await session(clients[1]),
                    'no_memory_uses_interface_' + code + '_' + question,
                    question,
                    validate,
                )
        preferences = (await client.get('/api/profile')).json()['preferences']
        assert preferences['language'] == 'fr', preferences
        return {'status': 'PASS', 'interface_language': 'fr', 'cases': report}
    finally:
        await post(clients[0], '/personal/memory', {'action': 'forget', 'name': 'Langue'})
        await post(clients[1], '/profile/preferences', {'language': 'fr', 'theme': 'khassoum', 'color': 'lime'})
        for client, sid in reversed(sessions):
            response = await client.post('/api/sessions/' + sid + '/delete', json={})
            assert response.status_code == 200, response.text
        for client in clients:
            await client.aclose()


if __name__ == '__main__':
    result = asyncio.run(run(json.loads(Path(sys.argv[1]).read_text())))
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False))
