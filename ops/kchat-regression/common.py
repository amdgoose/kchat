"""Durable, private state for the post-update KChat regression recipe."""

import contextlib, fcntl, hashlib, json, os, subprocess, time
from pathlib import Path

DEFAULT_CONFIG = Path('/home/arnaud/HERMES/kchat-data/regression/config.json')


def config(path=DEFAULT_CONFIG):
    value = json.loads(Path(path).read_text())
    for key in ['app', 'core', 'data', 'profile', 'state', 'studio']:
        value[key] = Path(value[key])
    return value


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.' + str(os.getpid()) + '.tmp')

    def encode(item):
        if isinstance(item, (bytes, bytearray)):
            return {'binary_sha256': hashlib.sha256(item).hexdigest(), 'bytes': len(item)}
        if isinstance(item, Path):
            return str(item)
        raise TypeError('Unsupported report field: ' + type(item).__name__)

    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=encode))
    temporary.chmod(0o600)
    temporary.replace(path)


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@contextlib.contextmanager
def lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open('a') as handle:
        os.chmod(path, 0o600)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another regression run is active') from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def revision(path):
    result = subprocess.run(['git', '-C', str(path), 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=5)
    return result.stdout.strip() if result.returncode == 0 else 'not-a-git-checkout'


def fingerprint(cfg):
    files = {}

    def collect(label, root, paths):
        for path in paths:
            if (
                path.is_file()
                and (
                    path.suffix in ('.py', '.js', '.css', '.yaml', '.toml', '.json', '.md', '.lock')
                    or path.name == 'requirements.txt'
                )
                and (path.suffix != '.md' or path.name in ('SOUL.md', 'AGENTS.md', 'SKILL.md'))
                and not path.name.startswith('test_')
                and '__pycache__' not in path.parts
            ):
                files[label + '/' + str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()

    app = cfg['app']
    core = cfg['core']
    suite = Path(__file__).parent
    collect(
        'kchat',
        app,
        list(app.glob('*'))
        + [p for name in ['plugins', 'sandbox', 'static', 'profiling'] for p in (app / name).rglob('*')],
    )
    collect(
        'hermes',
        core,
        [p for name in ['agent', 'gateway', 'hermes_cli', 'plugins', 'tools'] for p in (core / name).rglob('*')]
        + list(core.glob('*.py'))
        + [core / 'pyproject.toml', core / 'uv.lock'],
    )
    collect('recipe', suite, list(suite.glob('*.py')) + list((suite / 'tests').glob('*.py')))
    craft = cfg['app'].parent / 'craft-pilot'
    collect(
        'craft',
        craft,
        [
            craft / name
            for name in [
                'apps-manifest.json',
                'tool-schemas.json',
                'release-manifest.json',
                'bootstrap.py',
                'run_plan.py',
            ]
        ]
        + list((craft / 'skills').rglob('*.md')),
    )
    speech = suite.parent / 'speech'
    collect('speech', speech, list(speech.glob('*.py')) + [speech / 'requirements.txt'])
    video_engine = Path(cfg.get('video_engine', '/home/arnaud/Arnaud/AI/ltx25-studio'))
    collect(
        'ltx',
        video_engine,
        [
            video_engine / name
            for name in [
                'app.py',
                'core.py',
                'persistent_engine.py',
                'persistent_worker.py',
                'resident_weights.py',
                'video_export.py',
                'continuation.py',
                'anchor_guidance.py',
            ]
        ],
    )
    for name, path in [
        ('gateway_config', cfg['profile'].parent.parent / 'config.yaml'),
        ('kchat_profile_config', cfg['profile'] / 'config.yaml'),
        ('kchat_profile_soul', cfg['profile'] / 'SOUL.md'),
        ('kchat_profile_plugin', cfg['profile'] / 'plugins/kchat_account/__init__.py'),
        ('image_client', cfg['app'].parent / 'site-chat/video_client.py'),
    ]:
        if path.is_file():
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    settings = {key: cfg.get(key) for key in ('operator_owner', 'frames', 'fps', 'origin', 'base_url', 'deadlines')}
    version = {'hermes_revision': revision(core), 'files': files, 'recipe_version': 1, 'recipe_settings': settings}
    version['id'] = hashlib.sha256(json.dumps(version, sort_keys=True).encode()).hexdigest()
    return version


def status(cfg, result):
    atomic(cfg['state'] / 'latest.json', result)
