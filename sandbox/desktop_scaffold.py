"""Create an editable Rust Windows desktop project, never a local web server."""
import argparse,json,re,shutil
from pathlib import Path

def scaffold(project,template='counter'):
    project=Path(project).resolve()
    if not project.is_relative_to(Path('/workspace')) or project==Path('/workspace'):
        raise ValueError('Project must be a subdirectory of /workspace')
    if project.exists():raise ValueError('Project already exists; patch it rather than overwrite it')
    if template not in ('counter','minesweeper','canvas','tetris'):raise ValueError('Unknown template')
    name=re.sub('[^a-z0-9_-]','-',project.name.lower())
    if not name or not name[0].isalpha():raise ValueError('Project name must start with a letter')
    sources=Path(__file__).with_name('desktop-templates')
    backend='native_canvas.rs' if template in ('canvas','tetris') else 'native.rs'
    description=("Base dessin/animation : fleches pour deplacer le carre, P pour pause, R pour reset. Adapte src/main.rs avec CanvasApplication (title, key, tick, draw). tick est appele toutes les 40 ms ; Canvas.rect et Canvas.text dessinent dans une image tamponnee. Le clavier utilise les codes virtuels Windows. Le modele de jeu reste independant de la plateforme." if template=='canvas' else "Modele Demineur : grille 9x9, dix mines, premier clic sur, mode drapeau via le bouton Mode, nouvelle partie via Nouv. Le compteur est une base de boutons a adapter.")
    if template=='tetris':description='Tetris complet natif : grille 10x20, sept pieces, rotations, collisions, chute, effacement de lignes, score/niveau, apercu et ombre, pause et nouvelle partie ; 14 tests metier. Fleches gauche/droite : deplacer ; bas : descendre ; haut/X : tourner ; Espace : chute instantanee ; P : pause ; R : nouvelle partie. Conserver le moteur et le backend existants ; adapter seulement les fonctions demandees. Meilleur score en memoire pendant cette execution, sans sauvegarde disque.'
    project.mkdir(parents=True,mode=0o700)
    try:
        (project/'src').mkdir()
        shutil.copyfile(sources/backend,project/'src'/backend)
        if template=='tetris':shutil.copyfile(sources/'tetris_engine.rs',project/'src/engine.rs')
        shutil.copyfile(sources/(template+'.rs'),project/'src/main.rs')
        (project/'Cargo.toml').write_text('[package]\nname="'+name+'"\nversion="0.1.0"\nedition="2021"\n\n[profile.release]\nstrip=true\nopt-level="s"\nlto=true\n',encoding='utf-8')
        (project/'README.md').write_text('# '+name+'\n\nApplication desktop native Windows x86_64 en Rust. Fenêtre et boutons Win32 ; aucun navigateur, serveur HTTP ni accès réseau.\n\nLancer dist/windows-x86_64/'+name+'.exe sur Windows. Le modèle Démineur propose une grille 9×9, dix mines, premier clic sûr, mode drapeau et nouvelle partie. Le modèle compteur est une base à adapter.\n\nSources modifiables : src/main.rs (logique métier et tests), src/native.rs (fenêtre et contrôles). Windows uniquement pour cette interface : sous Linux, les tests métier fonctionnent mais le lancement explique la cible requise. Une interface Ubuntu nécessite un autre backend natif.\n\nBuild : python /opt/application_build.py --project '+str(project)+' --platform windows --desktop\nRebuild avec Rust/MinGW : cargo build --release --target x86_64-pc-windows-gnu\n\nLa compilation et les tests métier ne constituent pas un test visuel Windows.\n',encoding='utf-8')
        (project/'desktop.json').write_text(json.dumps({'kind':'native-desktop','backend':'win32','platforms':['windows'],'template':template},indent=2)+'\n')
        if template in ('canvas','tetris'):
            p=project/'README.md';text=p.read_text();start=text.index('Le modèle Démineur');end=text.index('\n\nSources modifiables',start);text=text[:start]+description+text[end:];p.write_text(text.replace('src/native.rs', 'src/'+backend).replace('Fenêtre et boutons Win32','Fenêtre et dessin natif Win32'),encoding='utf-8')
    except BaseException:
        # Only files created by this invocation, never an existing user project.
        shutil.rmtree(project)
        raise
    return {'success':True,'project':str(project),'template':template,'interface':'native Win32 window','backend':'src/'+backend,'guide':description,'next_step':'Adapt src/main.rs to the request; preserve the native backend, add pure model tests and correct README, then python /opt/application_build.py --project '+str(project)+' --platform windows --desktop; export the returned ZIP with action=export,path=archive.'}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True);p.add_argument('--template',choices=['counter','minesweeper','canvas','tetris'],default='counter');a=p.parse_args()
    try:print(json.dumps(scaffold(a.project,a.template),ensure_ascii=False))
    except (OSError,ValueError) as e:print(json.dumps({'success':False,'error':str(e)}));raise SystemExit(1)
