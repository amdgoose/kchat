#!/usr/bin/env python3
import argparse, json, re, sys
from pathlib import Path
from common import DEFAULT_CONFIG, config, fingerprint, read


def main():
    parser = argparse.ArgumentParser(description='KChat/Hermes post-update regression recipe')
    parser.add_argument('--config', default=str(DEFAULT_CONFIG))
    sub = parser.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run')
    mode = run.add_mutually_exclusive_group()
    mode.add_argument('--full', action='store_true')
    mode.add_argument('--no-send', action='store_true')
    run.add_argument('--retry', action='store_true')
    sub.add_parser('watch')
    sub.add_parser('status')
    sub.add_parser('version')
    clean = sub.add_parser('cleanup')
    clean.add_argument('run_id')
    args = parser.parse_args()
    cfg = config(args.config)
    cfg['_config_path'] = str(Path(args.config).resolve())
    if args.command == 'cleanup':
        if not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{10}', args.run_id):
            parser.error('Invalid run identifier')
        from cleanup import cleanup

        result = cleanup(cfg, cfg['state'] / 'runs' / args.run_id)
        print('Regression account cleanup complete:', result['run_id'])
        return 0
    if args.command == 'version':
        print(json.dumps(fingerprint(cfg), indent=2))
        return 0
    if args.command == 'status':
        version = fingerprint(cfg)
        report = read(cfg['state'] / 'versions.json', {}).get(version['id']) or read(
            cfg['state'] / 'latest.json', {'status': 'NOT_RUN'}
        )
        print(
            json.dumps(
                {
                    'current_version': version['id'],
                    'current_version_validated': report.get('version') == version['id']
                    and report.get('status') == 'PASS',
                    'report': report,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if report.get('version') == version['id'] and report.get('status') == 'PASS' else 1
    if args.command == 'watch':
        from watch import check

        try:
            return check(cfg)
        except Exception as error:
            print('Regression watcher:', type(error).__name__, str(error), file=sys.stderr)
            return 1
    from runner import Deferred, execute

    try:
        result = execute(cfg, 'full' if args.full else 'no-send', args.retry)
    except Deferred as error:
        print('DEFERRED:', str(error), flush=True)
        return 75
    except RuntimeError as error:
        if str(error) == 'Another regression run is active':
            print('DEFERRED:', str(error), flush=True)
            return 75
        print('BLOCKED:', str(error), file=sys.stderr)
        return 1
    print(
        json.dumps(
            {k: result.get(k) for k in ['status', 'run_id', 'version', 'directory', 'error', 'cleanup_complete']},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result['status'] in ('PASS', 'PARTIAL_NO_SEND') else 1


if __name__ == '__main__':
    sys.exit(main())
