"""Finish a document turn from its verified result, without another model loop."""

import hashlib, json
import account_tools as account

MIMES = {
    'application/pdf': 'pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'docx',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'xlsx',
}


def ready(owner, session, turn_id, formats, channels, event, language):
    if channels or not formats:
        return None
    name = event.get('tool_name') or event.get('tool') or event.get('name')
    if name != 'kchat_document' or event.get('error') or event.get('is_error'):
        return None
    certified = None
    try:
        preview = event.get('result') or event.get('preview')
        result = preview if isinstance(preview, dict) else json.loads(preview or '')
        if result.get('success') is True:
            certified = result.get('attachment_id')
    except (TypeError, ValueError, AttributeError):
        pass
    with account.db() as db:
        rows = db.execute(
            '''SELECT j.file_id,j.report,f.name,f.mime,f.size FROM document_jobs j
          JOIN files f ON f.id=j.file_id AND f.owner=j.owner
          JOIN sessions s ON s.id=j.session AND s.owner=j.owner
          WHERE j.owner=? AND j.session=? AND j.state='completed' AND (j.turn_id=? OR j.file_id=?)
          ORDER BY j.updated DESC''',
            (owner, session, turn_id, certified),
        ).fetchall()
    found = {}
    pages = 0
    for row in rows:
        kind = MIMES.get(row['mime'])
        if kind not in formats or kind in found:
            continue
        try:
            report = json.loads(row['report'])
            path = account.DATA / 'files' / row['file_id']
            if (
                report.get('ok') is not True
                or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != report.get('sha256')
            ):
                continue
        except (ValueError, OSError):
            continue
        found[kind] = {'id': row['file_id'], 'name': row['name'], 'mime': row['mime'], 'size': row['size']}
        pages += int(report.get('pages') or 0)
    if not set(formats).issubset(found):
        return None
    labels = ', '.join(kind.upper() for kind in formats)
    if language == 'français':
        text = (
            f'Le document {labels} est prêt et joint à cette conversation.'
            if len(formats) == 1
            else f'Les documents {labels} sont prêts et joints à cette conversation.'
        )
    else:
        text = (
            f'The {labels} document is ready and attached to this conversation.'
            if len(formats) == 1
            else f'The {labels} documents are ready and attached to this conversation.'
        )
    return {'text': text, 'files': list(found.values()), 'pages': pages}
