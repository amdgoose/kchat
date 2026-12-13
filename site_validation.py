"""Validate executable site source before any of a publication is written."""

import json
import subprocess
from html.parser import HTMLParser
from pathlib import Path


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag != 'script':
            return
        attrs = dict(attrs)
        kind = attrs.get('type', '').lower()
        if 'src' not in attrs and kind in ('', 'module', 'text/javascript', 'application/javascript'):
            self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.current is not None:
            self.parts.append(''.join(self.current))
            self.current = None


def validate(path, raw):
    suffix = Path(path).suffix.lower()
    if suffix not in ('.js', '.json', '.html', '.css', '.svg'):
        return
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError(f'{path} doit être un fichier texte UTF-8.')
    if suffix == '.json':
        try:
            json.loads(text)
        except ValueError:
            raise ValueError(f'{path} contient du JSON invalide. Aucun fichier publié.')
    parts = []
    if suffix == '.js':
        parts = [text]
    if suffix == '.html':
        parser = Scripts()
        parser.feed(text)
        parts = parser.parts
    for source in parts:
        try:
            result = subprocess.run(
                ['node', '--check', '--input-type=module'],
                input=source,
                text=True,
                capture_output=True,
                timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError(f'Validation JavaScript indisponible pour {path}. Aucun fichier publié.')
        if result.returncode:
            diagnostic = result.stderr[:1200]
            raise ValueError(
                f'JavaScript invalide dans {path}. Aucun fichier publié. Corrige puis réexporte le fichier.\n{diagnostic}'
            )
