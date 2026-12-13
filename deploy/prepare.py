"""Render a relocatable deployment without changing any running service.

The application snapshot remains reviewable; host paths and public URLs are
rewritten into a separate, previously empty bundle. Never run legacy installers.
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import tomllib
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parents[1]
REQUIRED = {
    'root',
    'hermes_home',
    'hermes_repo',
    'python',
    'admin_user',
    'chat_origin',
    'admin_origin',
    'sites_origin',
    'web_port',
    'tools_port',
    'upstream',
    'whatsapp_url',
    'image_url',
    'video_url',
}


def validate(c):
    missing = REQUIRED - set(c)
    unknown = set(c) - REQUIRED - {'profiler_emails'}
    if missing or unknown:
        raise ValueError('Configuration keys missing or unknown: ' + str(missing | unknown))
    emails = c.setdefault('profiler_emails', [])
    if (
        not isinstance(emails, list)
        or len(emails) > 20
        or any(
            not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', value)
            for value in emails
        )
    ):
        raise ValueError('Invalid profiler email allowlist')
    for key in ('root', 'hermes_home', 'hermes_repo', 'python'):
        value = c[key]
        if (
            not isinstance(value, str)
            or not re.fullmatch(r'/[A-Za-z0-9_./-]+', value)
            or '..' in Path(value).parts
            or value == '/'
        ):
            raise ValueError('Invalid absolute path: ' + key)
        c[key] = value.rstrip('/')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,80}', c['admin_user']):
        raise ValueError('Invalid admin identity')
    for key in ('chat_origin', 'admin_origin', 'sites_origin'):
        p = urlsplit(c[key])
        if p.scheme != 'https' or not re.fullmatch(r'[a-zA-Z0-9.-]+', p.netloc) or p.path or p.query or p.fragment:
            raise ValueError('Expected HTTPS origin without path: ' + key)
    if len({c[k] for k in ('chat_origin', 'admin_origin', 'sites_origin')}) != 3:
        raise ValueError('Use three separate public origins')
    for key in ('upstream', 'whatsapp_url', 'image_url', 'video_url'):
        p = urlsplit(c[key])
        if (
            p.scheme != 'http'
            or p.hostname != '127.0.0.1'
            or not p.port
            or p.username
            or p.password
            or p.query
            or p.fragment
            or not re.fullmatch(r'[A-Za-z0-9_:/.-]+', c[key])
        ):
            raise ValueError('Local HTTP endpoint required: ' + key)
    for key in ('web_port', 'tools_port'):
        if type(c[key]) is not int or not 1024 <= c[key] <= 65535:
            raise ValueError('Invalid port')
    if c['web_port'] == c['tools_port']:
        raise ValueError('Web and tools ports must differ')
    if c['upstream'].rstrip('/').split('/')[-1] != 'kchat':
        raise ValueError('Configure a multiplexed Hermes profile endpoint ending in /kchat')
    return c


def render(text, c):
    root = c['root']
    home = c['hermes_home']
    app = root + '/tools/kchat'
    replacements = {
        '/home/arnaud/HERMES/.hermes-web/profiles/public/.env': root + '/mail.env',
        '/home/arnaud/HERMES/.hermes-web': home,
        '/home/arnaud/HERMES': root,
        '/home/arnaud/HERMES/tools/site-chat': app + '/integrations',
        '/home/arnaud/HERMES/tools/craft-pilot': app + '/integrations/craft',
        '/home/arnaud/HERMES/tools/kchat': app,
        '/home/arnaud/HERMES/.venv/bin/python': c['python'],
        '/home/arnaud/HERMES/kchat-data': root + '/data',
        '/home/arnaud/HERMES/site-chat': root + '/media',
        '/home/arnaud/Arnaud/AI/ltx25-studio/.venv/bin/python': app + '/integrations/ltx25-studio/.venv/bin/python',
        '/home/arnaud/Arnaud/AI/ltx25-studio': app + '/integrations/ltx25-studio',
        '/home/arnaud/Arnaud/AI/whisper': root + '/external/whisper',
        '/home/arnaud/miniconda3/envs/coqui': root + '/external/coqui',
        '/home/arnaud/.hermes/hermes-agent': c['hermes_repo'],
        '/srv/kchat-sites': root + '/sites',
        'kchat.toure.pro': urlsplit(c['chat_origin']).hostname,
        'hermes.toure.pro': urlsplit(c['admin_origin']).hostname,
        'khassoum.toure.pro': urlsplit(c['sites_origin']).hostname,
        'https://kchat.toure.pro': c['chat_origin'],
        'https://hermes.toure.pro': c['admin_origin'],
        'https://khassoum.toure.pro': c['sites_origin'],
        'http://127.0.0.1:8642/p/kchat': c['upstream'],
        'http://127.0.0.1:9120': 'http://127.0.0.1:' + str(c['web_port']),
        'http://127.0.0.1:9121': 'http://127.0.0.1:' + str(c['tools_port']),
        'http://127.0.0.1:3000': c['whatsapp_url'],
        'http://127.0.0.1:8011/generate': c['image_url'],
        'http://127.0.0.1:7862': c['video_url'],
    }
    # One pass: a replacement must never be matched again by another source key.
    pattern = re.compile('|'.join(re.escape(x) for x in sorted(replacements, key=len, reverse=True)))
    text = pattern.sub(lambda m: replacements[m.group()], text)
    text = text.replace("str(ADMIN / 'profiles/public/.env')", repr(root + '/mail.env'))
    # Tolerate any spacing around '!=' and '=' so that code formatting never
    # silently disables these rewrites (deploy/test_prepare.py checks both).
    text = re.sub(
        r"session\.user_id(\s*)!=(\s*)'arnaud'",
        lambda m: 'session.user_id' + m[1] + '!=' + m[2] + repr(c['admin_user']),
        text,
    )
    text = text.replace('réservée au compte Hermes arnaud.', 'réservée au compte administrateur Hermes.')
    # A fresh installation must not retain the reference server's account
    # allowlist. Profiling stays unavailable until target accounts are chosen.
    emails = repr(tuple(c.get('profiler_emails', [])))
    text = re.sub(r'(?m)^(EMAILS\s*=\s*)frozenset\([^\n]*\)\r?$', lambda m: m[1] + 'frozenset(' + emails + ')', text)
    return text


def prepare(c, dest):
    c = validate(dict(c))
    dest = Path(dest).resolve()
    if dest == SOURCE or SOURCE.is_relative_to(dest):
        raise ValueError('Output cannot contain the repository')
    if dest.exists() and any(dest.iterdir()):
        raise ValueError('Output must be empty; existing deployments are never overwritten')
    dest.mkdir(parents=True, exist_ok=True)
    app = dest / 'app'
    app.mkdir()
    for p in sorted(SOURCE.rglob('*')):
        rel = p.relative_to(SOURCE)
        if (
            not p.is_file()
            or p.is_symlink()
            or any(
                x
                in {
                    '.git',
                    '__pycache__',
                    'deploy',
                    'docs',
                    'legacy',
                    'build',
                    'runtime',
                    '.venv',
                    'node_modules',
                    'qa',
                    'tests',
                    '.pytest_cache',
                }
                for x in rel.parts
            )
        ):
            continue
        if (
            p.suffix in ('.db', '.sqlite3', '.key', '.pem', '.pyc')
            or p.name.startswith('.env')
            or p.name == 'deployment.toml'
        ):
            continue
        if p.name.startswith('test_') or p.suffix == '.cjs':
            continue
        out = app / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        data = p.read_bytes()
        try:
            data = render(data.decode('utf-8'), c).encode('utf-8')
        except UnicodeDecodeError:
            pass
        out.write_bytes(data)
    (dest / 'deployment.json').write_text(json.dumps(c, indent=2) + '\n')
    shutil.copy2(SOURCE / 'deploy/activate.py', dest / 'activate.py')
    shutil.copy2(SOURCE / 'deploy/mail.env.example', dest / 'mail.env.example')
    root = c['root']
    home = c['hermes_home']
    python = c['python']
    work = root + '/tools/kchat'
    for name, port, module in [('web', c['web_port'], 'app'), ('tools', c['tools_port'], 'sandbox_service')]:
        extra = 'InaccessiblePaths=/run/docker.sock\n' if name == 'web' else ''
        unit = f'''[Unit]
Description=KChat {name}
After=network-online.target

[Service]
Type=simple
WorkingDirectory={work}
Environment=HERMES_HOME={home}/profiles/kchat
Environment=PYTHONPATH={c['hermes_repo']}
Environment=KCHAT_MAIL_ENV={root}/mail.env
Environment=PATH={Path(python).parent}:/usr/local/bin:/usr/bin:/bin
ExecStart={python} -m uvicorn {module}:app --host 127.0.0.1 --port {port} --no-access-log
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
ProtectSystem=full
TimeoutStopSec=150
{extra}
[Install]
WantedBy=default.target
'''
        (dest / f'kchat-{name}.service').write_text(unit)
    domain = urlsplit(c['chat_origin']).hostname
    sites = urlsplit(c['sites_origin']).hostname
    nginx = f'''# Install only after obtaining the corresponding TLS certificates.
server {{
    listen 80;
    server_name {domain} {sites};
    return 301 https://$host$request_uri;
}}
server {{
    listen 443 ssl;
    server_name {domain};
    ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;
    client_max_body_size 50m;
    add_header Strict-Transport-Security "max-age=31536000" always;
    location /s/ {{
        access_log off;
        proxy_pass http://127.0.0.1:{c['web_port']};
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
    location / {{
        proxy_pass http://127.0.0.1:{c['web_port']};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 1900s;
        proxy_send_timeout 1900s;
        proxy_buffering off;
    }}
}}
server {{
    listen 443 ssl;
    server_name {sites};
    ssl_certificate /etc/letsencrypt/live/{sites}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{sites}/privkey.pem;
    location /sites/ {{
        alias {root}/sites/;
        index index.html;
        autoindex off;
        add_header Content-Security-Policy "sandbox allow-scripts; default-src 'self' data: https:; style-src 'self' 'unsafe-inline' https:; script-src 'self' 'unsafe-inline' https:; object-src 'none'; base-uri 'none'" always;
        add_header X-Content-Type-Options nosniff always;
        location ~ /\\. {{ deny all; }}
    }}
    location / {{ return 404; }}
}}
'''
    (dest / 'nginx.conf').write_text(nginx)
    return dest


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--config', required=True)
    p.add_argument('--output', required=True)
    args = p.parse_args()
    with open(args.config, 'rb') as f:
        config = tomllib.load(f)
    print('Prepared:', prepare(config, args.output))
    print('No service or existing account has been changed. Read docs/INSTALLATION.md before activation.')
