"""Deploy account tools without modifying the administrator profile or model."""
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import yaml

BASE=Path(__file__).resolve().parent
DATA=Path('/home/arnaud/HERMES/kchat-data')
ROOT=Path('/home/arnaud/HERMES/.hermes-web');HOME=ROOT/'profiles/kchat'
key=DATA/'tools-bridge.key'
if not key.exists():key.write_text(secrets.token_hex(32))
key.chmod(0o600)
sys.path.insert(0,str(BASE))
import account_tools,personal_tools
account_tools.init();personal_tools.init()
unit=Path('/home/arnaud/.config/systemd/user/kchat-tools.service')
unit.write_text('''[Unit]
Description=KChat private account tools and reminders
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/home/arnaud/HERMES/tools/kchat
Environment=PYTHONPATH=/home/arnaud/.hermes/hermes-agent
Environment=HERMES_HOME=/home/arnaud/HERMES/.hermes-web/profiles/kchat
ExecStart=/home/arnaud/HERMES/.venv/bin/python -m uvicorn sandbox_service:app --host 127.0.0.1 --port 9121 --no-access-log
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
ProtectSystem=full
TimeoutStopSec=150

[Install]
WantedBy=default.target
''')
subprocess.run(['systemctl','--user','daemon-reload'],check=True)
subprocess.run(['systemctl','--user','enable','--now','kchat-tools'],check=True)
subprocess.run(['systemctl','--user','restart','kchat-tools'],check=True)
config=yaml.safe_load((HOME/'config.yaml').read_text())
config['platform_toolsets']['api_server']=['web','kchat_account','no_mcp']
config['memory']={'memory_enabled':False}  # Account memory is injected by authenticated KChat, never global.
config.setdefault('api_server',{})['max_concurrent_runs']=6
(HOME/'config.yaml').write_text(yaml.safe_dump(config,allow_unicode=True,sort_keys=False))
shutil.copytree(BASE/'plugins/kchat_account',HOME/'plugins/kchat_account',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__'))
shutil.copy2(BASE/'SOUL.md',HOME/'SOUL.md')
sys.path.insert(0,'/home/arnaud/.hermes/hermes-agent')
from gateway.control_socket import rescan_gateway_profiles,reload_gateway_plugins
rescan_gateway_profiles(ROOT)
reload_gateway_plugins(ROOT,profile_home=HOME)
subprocess.run(['systemctl','--user','restart','kchat-web'],check=True)
print('Private account capabilities installed.')
