"""Install recipe and nonblocking post-start hooks without restarting production."""

import hashlib, json, os, py_compile, shutil, subprocess, sys
from pathlib import Path
from common import atomic, config, DEFAULT_CONFIG
from runner import runtime, healthy_idle

ROOT = Path(__file__).resolve().parent
if not DEFAULT_CONFIG.exists():
    value = json.loads((ROOT / 'config.example.json').read_text())
    value['operator_owner'] = 'f4c55d103ba2ed9474396ea850b7c0f9'
    atomic(DEFAULT_CONFIG, value)
cfg = config()
app, _ = runtime(cfg)
healthy_idle(cfg, app)
target = cfg['app'] / 'account_tools.py'
guard = cfg['app'] / 'regression_delivery_guard.py'
old = target.read_bytes()
old_guard = guard.read_bytes() if guard.exists() else None
needle = "        c.execute('INSERT INTO account_deliveries VALUES (?,?,?,?,?,?)',(u['id'],u['session'],key,fingerprint,'pending',time.time()))"
text = old.decode()
require_hook = 'regression_delivery_guard.claim'
if require_hook not in text:
    if text.count(needle) != 1:
        raise RuntimeError('Account sender changed: review the narrow regression guard hook before installation')
    text = text.replace(
        needle,
        "        import regression_delivery_guard\n        regression_delivery_guard.claim(c,u,channel,target,f,args)\n"
        + needle,
    )
backup = cfg['state'] / 'installation-backup'
backup.mkdir(parents=True, exist_ok=True, mode=0o700)
if not (backup / 'account_tools.py').exists():
    (backup / 'account_tools.py').write_bytes(old)
from gateway.control_socket import reload_gateway_plugins


def reload():
    result = reload_gateway_plugins(cfg['profile'].parent.parent, profile_home=cfg['profile'], timeout=30)
    if not result or not result.get('reloaded'):
        raise RuntimeError('KChat plugin reload did not complete')


try:
    guard.write_bytes((ROOT / 'regression_delivery_guard.py').read_bytes())
    guard.chmod(0o644)
    target.write_text(text)
    py_compile.compile(str(target), doraise=True)
    py_compile.compile(str(guard), doraise=True)
    reload()
except BaseException:
    target.write_bytes(old)
    if old_guard is None:
        guard.unlink(missing_ok=True)
    else:
        guard.write_bytes(old_guard)
    try:
        reload()
    except Exception:
        pass
    raise
units = Path.home() / '.config/systemd/user'
units.mkdir(parents=True, exist_ok=True)
for name in ['kchat-regression-check.service', 'kchat-regression-check.timer']:
    shutil.copy2(ROOT / 'systemd' / name, units / name)
for service in ['kchat-web.service', 'kchat-tools.service', 'hermes-gateway-87a9f393.service']:
    directory = units / (service + '.d')
    directory.mkdir(exist_ok=True)
    shutil.copy2(ROOT / 'systemd/post-start.conf', directory / '90-kchat-regression.conf')
executable = Path.home() / '.local/bin/kchat-regression'
executable.parent.mkdir(parents=True, exist_ok=True)
executable.write_text('#!/bin/sh\nexec ' + cfg['python'] + ' ' + str(ROOT / 'cli.py') + ' "$@"\n')
executable.chmod(0o755)
subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
subprocess.run(
    [
        'systemd-analyze',
        '--user',
        'verify',
        str(units / 'kchat-regression-check.service'),
        str(units / 'kchat-regression-check.timer'),
    ],
    check=True,
)
atomic(
    cfg['state'] / 'installation.json',
    {
        'guard_sha256': hashlib.sha256(guard.read_bytes()).hexdigest(),
        'account_sender_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
        'production_services_restarted': False,
        'timer_enabled': False,
    },
)
print(
    'Installed persistent recipe, exact-recipient guard and post-start hooks. Timer remains off until initial validation.'
)
