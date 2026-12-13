"""Trusted project writer inside the account sandbox; no application-specific code."""

import json, re, subprocess
from pathlib import Path


def validate_bundle(bundle):
    if not isinstance(bundle, dict) or not isinstance(bundle.get('files'), list):
        raise ValueError('Expected files array')
    if not 1 <= len(bundle['files']) <= 10:
        raise ValueError('One to ten files required')
    total = 0
    paths = set()
    for item in bundle['files']:
        name = item.get('path')
        content = item.get('content')
        if not isinstance(name, str) or not (
            name == 'README.md' or re.fullmatch(r'src/[a-zA-Z][a-zA-Z0-9_]*\.rs', name)
        ):
            raise ValueError('Only README.md and simple src/*.rs paths are allowed')
        if name in ('src/native_canvas.rs', 'src/main.rs') or name in paths:
            raise ValueError('Native backend and entrypoint are immutable; no duplicate paths')
        if not isinstance(content, str):
            raise ValueError('File content must be text')
        if name.endswith('.rs') and re.search(r'\bwinapi\b|extern\s+"system"|#\s*\[\s*link\b', content):
            raise ValueError('Use the provided CanvasApplication backend; do not rewrite Windows FFI')
        total += len(content.encode())
        paths.add(name)
    if total > 65000:
        raise ValueError('Generated sources exceed 65 KB')
    if 'src/app.rs' not in paths or 'README.md' not in paths:
        raise ValueError('src/app.rs and README.md are required; expose pub fn create()->Box<dyn CanvasApplication>')
    deps = bundle.get('dependencies', [])
    if not isinstance(deps, list) or len(deps) > 8:
        raise ValueError('Invalid dependencies')
    names = set()
    for dep in deps:
        if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,60}', dep.get('name', '')) or dep['name'] in names:
            raise ValueError('Invalid dependency name')
        if not re.fullmatch(r'[0-9][0-9A-Za-z.*^~+<>=, -]{0,40}', dep.get('version', '')):
            raise ValueError('Use a crates.io version, no path/git/source overrides')
        if (
            not isinstance(dep.get('windows_only'), bool)
            or not isinstance(dep.get('features'), list)
            or any(not isinstance(f, str) or not re.fullmatch(r'[a-zA-Z0-9_/-]{1,60}', f) for f in dep['features'])
        ):
            raise ValueError('Invalid dependency features')
        names.add(dep['name'])
    return bundle


def apply(project, job_id, bundle):
    validate_bundle(bundle)
    project = Path(project).resolve()
    if not project.is_relative_to(Path('/workspace/applications')):
        raise ValueError('Invalid project directory')
    marker = project / '.application-job.json'
    if marker.is_symlink() or not marker.is_file() or json.loads(marker.read_text()).get('job') != job_id:
        raise ValueError('Project does not belong to this job')
    manifest = (
        '[package]\nname="application-'
        + job_id[:12]
        + '"\nversion="0.1.0"\nedition="2021"\n\n[profile.release]\nstrip=true\nopt-level="s"\nlto=true\n'
    )
    for windows_only in (False, True):
        deps = [d for d in bundle.get('dependencies', []) if d['windows_only'] == windows_only]
        if deps:
            manifest += '\n' + ("[target.'cfg(windows)'.dependencies]" if windows_only else '[dependencies]') + '\n'
            for d in deps:
                manifest += (
                    d['name']
                    + ' = { version = '
                    + json.dumps(d['version'])
                    + ', features = '
                    + json.dumps(d['features'])
                    + ' }\n'
                )
    old = (project / 'Cargo.toml').read_text()
    if manifest != old:
        (project / 'Cargo.toml').write_text(manifest)
        (project / 'Cargo.lock').unlink(missing_ok=True)
    # Only this job's fresh generated source is replaced; never another project.
    wanted = {i['path'] for i in bundle['files']}
    for p in (project / 'src').glob('*.rs'):
        if p.name not in ('native_canvas.rs', 'main.rs') and 'src/' + p.name not in wanted:
            p.unlink()
    for item in bundle['files']:
        p = project / item['path']
        if p.is_symlink():
            raise ValueError('Symlink source is forbidden')
        p.write_text(item['content'], encoding='utf-8')
    modules = sorted(Path(i['path']).stem for i in bundle['files'] if i['path'].endswith('.rs'))
    entry = (
        '#![cfg_attr(windows,windows_subsystem="windows")]\nmod native_canvas;\n'
        + ''.join('mod ' + name + ';\n' for name in modules)
        + 'fn main(){if let Err(e)=native_canvas::run(app::create()){eprintln!("{e}");std::process::exit(1);}}\n'
    )
    (project / 'src/main.rs').write_text(entry)
    # Compile already through the same checked builder, never a model command.
    result = subprocess.run(
        ['python', '/opt/application_build.py', '--project', str(project), '--platform', 'windows', '--desktop'],
        capture_output=True,
        text=True,
        timeout=300,
    )
    try:
        report = json.loads(result.stdout.strip())
    except ValueError:
        report = {'success': False, 'error': (result.stdout + result.stderr)[-10000:]}
    if report.get('success'):
        summaries = report.get('tests', {}).get('summary', [])
        passed = sum(int(n) for n in re.findall(r'test result: ok\. (\d+) passed', ' '.join(summaries)))
        if passed < 1:
            return {
                'success': False,
                'error': 'Add meaningful automated model tests; zero tests is not a validated application',
            }
        report['model_tests_passed'] = passed
    return report
