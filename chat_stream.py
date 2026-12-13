"""Relay native chat events without a reflection timer or automatic replay."""

import json


def tool_status(event, data):
    """Keep long media work visible instead of cycling generic thinking phrases."""
    name = data.get('tool_name') or data.get('tool') or data.get('name')
    if event == 'tool.started':
        stages = {
            'web_search': 'Recherche sur le Web…',
            'web_extract': 'Lecture des sources Web…',
            'kchat_browser': 'Consultation de la page Web…',
            'kchat_library': 'Lecture des documents…',
            'kchat_execute': 'Calcul et vérification du résultat…',
            'kchat_create_document': 'Création du document…',
            'kchat_document': 'Création du document…',
            'kchat_native_project': 'Préparation et vérification de l’application…',
        }
        if name in stages:
            return {'type': 'status', 'persistent': True, 'text': stages[name]}
        if name in ('kchat_generate_video', 'khassoum_generate_video', 'video_generate'):
            return {
                'type': 'status',
                'persistent': True,
                'text': 'Animation vidéo en cours : calcul des images et du son…',
            }
        if name in ('kchat_generate_image', 'khassoum_generate_image', 'image_generate'):
            return {'type': 'status', 'persistent': True, 'text': 'Génération de l’image en cours…'}
    if event == 'tool.failed':
        return {'type': 'status', 'persistent': False, 'text': 'Vérification du résultat de l’outil…'}
    return {'type': 'status', 'persistent': False, 'text': 'Khassoum consulte ses outils…'}


async def stream(client, upstream, native, headers, body):
    async with client.stream(
        'POST', upstream + '/api/sessions/' + native + '/chat/stream', headers=headers, json=body
    ) as response:
        if response.status_code != 200:
            raise RuntimeError('Upstream status ' + str(response.status_code))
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
