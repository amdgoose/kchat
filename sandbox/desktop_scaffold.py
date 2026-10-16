"""Create an editable Rust Windows desktop project, never a local web server."""
import argparse,json,re,shutil
from pathlib import Path

def scaffold(project,template='counter'):
    project=Path(project).resolve()
    if not project.is_relative_to(Path('/workspace')) or project==Path('/workspace'):
        raise ValueError('Project must be a subdirectory of /workspace')
    if project.exists():raise ValueError('Project already exists; patch it rather than overwrite it')
    if template not in ('counter','minesweeper'):raise ValueError('Unknown template')
    name=re.sub('[^a-z0-9_-]','-',project.name.lower())
    if not name or not name[0].isalpha():raise ValueError('Project name must start with a letter')
    sources=Path(__file__).with_name('desktop-templates')
    project.mkdir(parents=True,mode=0o700)
    try:
        (project/'src').mkdir()
        for filename in ('native.rs',):shutil.copyfile(sources/filename,project/'src'/filename)
        shutil.copyfile(sources/(template+'.rs'),project/'src/main.rs')
        (project/'Cargo.toml').write_text('[package]\nname="'+name+'"\nversion="0.1.0"\nedition="2021"\n\n[profile.release]\nstrip=true\nopt-level="s"\nlto=true\n',encoding='utf-8')
        (project/'README.md').write_text('# '+name+'\n\nApplication desktop native Windows x86_64 en Rust. Fenêtre et boutons Win32 ; aucun navigateur, serveur HTTP ni accès réseau.\n\nLancer dist/windows-x86_64/'+name+'.exe sur Windows. Le modèle Démineur propose une grille 9×9, dix mines, premier clic sûr, mode drapeau et nouvelle partie. Le modèle compteur est une base à adapter.\n\nSources modifiables : src/main.rs (logique métier et tests), src/native.rs (fenêtre et contrôles). Windows uniquement pour cette interface : sous Linux, les tests métier fonctionnent mais le lancement explique la cible requise. Une interface Ubuntu nécessite un autre backend natif.\n\nBuild : python /opt/application_build.py --project '+str(project)+' --platform windows --desktop\nRebuild avec Rust/MinGW : cargo build --release --target x86_64-pc-windows-gnu\n\nLa compilation et les tests métier ne constituent pas un test visuel Windows.\n',encoding='utf-8')
        (project/'desktop.json').write_text(json.dumps({'kind':'native-desktop','backend':'win32','platforms':['windows'],'template':template},indent=2)+'\n')
    except BaseException:
        # Only files created by this invocation, never an existing user project.
        shutil.rmtree(project)
        raise
    return {'success':True,'project':str(project),'template':template,'interface':'native Win32 window','next_step':'Adapt src/main.rs to the request, then python /opt/application_build.py --project '+str(project)+' --platform windows --desktop; export the returned ZIP.'}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True);p.add_argument('--template',choices=['counter','minesweeper'],default='counter');a=p.parse_args()
    try:print(json.dumps(scaffold(a.project,a.template),ensure_ascii=False))
    except (OSError,ValueError) as e:print(json.dumps({'success':False,'error':str(e)}));raise SystemExit(1)
