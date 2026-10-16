"""Build/test/package a Rust application inside the private account container."""
import argparse,hashlib,json,os,re,shutil,subprocess,sys,zipfile
from pathlib import Path

EXCLUDED={'.application-job.json','.build','.tmp','target','node_modules','.git','.cargo','.venv','__pycache__'}
PRIVATE_SUFFIXES={'.key','.pem','.sqlite','.sqlite3','.db','.log'}


def command(args,cwd,env,timeout=120):
    process=subprocess.run(args,cwd=cwd,env=env,timeout=timeout,capture_output=True,text=True)
    if process.returncode:
        # Rust test assertions are stdout; warnings are stderr. Preserve the
        # actual failure rather than letting a long warning list bury it.
        error=re.search(r'(?m)^error(?:\[|:)',process.stderr)
        diagnostic=process.stderr[max(0,error.start()-100):error.start()+4500] if error else process.stderr[-3500:]
        raise ValueError(' '.join(args)+' failed:\n'+process.stdout[-6500:]+'\n'+diagnostic)
    return process.stdout,process.stderr


def build(project,static=False,platform='linux',desktop=False):
    if platform not in ('linux','windows'):raise ValueError('Platform must be linux or windows')
    if desktop and platform!='windows':raise ValueError('The desktop verifier currently supports Windows; select a native Linux backend separately')
    project=Path(project).resolve()
    if not project.is_relative_to(Path('/workspace')) or project==Path('/workspace'):
        raise ValueError('Project must be a subdirectory of /workspace')
    if not (project/'Cargo.toml').is_file() or (project/'Cargo.toml').is_symlink():raise ValueError('Cargo.toml not found or is a symlink')
    if not (project/'README.md').is_file() or (project/'README.md').is_symlink():raise ValueError('Add a regular README.md with launch instructions first')
    interface={'kind':'unspecified','ui_execution':'not performed'}
    if desktop:
        descriptor=project/'desktop.json'
        if descriptor.is_symlink() or not descriptor.is_file():raise ValueError('A native desktop project requires desktop.json declaring kind=native-desktop and platforms=[windows]')
        interface=json.loads(descriptor.read_text())
        if interface.get('kind')!='native-desktop' or 'windows' not in interface.get('platforms',[]):raise ValueError('Desktop descriptor does not declare native Windows support')
        interface['ui_execution']='not performed'
    Path('/workspace/.tmp').mkdir(exist_ok=True,mode=0o700)
    env={**os.environ,'TMPDIR':'/workspace/.tmp','CARGO_TARGET_DIR':'/workspace/.build/cargo','CARGO_HOME':'/workspace/.cargo'}
    if static and platform=='linux':env['RUSTFLAGS']=(env.get('RUSTFLAGS','')+' -C target-feature=+crt-static').strip()
    out,_=command(['cargo','metadata','--no-deps','--format-version','1'],project,env)
    metadata=json.loads(out)
    package=next((p for p in metadata['packages'] if Path(p['manifest_path']).resolve()==project/'Cargo.toml'),None)
    if not package:raise ValueError('Select a Cargo package directory rather than a workspace root')
    binaries=[t['name'] for t in package['targets'] if 'bin' in t['kind']]
    if not binaries:raise ValueError('No binary target declared')
    for target in package['targets']:
        if 'bin' in target['kind'] and not Path(target['src_path']).is_file():
            raise ValueError('Cargo binary target '+target['name']+' points to missing source '+target['src_path']+'. Fix [[bin]].path or create that source; do not delete/rewrite the whole project.')
    if not (project/'Cargo.lock').exists():command(['cargo','generate-lockfile'],project,env)
    try:out,err=command(['cargo','test','--locked','--color','never'],project,env)
    except ValueError as error:
        hint=(' Windows UI modules and imports must be inside #[cfg(windows)]; put Windows-only crates in [target.\'cfg(windows)\'.dependencies]. Keep the model and tests platform-independent. Optional dependencies alone do not gate imports.' if platform=='windows' and re.search(r'could not find.*(?:um|shared)|unresolved import.*winapi|cannot find -l(?:user32|gdi32)|failed to resolve.*winapi',str(error)) else '')
        raise ValueError(str(error)+hint) from error
    tests={'summary':[line for line in (out+err).splitlines() if line.startswith('test result:')]}
    target_triple='x86_64-pc-windows-gnu' if platform=='windows' else None
    build_args=['cargo','build','--release','--locked','--color','never']
    if target_triple:
        env.update(CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER='x86_64-w64-mingw32-gcc-posix')
        env['RUSTFLAGS']=(env.get('RUSTFLAGS','')+' -C target-feature=+crt-static -C link-arg=-static-libgcc -C link-arg=-static').strip()
        command(['cargo','test','--no-run','--locked','--color','never','--target',target_triple],project,env)
        tests['windows_test_compilation']='passed'
        tests['windows_execution']='not performed; requires a Windows runner'
        build_args+=['--target',target_triple]
    command(build_args,project,env)
    dist=project/'dist'
    if dist.is_symlink():raise ValueError('Unsafe dist directory')
    directory=dist/'windows-x86_64' if target_triple else dist
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    if directory.is_symlink() or not directory.resolve().is_relative_to(project):raise ValueError('Unsafe dist directory')
    outputs=[]
    packaged_binaries=set()
    for name in binaries:
        filename=name+'.exe' if target_triple else name
        base=Path(metadata['target_directory'])
        source=(base/target_triple/'release'/filename) if target_triple else (base/'release'/filename)
        target=directory/filename
        if target.is_symlink():raise ValueError('Unsafe binary destination')
        shutil.copyfile(source,target);target.chmod(0o700)
        if target_triple:
            inspected=subprocess.run(['x86_64-w64-mingw32-objdump','-p',str(target)],capture_output=True,text=True,check=True)
            dependencies=re.findall(r'DLL Name:\s*(\S+)',inspected.stdout)
            if desktop:
                if not re.search(r'Subsystem\s+0*2\s+\(Windows GUI\)',inspected.stdout):raise ValueError('Desktop binary must use the Windows GUI subsystem, not a console/web launcher')
                if not re.search(r'\bCreateWindowEx[AW]\b',inspected.stdout) or not re.search(r'\b(?:GetMessage|PeekMessage)[AW]\b',inspected.stdout):raise ValueError('Desktop binary lacks native window creation/message-loop imports; do not substitute a browser launcher')
                interface['pe_native_window_checks']='passed; GUI subsystem, window creation and message loop imports'
            # Standard Windows system DLLs are supplied by Windows. Refuse a
            # package missing another runtime, rather than ship a broken .exe.
            system={'kernel32.dll','ntdll.dll','msvcrt.dll','ucrtbase.dll','advapi32.dll','bcrypt.dll','bcryptprimitives.dll','ws2_32.dll','userenv.dll','secur32.dll','shell32.dll','user32.dll','gdi32.dll','ole32.dll','oleaut32.dll','comdlg32.dll','comctl32.dll','crypt32.dll','rpcrt4.dll','shlwapi.dll','iphlpapi.dll','dbghelp.dll','version.dll','winmm.dll'}
            extra=[d for d in dependencies if d.lower() not in system and not d.lower().startswith(('api-ms-win-','ext-ms-win-'))]
            if extra:raise ValueError('Additional Windows DLLs must be bundled and tested: '+', '.join(extra))
            linkage='Windows system DLLs: '+', '.join(dependencies)
        else:
            inspected=subprocess.run(['ldd',str(target)],capture_output=True,text=True)
            linkage=(inspected.stdout+inspected.stderr).strip()
            if static and not any(t in linkage for t in ('statically linked','not a dynamic executable')):
                raise ValueError('Requested static binary is dynamically linked: '+linkage)
        packaged_binaries.add(target.relative_to(project))
        outputs.append({'name':filename,'bytes':target.stat().st_size,'linkage':linkage,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
    name=re.sub(r'[^A-Za-z0-9_-]','-',project.name) or 'application'
    archive=project.parent/(name+'-'+platform+'-x86_64.zip');pending=archive.with_suffix('.zip.new')
    try:
        with zipfile.ZipFile(pending,'w',compression=zipfile.ZIP_DEFLATED) as zipped:
            for p in sorted(project.rglob('*')):
                rel=p.relative_to(project)
                if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(project):continue
                if any(part in EXCLUDED or part.startswith('.env') for part in rel.parts):continue
                if p.suffix.lower() in PRIVATE_SUFFIXES or '.before-' in p.name:continue
                if p.suffix in ('.zip','.tar','.gz'):continue
                if rel.parts[0]=='dist' and rel not in packaged_binaries:continue
                zipped.write(p,arcname=name+'/'+str(rel))
            info={'platform':platform,'architecture':'x86_64','target':target_triple or 'native Linux','tests':tests,'binaries':outputs,'interface':interface,'ui_validation':'not performed by this command'}
            zipped.writestr(name+'/BUILD-INFO.json',json.dumps(info,ensure_ascii=False,indent=2)+'\n')
            if target_triple:
                zipped.writestr(name+'/README-WINDOWS.txt','Windows x86_64\n\n'+''.join('Launch dist\\windows-x86_64\\'+b['name']+'\n' for b in outputs)+'\nUnit tests ran on Linux and were also cross-compiled for Windows. No native Windows desktop or UI test is claimed by the builder.\nSource rebuild: cargo build --release --target x86_64-pc-windows-gnu\nThe source README may also describe the Linux version.\n')
        if pending.stat().st_size>20*1024*1024:raise ValueError('ZIP exceeds the 20 MiB export limit; remove unneeded assets')
        pending.replace(archive);archive.chmod(0o600)
    finally:pending.unlink(missing_ok=True)
    return {'success':True,'platform':platform,'architecture':'x86_64','archive':str(archive),'bytes':archive.stat().st_size,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'tests':tests,'binaries':outputs,'interface':interface,'ui_validation':'not performed by this command','next_step':'Export this ZIP with kchat_workspace action=export; report Linux tests, Windows test compilation, and any native Windows/UI checks separately.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',required=True);parser.add_argument('--static',action='store_true')
    parser.add_argument('--platform',choices=('linux','windows'),default='linux')
    parser.add_argument('--desktop',action='store_true',help='Require a native Windows GUI binary, not a web/console launcher')
    args=parser.parse_args()
    try:result=build(args.project,args.static,args.platform,args.desktop)
    except (ValueError,OSError,subprocess.TimeoutExpired,subprocess.CalledProcessError) as error:
        print(json.dumps({'success':False,'error':str(error)},ensure_ascii=False));sys.exit(1)
    print(json.dumps(result,ensure_ascii=False))
