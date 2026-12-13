"""Detect settled source versions and run their full regression exactly once."""

import json, subprocess, sys, time
from pathlib import Path
from common import atomic, config, fingerprint, lock, read, status


def decision(observation, version, versions, now, settle):
    if observation.get('version') != version:
        return 'PENDING', {'version': version, 'since': now}
    if version in versions:
        previous = versions[version]
        return previous.get('status', 'INTERRUPTED'), observation
    return ('READY' if now - observation['since'] >= settle else 'PENDING'), observation


def check(cfg):
    with lock(cfg['state'] / 'watch.lock'):
        version = fingerprint(cfg)
        now = time.time()
        versions = read(cfg['state'] / 'versions.json', {})
        action, observation = decision(
            read(cfg['state'] / 'observed.json', {}), version['id'], versions, now, cfg['settle_seconds']
        )
        atomic(cfg['state'] / 'observed.json', observation)
        if action == 'READY':
            # Fresh process: no imported old KChat/Hermes modules survive an update.
            command = [
                cfg['python'],
                str(Path(__file__).with_name('cli.py')),
                '--config',
                cfg['_config_path'],
                'run',
                '--full',
            ]
            result = subprocess.run(command, timeout=cfg.get('run_timeout_seconds', 1500))
            if result.returncode == 75:
                status(
                    cfg,
                    {
                        'status': 'DEFERRED',
                        'version': version['id'],
                        'checked_at': now,
                        'reason': 'Services unavailable, another run or a real conversation is active',
                    },
                )
            elif result.returncode:
                latest = read(cfg['state'] / 'latest.json', {})
                if latest.get('version') != version['id'] or latest.get('status') in ('PENDING', 'DEFERRED'):
                    status(
                        cfg,
                        {
                            'status': 'BLOCKED',
                            'version': version['id'],
                            'checked_at': now,
                            'reason': 'Preflight failed; see the regression service journal. No automatic external retry.',
                        },
                    )
            return result.returncode
        if action == 'PENDING':
            status(
                cfg,
                {
                    'status': 'PENDING',
                    'version': version['id'],
                    'since': observation['since'],
                    'reason': 'Waiting for update files to settle',
                },
            )
        elif action == 'RUNNING':
            # This watcher is the sole scheduled parent. If a prior process died,
            # never replay a possibly delivered WhatsApp message automatically.
            try:
                with lock(cfg['state'] / 'run.lock'):
                    previous = versions[version['id']]
                    previous['status'] = 'INTERRUPTED'
                    previous['error'] = 'Previous regression process ended without a final report'
                    versions[version['id']] = previous
                    atomic(cfg['state'] / 'versions.json', versions)
                    status(cfg, previous)
            except RuntimeError:
                pass
        print('regression', action, version['id'][:12], flush=True)
        return 1 if action in ('FAIL', 'STALE', 'INTERRUPTED', 'BLOCKED') else 0
