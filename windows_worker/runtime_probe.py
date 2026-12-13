"""CLI adapter for the trusted Win32 startup probe used by the Windows worker."""

import json
from pathlib import Path
import subprocess
import sys


def probe(directory, executable, output):
    command = [
        'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe',
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy',
        'Bypass',
        '-File',
        str(Path(__file__).with_suffix('.ps1')),
        '-Directory',
        str(directory),
        '-Executable',
        executable,
        '-Output',
        str(output),
    ]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45)
    if result.returncode:
        raise RuntimeError(result.stdout.decode('utf-8', errors='replace')[-3000:])
    return json.loads(Path(output).read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    try:
        print(json.dumps(probe(*sys.argv[1:4]), ensure_ascii=False))
    except Exception as error:
        print('NATIVE_STARTUP_ERROR: ' + str(error), file=sys.stderr)
        sys.exit(1)
