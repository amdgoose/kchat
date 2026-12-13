"""Export committed Hermes code only; never include a live profile or credentials."""

import argparse
from pathlib import Path, PurePosixPath
import subprocess
import tarfile

PREFIXES = {
    'tools',
    'hermes_cli',
    'agent',
    'providers',
    'gateway',
    'cron',
    'native',
    'acp_adapter',
    'tui_gateway',
    'hermes',
    'hermes_platform',
    'plugins',
}


def package(repo, output):
    repo, output = Path(repo).resolve(), Path(output).resolve()
    if output.exists():
        raise ValueError('Output exists; choose a new archive path.')
    revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    output.parent.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(['git', '-C', str(repo), 'archive', revision], stdout=subprocess.PIPE)
    count = 0
    try:
        with tarfile.open(fileobj=process.stdout, mode='r|') as source, tarfile.open(output, 'w') as target:
            for entry in source:
                path = PurePosixPath(entry.name)
                if not entry.isfile() or any(x.startswith('.') for x in path.parts):
                    continue
                wanted = (
                    len(path.parts) == 1
                    and (
                        path.suffix == '.py'
                        or path.name in {'pyproject.toml', 'README.md', 'LICENSE', 'compat_manifest.json'}
                    )
                ) or (path.parts[0] in PREFIXES and path.suffix in {'.py', '.json', '.yaml', '.md'})
                if wanted:
                    target.addfile(entry, source.extractfile(entry))
                    count += 1
        if process.wait() != 0:
            raise RuntimeError('git archive failed')
    except BaseException:
        process.kill()
        process.wait()
        output.unlink(missing_ok=True)
        raise
    print(f'Exported {count} committed source files from {revision} to {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hermes-repo', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    package(args.hermes_repo, args.output)
