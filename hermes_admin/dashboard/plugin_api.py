"""Hermes-only administration: interactive basic/arnaud identity is mandatory."""

from pathlib import Path
import time
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

KEY = Path('/home/arnaud/HERMES/kchat-data/admin-bridge.key')
ORIGIN = 'https://hermes.toure.pro'
UPSTREAM = 'http://127.0.0.1:9120/internal/kchat-admin'


def require_admin(request: Request):
    session = getattr(request.state, 'session', None)
    if not session or session.provider != 'basic' or session.user_id != 'arnaud' or session.expires_at <= time.time():
        raise HTTPException(403, 'Cette section est réservée au compte Hermes arnaud.')
    if request.method != 'GET' and (
        request.headers.get('origin') != ORIGIN or request.headers.get('x-kchat-admin-request') != '1'
    ):
        raise HTTPException(403, 'Requête non autorisée.')


router = APIRouter(dependencies=[Depends(require_admin)])


class Confirm(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(max_length=254)


async def forward(method, path, payload=None):
    if not KEY.exists():
        raise HTTPException(503, 'Administration KChat non configurée.')
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            r = await client.request(
                method,
                UPSTREAM + path,
                json=payload,
                headers={
                    'X-KChat-Admin-Key': KEY.read_text().strip(),
                    'Origin': 'https://kchat.toure.pro',
                    'X-KChat-Request': '1',
                },
            )
    except httpx.HTTPError:
        raise HTTPException(503, 'KChat est temporairement indisponible. Actualise avant de réessayer.')
    try:
        data = r.json()
    except ValueError:
        raise HTTPException(503, 'Réponse KChat indisponible.')
    if r.status_code >= 400:
        raise HTTPException(r.status_code, data.get('detail', 'Opération impossible.'))
    return data


@router.get('/accounts')
async def accounts():
    return await forward('GET', '/accounts')


@router.post('/accounts/{owner}/reset')
async def reset(owner: str, payload: Confirm):
    from urllib.parse import quote

    return await forward('POST', '/accounts/' + quote(owner, safe='') + '/reset', payload.model_dump())


@router.post('/accounts/{owner}/delete')
async def delete(owner: str, payload: Confirm):
    from urllib.parse import quote

    return await forward('POST', '/accounts/' + quote(owner, safe='') + '/delete', payload.model_dump())
