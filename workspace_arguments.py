"""Validate workspace arguments before the private worker receives them."""

from pathlib import PurePosixPath

BINARY_EXTENSIONS = {
    '.png',
    '.jpg',
    '.jpeg',
    '.webp',
    '.gif',
    '.bmp',
    '.tiff',
    '.tif',
    '.ico',
    '.pdf',
    '.pptx',
    '.potx',
    '.docx',
    '.xlsx',
    '.zip',
    '.gz',
    '.7z',
    '.mp3',
    '.mp4',
    '.wav',
    '.woff',
    '.ttf',
    '.exe',
}


def normalize(args):
    result = dict(args)
    if (
        result.get('action') == 'read'
        and PurePosixPath(str(result.get('path', ''))).suffix.lower() in BINARY_EXTENSIONS
    ):
        raise ValueError(
            'La lecture texte ne prend pas en charge les fichiers binaires. Pour une image, utilise action=export puis kchat_vision avec le véritable identifiant file renvoyé et une question ; un chemin local n’est pas un identifiant de fichier.'
        )
    if result.get('action') != 'export':
        return result
    path = result.get('path')
    alias = result.get('file')
    if path and alias and path != alias:
        raise ValueError('Export ambigu : utilise uniquement path pour le fichier à joindre.')
    path = path or alias
    if not isinstance(path, str) or not path.strip():
        raise ValueError('Export : path est obligatoire, par exemple /workspace/application-windows-x86_64.zip.')
    result['path'] = path
    result.pop('file', None)
    return result
