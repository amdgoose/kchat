"""Authenticated browser APIs and outbound-only Windows worker protocol."""

import asyncio
import json
from pathlib import Path
import secrets

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from native_windows import MAX_ARTIFACT, Store
import native_delivery


def register(host):
    """host is the KChat app module; no dependency on Hermes at worker endpoints."""
    app = host.app

    def store():
        return Store(host.DATA)

    def worker(request):
        authorization = request.headers.get('authorization', '')
        if not authorization.startswith('Bearer '):
            raise HTTPException(401, 'Authentification worker requise.')
        try:
            return store().authenticate(authorization[7:])
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None

    async def body(request, limit=320000):
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > limit:
                raise HTTPException(413, 'Demande trop volumineuse.')
        try:
            value = json.loads(chunks)
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeError):
            raise HTTPException(422, 'Objet JSON requis.') from None

    def translate(call):
        try:
            return call()
        except PermissionError as error:
            raise HTTPException(409, str(error)) from None
        except LookupError as error:
            raise HTTPException(404, str(error)) from None
        except (ValueError, TypeError, KeyError) as error:
            raise HTTPException(422, str(error)) from None

    @app.get('/api/native-projects')
    def projects(request: Request, include_archived: bool = False):
        return {'projects': store().list(host.user(request)['id'], include_archived=include_archived)}

    @app.post('/api/sessions/{sid}/native-projects')
    async def create(sid: str, request: Request):
        u = host.user(request)
        host.owned_session(sid, u['id'])
        value = await body(request, 8 * 1024 * 1024)
        if set(value) - {'request', 'request_id', 'title', 'profile', 'files'}:
            raise HTTPException(422, 'Paramètres de projet inconnus.')
        return translate(
            lambda: store().create(
                u['id'],
                sid,
                value.get('request', ''),
                value.get('request_id', ''),
                value.get('title', 'Application Windows'),
                profile=value.get('profile', 'wezterm-ssh'),
                files=value.get('files'),
            )
        )

    @app.get('/api/native-projects/{project}')
    def status(project: str, request: Request):
        return translate(lambda: store().status(host.user(request)['id'], project))

    @app.post('/api/native-projects/{project}/{action}')
    async def action(project: str, action: str, request: Request):
        owner = host.user(request)['id']
        value = await body(request, 8 * 1024 * 1024)
        if action == 'files' and not value:
            return translate(lambda: {'files': store().files(owner, project)})
        if action == 'update' and set(value) == {'expected_revision', 'files'}:
            return translate(lambda: store().update(owner, project, value['expected_revision'], value['files']))
        if action == 'archive' and set(value) == {'archived'}:
            return translate(lambda: store().archive(owner, project, value['archived']))
        if action in ('build', 'resume', 'cancel') and not value:
            method = store().cancel if action == 'cancel' else store().build
            return translate(lambda: method(owner, project))
        raise HTTPException(422, 'Action ou paramètres de projet invalides.')

    @app.get('/api/native-projects/{project}/builds/{build}/download')
    def download(project: str, build: str, request: Request):
        path = translate(lambda: store().download(host.user(request)['id'], project, build))
        return FileResponse(path, media_type='application/zip', filename='KChat-Windows-x64.zip')

    @app.post('/api/native-projects/{project}/builds/{build}/validation-failure')
    async def validation_failure(project: str, build: str, request: Request):
        owner = host.user(request)['id']
        value = await body(request, 36000)
        if set(value) != {'artifact_sha256', 'report'}:
            raise HTTPException(422, 'Empreinte et rapport d’échec requis.')
        result = translate(
            lambda: store().validation_failure(owner, project, build, value['artifact_sha256'], value['report'])
        )
        translate(lambda: native_delivery.retract_failed(host.DATA, owner, project, build))
        return result

    @app.post('/api/native-worker/claim')
    async def claim(request: Request):
        identity = worker(request)
        value = await body(request, 16000)
        return translate(lambda: {'job': store().claim(identity, value)})

    @app.post('/api/native-worker/heartbeat')
    async def heartbeat(request: Request):
        identity = worker(request)
        value = await body(request, 100000)
        translate(
            lambda: store().heartbeat(
                identity, value['build'], value['lease'], value.get('phase', ''), value.get('diagnostic', '')
            )
        )
        return {'ok': True}

    @app.post('/api/native-worker/finish')
    async def finish(request: Request):
        identity = worker(request)
        value = await body(request, 120000)
        if type(value.get('success')) is not bool or not isinstance(value.get('report'), dict):
            raise HTTPException(422, 'Résultat worker invalide.')
        translate(
            lambda: store().finish(
                identity, value['build'], value['lease'], value['success'], value['report'], value.get('diagnostic', '')
            )
        )
        if value['success']:
            await asyncio.to_thread(native_delivery.finished, host.DATA, value['build'])
        return {'ok': True}

    @app.put('/api/native-worker/artifacts/{build}')
    async def upload(build: str, request: Request):
        identity = worker(request)
        storage = store()
        lease = request.headers.get('x-kchat-lease', '')
        # Check the lease before accepting a potentially large HTTP request.
        translate(lambda: storage.heartbeat(identity, build, lease, 'Réception du ZIP Windows'))
        temporary = storage.root / ('upload-' + secrets.token_hex(16) + '.part')
        size = 0
        try:
            with temporary.open('xb') as output:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_ARTIFACT:
                        raise HTTPException(413, 'Archive limitée à 250 Mio.')
                    output.write(chunk)
            with temporary.open('rb') as source:
                translate(
                    lambda: storage.upload(
                        identity,
                        build,
                        lease,
                        iter(lambda: source.read(1024 * 1024), b''),
                        request.headers.get('x-content-sha256', ''),
                    )
                )
        finally:
            temporary.unlink(missing_ok=True)
        return {'ok': True, 'size': size}
