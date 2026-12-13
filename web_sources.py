"""Show pages actually extracted during this turn, even if the model omits links."""

import json
import sqlite3
from urllib.parse import urlsplit


def append_sources(text, home, natives, since):
    path = home / 'state.db'
    if not path.exists():
        return text
    links = {}
    try:
        with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as c:
            for native in dict.fromkeys(natives):
                for tool, content in c.execute(
                    "SELECT tool_name,content FROM messages WHERE session_id=? AND role='tool' AND tool_name IN ('web_extract','kchat_browser') AND timestamp>=? ORDER BY timestamp LIMIT 100",
                    (native, since),
                ):
                    try:
                        payload = json.JSONDecoder().raw_decode(content[content.index('{') :])[0]
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(payload, dict):
                        continue
                    rows = (
                        payload.get('results', [])
                        if tool == 'web_extract'
                        else [
                            {'url': payload.get('url'), 'content': payload.get('text'), 'error': payload.get('error')}
                        ]
                    )
                    for row in rows:
                        if not isinstance(row, dict) or row.get('error') or not row.get('content'):
                            continue
                        url = row.get('url', '')
                        if not isinstance(url, str) or any(ord(ch) < 32 for ch in url):
                            continue
                        try:
                            parts = urlsplit(url)
                        except ValueError:
                            continue
                        if (
                            parts.scheme not in ('http', 'https')
                            or not parts.hostname
                            or parts.username
                            or parts.password
                        ):
                            continue
                        label = parts.hostname.replace('[', '').replace(']', '')
                        safe = (
                            url.replace(' ', '%20')
                            .replace('(', '%28')
                            .replace(')', '%29')
                            .replace('<', '%3C')
                            .replace('>', '%3E')
                        )
                        if url not in text and len(links) < 6:
                            links[safe] = label
    except sqlite3.Error:
        return text
    if not links:
        return text
    return (
        text
        + '\n\n**Pages consultées :** '
        + ' · '.join('[' + label + '](' + url + ')' for url, label in links.items())
    )
