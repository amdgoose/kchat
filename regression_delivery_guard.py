"""A host-registered regression account may send only its armed PDF once.

Ordinary accounts have no row and retain their existing delivery policy. This
guard is checked inside the same transaction as the delivery idempotency ledger.
"""


def claim(connection, user, channel, target, file, args):
    if not connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='regression_delivery_guards'"
    ).fetchone():
        return
    row = connection.execute('SELECT * FROM regression_delivery_guards WHERE owner=?', (user['id'],)).fetchone()
    if not row:
        return
    if row['state'] != 'armed' or channel != 'whatsapp' or args.get('recipient') is not None:
        raise ValueError('Envoi bloqué par le périmètre du test de non-régression.')
    if (
        target['phone'] != row['phone']
        or not file
        or file['id'] != row['file']
        or str(args.get('text', '')).strip() != row['caption']
    ):
        raise ValueError('Le test autorise uniquement le PDF vérifié et le numéro du profil configuré.')
    connection.execute(
        "UPDATE regression_delivery_guards SET state='claimed' WHERE owner=? AND state='armed'", (user['id'],)
    )
