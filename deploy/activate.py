"""Fresh install from a prepared bundle. Never called by prepare.py or tests."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import yaml
from dotenv import dotenv_values


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--apply', action='store_true', help='Create the new deployment and user service files')
    p.add_argument('--admin', action='store_true', help='Also install the administrator dashboard plugin')
    p.add_argument('--start', action='store_true', help='Start KChat services after preparing the profile')
    args = p.parse_args()
    bundle = Path(__file__).resolve().parent
    c = json.loads((bundle / 'deployment.json').read_text())
    root = Path(c['root'])
    home = Path(c['hermes_home'])
    repo = Path(c['hermes_repo'])
    work = root / 'tools/kchat'
    profile = home / 'profiles/kchat'
    data = root / 'data'
    if not args.apply:
        print('Fresh installation target:', work)
        print('Private Hermes profile:', profile)
        print('Use --apply only on the new server. Existing application/profile targets are refused.')
        return
    for path in (work, profile, data):
        if path.exists():
            raise SystemExit('Refusing existing deployment: ' + str(path))
    if not (home / 'config.yaml').is_file() or not (repo / 'gateway/control_socket.py').is_file():
        raise SystemExit('Install and configure Hermes first.')
    if not Path(c['python']).is_file():
        raise SystemExit('Python virtual environment not found.')
    mail = dotenv_values(root / 'mail.env')
    if not all(mail.get(k) for k in ('EMAIL_ADDRESS', 'EMAIL_PASSWORD', 'EMAIL_SMTP_HOST')):
        raise SystemExit('Configure root/mail.env before activation; email verification requires SMTP.')
    if args.admin and (home / 'plugins/kchat-admin').exists():
        raise SystemExit('Administrator plugin already exists; review manually.')
    config = yaml.safe_load((home / 'config.yaml').read_text()) or {}
    if not config.get('model'):
        raise SystemExit('Select and verify a model in Hermes first.')
    child = {k: config[k] for k in ('model', 'providers', 'auxiliary', 'agent') if k in config}
    child['agent'] = dict(child.get('agent') or {})
    child['agent']['max_turns'] = 60
    # Eager schemas require the small compatibility patch shipped in patches/.
    if 'eager_tools' not in (repo / 'tools/tool_search.py').read_text(encoding='utf-8'):
        raise SystemExit('Apply patches/hermes-tool-search-eager.patch to Hermes first; see docs/INSTALLATION.md.')
    child.update(
        platforms={},
        platform_toolsets={'api_server': ['web', 'kchat_account', 'kchat_hermes', 'no_mcp']},
        plugins={'enabled': ['kchat-account'], 'entries': {'kchat-account': {'allow_tool_override': True}}},
        memory={'memory_enabled': False},
        nous={'guest': False},
        tools={
            'connectors': {'enabled': False},
            'tool_search': {
                'enabled': 'on',
                'eager': [
                    'kchat_application',
                    'kchat_document',
                    'kchat_generate_image',
                    'kchat_generate_video',
                    'kchat_browser',
                    'kchat_workspace',
                    'kchat_execute',
                    'kchat_send_to_me',
                    'khassoum_site',
                    'kchat_hermes',
                    'skill_manage',
                ],
            },
        },
        api_server={'max_concurrent_runs': 6},
    )
    for path in (
        root,
        data,
        root / 'media',
        root / 'media/media/kchat',
        root / 'sites',
        profile,
        profile / 'workspace',
    ):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / 'mail.env').chmod(0o600)
    shutil.copytree(bundle / 'app', work)
    (profile / 'config.yaml').write_text(yaml.safe_dump(child, allow_unicode=True, sort_keys=False))
    (profile / 'config.yaml').chmod(0o600)
    (profile / 'profile.yaml').write_text('description: KChat private accounts\ndescription_auto: false\n')
    (profile / '.env').write_text(
        'API_SERVER_KEY='
        + secrets.token_hex(32)
        + '\nAPI_SERVER_HOST=127.0.0.1\nAPI_SERVER_PORT=8643\nAPI_SERVER_MODEL_NAME=kchat\n'
    )
    (profile / '.env').chmod(0o600)
    shutil.copy2(work / 'SOUL.md', profile / 'SOUL.md')
    shutil.copytree(work / 'plugins/kchat_account', profile / 'plugins/kchat_account')
    for filename in ('providers.yaml', 'custom_providers.yaml'):
        if (home / filename).is_file():
            shutil.copy2(home / filename, profile / filename)
            (profile / filename).chmod(0o600)
    for filename in ('tools-bridge.key', 'admin-bridge.key'):
        (data / filename).write_text(secrets.token_hex(32))
        (data / filename).chmod(0o600)
    units = Path.home() / '.config/systemd/user'
    units.mkdir(parents=True, exist_ok=True)
    for name in ('web', 'tools'):
        shutil.copy2(bundle / f'kchat-{name}.service', units / f'kchat-{name}.service')
    if args.admin:
        shutil.copytree(work / 'hermes_admin', home / 'plugins/kchat-admin')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        shutil.copy2(home / 'config.yaml', home / ('config.yaml.before-kchat-' + stamp))
        plugins = config.setdefault('plugins', {})
        enabled = plugins.setdefault('enabled', [])
        if 'kchat-admin' not in enabled:
            enabled.append('kchat-admin')
        plugins['disabled'] = [x for x in plugins.get('disabled', []) if x != 'kchat-admin']
        (home / 'config.yaml').write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
    # Initialize the web schema before the scheduler process reads it.
    import os

    env = {**os.environ, 'HERMES_HOME': str(profile), 'PYTHONPATH': str(repo), 'KCHAT_MAIL_ENV': str(root / 'mail.env')}
    subprocess.run([c['python'], '-c', 'import app'], cwd=work, env=env, check=True)
    if args.start:
        subprocess.run(
            ['docker', 'image', 'inspect', 'kchat-private-tools:application-pipeline-v8'],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        sys.path.insert(0, str(repo))
        from gateway.control_socket import rescan_gateway_profiles, reload_gateway_plugins

        rescan_gateway_profiles(home)
        reload_gateway_plugins(home, profile_home=profile)
        subprocess.run(['systemctl', '--user', 'enable', '--now', 'kchat-web', 'kchat-tools'], check=True)
    print('Prepared application:', work)
    print(
        'Add model/search provider keys to', profile / '.env', 'as needed; they are never copied from another account.'
    )
    print('Install the generated nginx.conf only after creating TLS certificates and granting static-site read access.')
    if args.admin:
        print('Reload/restart the Hermes WEB DASHBOARD service to expose Comptes KChat. Do not restart the model.')


if __name__ == '__main__':
    main()
