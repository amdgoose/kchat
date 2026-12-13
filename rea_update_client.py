"""Human slash command; no LLM or plugin text can trigger a global update."""

import asyncio
import re
import httpx
import account_tools as account


def parse(text):
    match = re.fullmatch(r'\s*/reaupdate(?:\s+(check|status))?\s*', text, re.I)
    return (match.group(1) or 'start').lower() if match else None


def render(job):
    if job.get('state') == 'failed':
        return 'La mise à jour REA n’a pas été appliquée. ' + job.get(
            'message', 'La validation a échoué ; l’ancienne image est conservée.'
        )
    installed = job.get('installed', 'inconnue')
    published = job.get('published')
    announced = job.get('announced')
    outcome = job.get('outcome')
    if outcome == 'updated':
        return (
            'REA a été mis à jour de **'
            + job['previous_version']
            + '** vers **'
            + installed
            + '**. Les tests MCP, Ghidra, JavaScript et Rust ont réussi. Les espaces privés inactifs passeront à la nouvelle image à leur prochaine utilisation ; les travaux en cours sont conservés.'
        )
    if outcome == 'available':
        return (
            'REA installé : **'
            + installed
            + '**. Version officielle installable : **'
            + published
            + '**. Tape `/reaupdate` pour l’appliquer.'
        )
    if outcome == 'awaiting_package':
        return (
            'REA installé : **'
            + installed
            + '** ; paquet npm stable : **'
            + published
            + '**. GitHub annonce **'
            + announced
            + '**, mais cette version n’est pas encore disponible comme paquet installable. Aucune modification appliquée ; réessaie `/reaupdate` après sa publication.'
        )
    if outcome == 'up_to_date':
        return 'REA **' + installed + '** est à jour pour les versions officielles installables.'
    if job.get('state') in ('queued', 'running'):
        return (
            'Mise à jour REA en cours : '
            + job.get('phase', 'vérification')
            + '. `/reaupdate status` permet de suivre ce travail.'
        )
    return job.get('message', 'Aucune mise à jour REA en cours.')


async def execute(native, action, progress):
    key = (account.DATA / 'tools-bridge.key').read_text().strip()
    async with httpx.AsyncClient(timeout=45, trust_env=False) as client:
        response = await client.post(
            'http://127.0.0.1:9121/rea/update',
            headers={'X-KChat-Tools': key},
            json={'native': native, 'action': action},
        )
        if response.status_code == 403:
            return 'La commande `/reaupdate` est réservée au compte administrateur autorisé ; elle modifie l’installation REA partagée.'
        response.raise_for_status()
        job = response.json()
        if action == 'status':
            return render(job)
        last = None
        for _ in range(450):
            if job.get('state') not in ('queued', 'running'):
                return render(job)
            if job.get('phase') != last:
                last = job.get('phase')
                await progress(last)
            await asyncio.sleep(3)
            response = await client.post(
                'http://127.0.0.1:9121/rea/update',
                headers={'X-KChat-Tools': key},
                json={'native': native, 'action': 'status', 'job': job['id']},
            )
            response.raise_for_status()
            job = response.json()
        return render(job)
