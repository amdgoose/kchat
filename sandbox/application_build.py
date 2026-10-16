"""Build/test/package a Rust application inside the private account container."""
import argparse,hashlib,json,os,re,shutil,subprocess,sys,zipfile
from pathlib import Path

EXCLUDED={'.build','.tmp','target','node_modules','.git','.cargo','.venv','__pycache__'}
PRIVATE_SUFFIXES={'.key','.pem','.sqlite','.sqlite3','.db','.log'}


def command(args,cwd,env,timeout=120):
    process=subprocess.run(args,cwd=cwd,env=env,timeout=timeout,capture_output=True,text=True)
    if process.returncode:
        raise ValueError(' '.join(args)+' failed:\n'+(process.stdout+process.stderr)[-10000:])
    return process.stdout,process.stderr


def build(project,static=False):
    project=Path(project).resolve()
    if not project.is_relative_to(Path('/workspace')) or project==Path('/workspace'):
        raise ValueError('Project must be a subdirectory of /workspace')
    if not (project/'Cargo.toml').is_file() or (project/'Cargo.toml').is_symlink():raise ValueError('Cargo.toml not found or is a symlink')
    if not (project/'README.md').is_file() or (project/'README.md').is_symlink():raise ValueError('Add a regular README.md with launch instructions first')
    Path('/workspace/.tmp').mkdir(exist_ok=True,mode=0o700)
    env={**os.environ,'TMPDIR':'/workspace/.tmp','CARGO_TARGET_DIR':'/workspace/.build/cargo','CARGO_HOME':'/workspace/.cargo'}
    if static:env['RUSTFLAGS']=(env.get('RUSTFLAGS','')+' -C target-feature=+crt-static').strip()
    out,_=command(['cargo','metadata','--no-deps','--format-version','1'],project,env)
    metadata=json.loads(out)
    package=next((p for p in metadata['packages'] if Path(p['manifest_path']).resolve()==project/'Cargo.toml'),None)
    if not package:raise ValueError('Select a Cargo package directory rather than a workspace root')
    binaries=[t['name'] for t in package['targets'] if 'bin' in t['kind']]
    if not binaries:raise ValueError('No binary target declared')
    if not (project/'Cargo.lock').exists():command(['cargo','generate-lockfile'],project,env)
    out,err=command(['cargo','test','--locked','--color','never'],project,env)
    tests={'summary':[line for line in (out+err).splitlines() if line.startswith('test result:')]}
    command(['cargo','build','--release','--locked','--color','never'],project,env)
    directory=project/'dist';directory.mkdir(exist_ok=True,mode=0o700)
    if directory.is_symlink() or not directory.resolve().is_relative_to(project):raise ValueError('Unsafe dist directory')
    outputs=[]
    for name in binaries:
        source=Path(metadata['target_directory'])/'release'/name
        target=directory/name
        if target.is_symlink():raise ValueError('Unsafe binary destination')
        shutil.copyfile(source,target);target.chmod(0o700)
        inspected=subprocess.run(['ldd',str(target)],capture_output=True,text=True)
        linkage=(inspected.stdout+inspected.stderr).strip()
        if static and not any(t in linkage for t in ('statically linked','not a dynamic executable')):
            raise ValueError('Requested static binary is dynamically linked: '+linkage)
        outputs.append({'name':name,'bytes':target.stat().st_size,'linkage':linkage})
    name=re.sub(r'[^A-Za-z0-9_-]','-',project.name) or 'application'
    archive=project.parent/(name+'-application.zip');pending=archive.with_suffix('.zip.new')
    try:
        with zipfile.ZipFile(pending,'w',compression=zipfile.ZIP_DEFLATED) as zipped:
            for p in sorted(project.rglob('*')):
                rel=p.relative_to(project)
                if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(project):continue
                if any(part in EXCLUDED or part.startswith('.env') for part in rel.parts):continue
                if p.suffix.lower() in PRIVATE_SUFFIXES or '.before-' in p.name:continue
                if p.suffix in ('.zip','.tar','.gz'):continue
                zipped.write(p,arcname=name+'/'+str(rel))
        if pending.stat().st_size>20*1024*1024:raise ValueError('ZIP exceeds the 20 MiB export limit; remove unneeded assets')
        pending.replace(archive);archive.chmod(0o600)
    finally:pending.unlink(missing_ok=True)
    return {'success':True,'archive':str(archive),'bytes':archive.stat().st_size,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'tests':tests,'binaries':outputs,'ui_validation':'not performed by this command','next_step':'Export this ZIP with kchat_workspace action=export; report UI checks separately.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',required=True);parser.add_argument('--static',action='store_true')
    args=parser.parse_args()
    try:result=build(args.project,args.static)
    except (ValueError,OSError,subprocess.TimeoutExpired) as error:
        print(json.dumps({'success':False,'error':str(error)},ensure_ascii=False));sys.exit(1)
    print(json.dumps(result,ensure_ascii=False))
