"""Host diagnostics are opt-in for immutable account IDs, never display names."""

import json
import account_tools as account


def allowed(u):
    if u.get('_agent_run'):
        return False
    try:
        policy = json.loads((account.DATA / 'server-access.json').read_text())
        owners = policy.get('diagnostic_owners', [])
        return isinstance(owners, list) and u['id'] in owners
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def authorize(native):
    u = account.identity(native)
    if not allowed(u):
        raise ValueError(
            'Diagnostics du serveur réservés au compte administrateur autorisé. Les commandes de ce compte restent dans son espace isolé.'
        )
    return u


def context(native):
    u = account.identity(native)
    if not allowed(u):
        return '\nAccès serveur hôte : non autorisé pour ce compte. kchat_execute reste isolé.\n'
    return (
        '\nACCÈS SERVEUR DU COMPTE AUTHENTIFIÉ : diagnostics autorisés. '
        'Pour rocm-smi, GPU AMD, utilisation/VRAM/températures, utilise kchat_host '
        'avec command=rocm-smi ou rocm-smi-detail, pas kchat_execute. '
        'Le même outil expose system-info, processes, disk-info, pip-list, pip-show. '
        'Il lit le vrai serveur, hors du conteneur privé. Ne prétends pas que le GPU '
        'est inaccessible avant cet appel. Aucun shell arbitraire ni modification du serveur '
        'dans ce mode. Les autres comptes restent isolés.\n'
    )
