"""Idempotent server setup; never modifies the existing Hermes homes or services."""
from pathlib import Path
import json
import os
import secrets
import shutil
import subprocess
import yaml
from dotenv import dotenv_values

ROOT = Path('/home/arnaud/HERMES')
SOURCE = ROOT / 'tools/kchat'
HOME = ROOT / '.hermes-web/profiles/kchat'
PUBLIC = ROOT / '.hermes-web/profiles/public'
HOME.mkdir(mode=0o700, exist_ok=True)
(HOME / 'workspace').mkdir(exist_ok=True)
(HOME / 'profile.yaml').write_text('description: Khassoum Corporation KChat\ndescription_auto: false\n')
config = yaml.safe_load((PUBLIC / 'config.yaml').read_text())
config['platforms'] = {}
config['platform_toolsets'] = {'api_server': ['web', 'kchat_account', 'no_mcp']}
config['plugins'] = {'enabled': ['kchat-account'], 'disabled': ['khassoum-images']}
config.pop('tool_search', None)  # The root-level key is ignored by Hermes.
config.setdefault('tools', {}).setdefault('tool_search', {})['enabled'] = 'off'
config['memory'] = {'memory_enabled': False}
config['agent'] = {**config.get('agent', {}), 'gateway_timeout': 600, 'session_stall_timeout': 300}
config['api_server'] = {'max_concurrent_runs': 6}
config['model'] = yaml.safe_load((ROOT / '.hermes-web/config.yaml').read_text())['model']
if 'khassoum-local' in config.get('providers', {}):
    config['providers']['khassoum-local'].setdefault('extra_body', {}).setdefault('chat_template_kwargs', {})['enable_thinking'] = True
config['auxiliary'] = yaml.safe_load((ROOT / '.hermes-web/config.yaml').read_text()).get('auxiliary', config.get('auxiliary'))
(HOME / 'config.yaml').write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
(HOME / 'config.yaml').chmod(0o600)
# Only API credentials activate a channel. Do not copy WhatsApp, mail, cron or personal state.
if not (HOME / '.env').exists():
    values = dotenv_values(PUBLIC / '.env')
    env = {'API_SERVER_KEY': secrets.token_hex(32), 'API_SERVER_HOST':'127.0.0.1',
           'API_SERVER_PORT':'8643', 'API_SERVER_MODEL_NAME':'kchat'}
    for name, value in values.items():
        if name in ('EXA_API_KEY', 'FIRECRAWL_API_KEY', 'TAVILY_API_KEY', 'SERPER_API_KEY') and value:
            env[name] = value
    (HOME / '.env').write_text('\n'.join(f'{k}={v}' for k,v in env.items())+'\n')
    (HOME / '.env').chmod(0o600)
shutil.copy2(SOURCE / 'SOUL.md', HOME / 'SOUL.md')
(HOME / 'plugins').mkdir(exist_ok=True)
shutil.copytree(SOURCE / 'plugins/kchat_account', HOME / 'plugins/kchat_account', dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
# Provider presets are configuration, not sessions or memories. Required for the existing local model provider.
for filename in ('providers.yaml', 'custom_providers.yaml'):
    source = ROOT / '.hermes-web' / filename
    if source.exists():
        shutil.copy2(source, HOME / filename)
units = Path('/home/arnaud/.config/systemd/user')
common = '''[Service]
Type=simple
Environment=HERMES_HOME=/home/arnaud/HERMES/.hermes-web/profiles/kchat
Environment=PYTHONPATH=/home/arnaud/.hermes/hermes-agent
Environment=PATH=/home/arnaud/HERMES/.venv/bin:/home/arnaud/.local/bin:/usr/local/bin:/usr/bin:/bin
WorkingDirectory=/home/arnaud/HERMES/tools/kchat
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
ProtectSystem=full
InaccessiblePaths=/run/docker.sock
'''
(units / 'kchat-web.service').write_text('[Unit]\nDescription=Khassoum Corporation KChat\nAfter=network-online.target\n\n'+common+'ExecStart=/home/arnaud/HERMES/.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 9120 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log\n\n[Install]\nWantedBy=default.target\n')
subprocess.run(['systemctl','--user','daemon-reload'],check=True)
subprocess.run(['systemctl','--user','enable','--now','kchat-web.service'],check=True)
subprocess.run(['systemctl','--user','restart','kchat-web.service'],check=True)
import sys
sys.path.insert(0, '/home/arnaud/.hermes/hermes-agent')
from gateway.control_socket import rescan_gateway_profiles
result = rescan_gateway_profiles(ROOT / '.hermes-web')
print('KChat profile installed; existing Hermes services were not restarted.')
print({k:v for k,v in (result or {}).items() if k in ('ok','added','served_profiles')})
