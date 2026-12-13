"""Pre-publication checks. Reports names/line numbers, never matched secret values."""

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SKIP = {'.git', '__pycache__', '.venv', 'build', 'node_modules', 'runtime'}
PATTERNS = [
    re.compile(r'gh[pousr]_[A-Za-z0-9]{25,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{30,}'),
    re.compile(r'sk-(?:proj-)?[A-Za-z0-9_-]{30,}'),
    re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    re.compile(r'(?i)(?:api[_-]?key|password|access[_-]?token|secret)\s*[:=]\s*[\'"][A-Za-z0-9+/=_-]{24,}[\'"]'),
]


def audit():
    errors = []
    count = 0
    for p in ROOT.rglob('*'):
        rel = p.relative_to(ROOT)
        if any(x in SKIP for x in rel.parts) or not p.is_file():
            continue
        count += 1
        if (
            p.suffix in {'.db', '.sqlite', '.sqlite3', '.key', '.pem', '.zip'}
            or p.name
            in {'.env', 'deployment.toml', 'search-provider.json', 'qa-fixtures.json', 'production-qa-fixtures.json'}
            or (p.name.endswith('.env') and not p.name.endswith('.example'))
        ):
            errors.append(str(rel) + ': private/generated file')
            continue
        try:
            text = p.read_text('utf-8')
        except UnicodeDecodeError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            line = line.replace("'test-password-long-enough'", "'[TEST_FIXTURE]'")
            if any(pattern.search(line) for pattern in PATTERNS):
                errors.append(str(rel) + ':' + str(i) + ': possible secret')
    for message in errors:
        print(message)
    print('Checked', count, 'source files;', len(errors), 'issues')
    return not errors


if __name__ == '__main__':
    sys.exit(0 if audit() else 1)
