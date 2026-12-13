"""Runs one build command as the unprivileged compiler account, without broker secrets."""

import json
from pathlib import Path
import subprocess
import sys

if __name__ == '__main__':
    payload = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    with open(payload['log'], 'ab', buffering=0) as output:
        result = subprocess.run(
            payload['command'],
            cwd=payload['cwd'],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    sys.exit(result.returncode)
