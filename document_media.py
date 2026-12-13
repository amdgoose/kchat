"""Resolve document pictures from owned files, never unauthenticated web URLs."""

import hashlib, io, json, re
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image, ImageOps
import pymupdf as fitz
import account_tools as account
import turn_policy

IMAGE = re.compile(r'!\[([^\]\n]*)\]\(([^\s)]+)\)')


def asset(u, reference, max_edge=700):
    # Models sometimes append an image extension to the real attachment ID.
    # Resolve only that exact owned ID; never guess a different image or a path.
    alias = re.fullmatch(r'([a-f0-9]{48})\.((?i:png|jpg|jpeg|webp|gif))', reference)
    file = account.file_for(u, alias[1] if alias else reference)
    if alias and alias[2].lower() not in {
        'image/png': ('png',),
        'image/jpeg': ('jpg', 'jpeg'),
        'image/webp': ('webp',),
        'image/gif': ('gif',),
    }.get(file['mime'], ()):
        raise ValueError('L’extension de la référence ne correspond pas à cette image du compte.')
    if not file['mime'].startswith('image/'):
        raise ValueError('La photo doit être une image du compte.')
    data = file['path'].read_bytes()
    if len(data) > 20_000_000:
        raise ValueError('Image du document limitée à 20 Mo.')
    with Image.open(io.BytesIO(data)) as source:
        if source.width * source.height > 25_000_000:
            raise ValueError('Image du document trop grande.')
        image = ImageOps.exif_transpose(source).convert('RGBA')
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        opaque = Image.new('RGBA', image.size, 'white')
        opaque.alpha_composite(image)
        image = opaque.convert('RGB')
        output = io.BytesIO()
        image.save(output, format='PNG', optimize=True)
        return {
            'file': file['id'],
            'data': output.getvalue(),
            'source_sha256': hashlib.sha256(data).hexdigest(),
            'pixel_digest': hashlib.md5(image.tobytes()).hexdigest(),
            'width': image.width,
            'height': image.height,
        }


def prepare(u, content):
    with account.db() as db:
        rows = db.execute(
            'SELECT role,content,files FROM messages m JOIN sessions s ON s.id=m.session WHERE m.session=? AND s.owner=? ORDER BY m.id',
            (u['session'], u['id']),
        ).fetchall()
    task = []
    for row in rows:
        if row['role'] != 'user':
            continue
        if not turn_policy.continuation(row['content']):
            task = []
        task.append(row['content'])
    text = turn_policy.plain('\n'.join(task))
    state = turn_policy.current(u)
    style = 'resume' if state['artifact'] == 'resume' else 'report'
    references = []

    def picture(match):
        ref = match[2]
        if ref.startswith(('kchat-file:', 'attachment:')):
            ref = ref.split(':', 1)[1]
        elif ref.startswith('https://kchat.toure.pro/api/files/'):
            ref = urlparse(ref).path.rsplit('/', 1)[-1]
        elif not re.fullmatch('[a-f0-9]{48}|latest_image|first_image|latest_uploaded_image', ref):
            raise ValueError(
                'Une image du PDF doit être jointe au compte. Utilise ![Photo](kchat-file:IDENTIFIANT), sans téléchargement HTTP ni chemin serveur.'
            )
        references.append(ref)
        return ''

    # Literal code samples remain data, including Markdown image syntax in code.
    protected = re.compile(r'(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$|`[^`\n]*`')
    pieces = []
    cursor = 0
    for literal in protected.finditer(content):
        pieces.extend([IMAGE.sub(picture, content[cursor : literal.start()]), literal.group()])
        cursor = literal.end()
    pieces.append(IMAGE.sub(picture, content[cursor:]))
    prepared = ''.join(pieces)
    wants_picture = False
    for request in task:
        value = turn_policy.plain(request)
        if re.search(
            r'\b(?:photo|image|portrait|casquette)\b|\b(?:mets?|mettre|integre)\b.{0,30}\b(?:ca|cela)\b', value
        ):
            wants_picture = not bool(re.search(r'\b(?:sans|pas de|aucune?)\s+(?:photo|image|portrait)\b', value))
    if state['artifact'] == 'code':
        wants_picture = False
    if not references and wants_picture:
        attached = []
        if rows and rows[-1]['role'] == 'user':
            attached = [
                f['id'] for f in json.loads(rows[-1]['files'] or '[]') if f.get('mime', '').startswith('image/')
            ]
        if len(attached) > 1:
            raise ValueError('Plusieurs images sont jointes : précise quelle photo intégrer au document.')
        if attached:
            references = attached
        else:
            for row in reversed(rows):
                pictures = [f['id'] for f in json.loads(row['files'] or '[]') if f.get('mime', '').startswith('image/')]
                if pictures:
                    if len(pictures) > 1:
                        raise ValueError('Plusieurs images possibles : indique laquelle utiliser dans le document.')
                    references = pictures
                    break
        if not references:
            raise ValueError(
                'La photo demandée ne se trouve pas dans cette conversation. Joins-la avant de créer le PDF.'
            )
    references = list(dict.fromkeys(references))
    if len(references) > 4:
        raise ValueError('Quatre images maximum par PDF.')
    media = [asset(u, reference, max_edge=350 if style == 'resume' else 700) for reference in references]
    if style == 'resume' and len(media) > 1:
        raise ValueError('Un CV utilise une seule photo ; précise laquelle choisir.')
    return prepared, media, style


def validate(path, media):
    results = []
    with fitz.open(path) as pdf:
        for source in media:
            found = None
            for index, page in enumerate(pdf):
                for picture in page.get_image_info(hashes=True):
                    if picture.get('digest', b'').hex() != source['pixel_digest']:
                        continue
                    box = fitz.Rect(picture['bbox'])
                    if not page.rect.contains(box):
                        raise ValueError('Une photo dépasse la page du document.')
                    for block in page.get_text('dict')['blocks']:
                        for line in block.get('lines', []):
                            overlap = box & fitz.Rect(line['bbox'])
                            if overlap.width > 2 and overlap.height > 2:
                                raise ValueError('La photo chevauche du texte dans le document.')
                    found = {
                        'file': source['file'],
                        'source_sha256': source['source_sha256'],
                        'embedded': True,
                        'page': index + 1,
                        'bbox': list(box),
                        'pixels': [source['width'], source['height']],
                    }
                    break
                if found:
                    break
            if not found:
                raise ValueError('La photo demandée n’a pas été retrouvée dans le PDF final.')
            results.append(found)
    return results
