"""LTX Atelier — interface loopback, inference isolated and offline."""
import os
os.environ.setdefault('GRADIO_ANALYTICS_ENABLED', 'False')
os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
os.environ.setdefault('GRADIO_TEMP_DIR', str(__import__('pathlib').Path(__file__).resolve().parent / 'tmp'))
os.environ.setdefault('HIP_VISIBLE_DEVICES', '0')
import json
import hashlib
import secrets
import signal
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
import gradio as gr
from huggingface_hub import HfApi, get_token, login, hf_hub_download
from huggingface_hub.errors import GatedRepoError, HfHubHTTPError
from core import ROOT, MODELS, OUTPUTS, REPO, FILES, RESOLUTIONS, missing_models, build_command
from persistent_engine import PersistentEngine

engine = PersistentEngine(ROOT)

for folder in (MODELS, OUTPUTS, ROOT / 'tmp'):
    folder.mkdir(exist_ok=True)
operation = threading.Lock()
process_lock = threading.Lock()
process = None
cancel_requested = threading.Event()
active_sequence_key = None

def valid_sequence_key(key):
    import re
    return isinstance(key,str) and re.fullmatch(r'[a-f0-9]{32}-(?:[0-9]|1[0-9])',key) is not None

def sequence_fingerprint(prompt,image,source,seed,anchor=None,continuity_anchor=False):
    def digest(path):
        if not path:return None
        h=hashlib.sha256()
        with open(path,'rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
        return h.hexdigest()
    values=[prompt,digest(image),digest(source),int(seed),1280,768,24]
    if anchor:values.extend(['anchor-v1',digest(anchor)])
    if continuity_anchor:values.append('previous-final-frame-v1')
    return hashlib.sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest()

def write_parameters(job,metadata):
    temporary=job/'parameters.json.tmp'
    temporary.write_text(json.dumps(metadata,ensure_ascii=False,indent=2));temporary.chmod(0o600)
    temporary.replace(job/'parameters.json')

def status():
    missing = missing_models()
    auth = 'Connexion HF enregistrée' if get_token() else 'Connexion HF nécessaire pour télécharger'
    return f"**{'Modèles prêts' if not missing else f'{len(missing)} composants à installer'}** · {auth}"

def connect(token):
    if not token.strip():
        return 'Saisis un token Hugging Face en lecture.', gr.update(value=''), status()
    try:
        login(token=token.strip(), add_to_git_credential=False)
        return 'Connexion enregistrée localement. Tu peux télécharger les modèles.', gr.update(value=''), status()
    except Exception:
        return 'Connexion refusée. Vérifie le token et ses droits de lecture.', gr.update(value=''), status()

def download():
    if not operation.acquire(blocking=False):
        yield 'Une opération est déjà en cours.', status()
        return
    try:
        yield 'Vérification de l’accès et de l’espace disque…', status()
        api = HfApi()
        info = api.model_info(REPO, files_metadata=True)
        sizes = {f.rfilename: f.size for f in info.siblings if f.rfilename in FILES.values()}
        import shutil
        needed = sum(sizes[n] for n in missing_models())
        if shutil.disk_usage(MODELS).free < needed + 5 * 1024**3:
            yield 'Espace disque insuffisant : prévoir environ 72 Go pour les modèles.', status()
            return
        for i, name in enumerate(FILES.values(), 1):
            yield f'Téléchargement {i}/{len(FILES)} : {name}\nLes téléchargements interrompus sont repris automatiquement.', status()
            hf_hub_download(REPO, name, local_dir=MODELS, revision=info.sha)
        sizes['_revision'] = info.sha
        (MODELS / 'manifest.json').write_text(json.dumps(sizes, indent=2))
        yield 'Installation terminée. Les générations peuvent fonctionner hors ligne.', status()
    except GatedRepoError:
        yield 'Accès restreint : connecte-toi ci-dessus et accepte les conditions sur https://huggingface.co/Lightricks/LTX-2.5 avec ce même compte.', status()
    except Exception as exc:
        # Never echo HTTP headers or token-bearing exception strings into the interface.
        yield f'Téléchargement interrompu ({type(exc).__name__}). Vérifie ta connexion et l’accès au modèle, puis relance.', status()
    finally:
        operation.release()

def history():
    files = sorted(OUTPUTS.glob('*/video.mp4'), reverse=True)
    return gr.update(choices=[(p.parent.name, str(p)) for p in files], value=str(files[0]) if files else None)

def show_history(path):
    if not path:
        return None, ''
    p = Path(path).resolve()
    if not p.is_relative_to(OUTPUTS) or p.name != 'video.mp4' or not p.is_file():
        raise gr.Error('Vidéo introuvable.')
    metadata = p.with_name('parameters.json')
    return str(p), metadata.read_text() if metadata.exists() else ''

def cancel():
    cancel_requested.set()
    with process_lock:
        if process is not None and process.poll() is None:
            if hasattr(process,'cancel'):process.cancel()
            else:os.killpg(process.pid, signal.SIGTERM)
            return 'Arrêt demandé. Les poids du modèle restent en mémoire.'
    return 'Aucune génération active. Le moteur reste prêt en mémoire.'

def generate(prompt, image, resolution, frames, fps, seed, strength, continuation_video=None, sequence_key=None,anchor_image=None,continuity_anchor=False):
    global process,active_sequence_key
    if not operation.acquire(blocking=False):
        raise gr.Error('Une opération est déjà en cours.')
    cancel_requested.clear()
    try:
        if missing_models():
            raise gr.Error('Installe les modèles dans l’onglet Installation avant de générer.')
        seed = secrets.randbelow(2**32) if int(seed) == -1 else int(seed)
        fingerprint=None
        if sequence_key:
            import re
            if not valid_sequence_key(sequence_key):raise ValueError('Invalid sequence key')
            fingerprint=sequence_fingerprint(prompt,image,continuation_video,seed,anchor_image,continuity_anchor)
            job=OUTPUTS/('kchat-sequence-'+sequence_key)
            if (job/'parameters.json').is_file():
                previous=json.loads((job/'parameters.json').read_text())
                if previous.get('request_fingerprint')!=fingerprint:raise ValueError('This segment key already belongs to different inputs')
                if previous.get('exit_code')==0 and (job/'video.mp4').is_file():
                    yield str(job/'video.mp4'),'Segment déjà terminé ; résultat récupéré sans nouvelle génération.',history()
                    return
        else:job = OUTPUTS / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3))
        job.mkdir(exist_ok=bool(sequence_key))
        with process_lock:active_sequence_key=sequence_key
        if image:
            from PIL import Image, ImageOps
            with Image.open(image) as im:
                ImageOps.exif_transpose(im).convert('RGB').save(job / 'image.png')
            image = str(job / 'image.png')
        output = job / 'video.mp4'
        raw_output=output
        if continuation_video:
            from continuation import prepare
            prepared=prepare(continuation_video,job)
            from continuation import metadata as video_metadata
            stream=next(s for s in video_metadata(prepared)['streams'] if s['codec_type']=='video')
            dimensions=(int(stream['width']),int(stream['height']))
            resolution=next(name for name,size in RESOLUTIONS.items() if size==dimensions)
            frames=193;fps=24;image=None
            raw_output=job/'retake-full.mp4'
        elif sequence_key:raw_output=job/'first-full.mp4'
        cmd, actual_prompt = build_command(prompt, image, resolution, frames, fps, seed, strength, raw_output)
        if continuation_video:cmd.extend(['--kchat-retake-source',str(prepared)])
        if continuity_anchor:
            if not continuation_video or not sequence_key or anchor_image:raise ValueError('A current-frame anchor requires a private continuation only')
            from continuation import last_frame
            current=job/'continuity-anchor.png';last_frame(continuation_video,current)
            cmd.extend(['--kchat-continuity-anchor',str(current)])
        if anchor_image:
            if not continuation_video or not sequence_key:raise ValueError('An anchor requires a private continuation job')
            from PIL import Image,ImageOps
            anchor=job/'anchor.png'
            with Image.open(anchor_image) as im:ImageOps.exif_transpose(im).convert('RGB').save(anchor)
            cmd.extend(['--kchat-anchor-image',str(anchor)])
        metadata = dict(prompt=actual_prompt, resolution=resolution, frames=int(frames), fps=int(fps), seed=seed,
                        strength=strength, image=image, model=REPO,
                        offload=cmd[cmd.index('--offload') + 1],
                        quantization=cmd[cmd.index('--quantization') + 1] if '--quantization' in cmd else 'none',
                        cpu_threads=os.environ.get('OMP_NUM_THREADS', 'default'),
                        persistent_engine=(os.environ.get('LTX_PERSISTENT_ENGINE', '0') == '1'
                                           and cmd[cmd.index('--offload') + 1] == 'cpu'))
        if continuation_video:metadata.update(mode='experimental_av_extension',context_frames=25,new_frames=168,new_seconds=7,source=str(continuation_video))
        if sequence_key:metadata.update(sequence_key=sequence_key,request_fingerprint=fingerprint,new_frames=168,new_seconds=7)
        if anchor_image:metadata.update(anchor_profile='original-image-v1',anchor_strength=.75)
        if continuity_anchor:metadata.update(anchor_profile='previous-final-frame-v1',anchor_strength=1.,anchor_frame_idx=25)
        write_parameters(job,metadata)
        env = os.environ.copy()
        env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
        env.pop('HF_TOKEN', None)
        env.pop('HUGGING_FACE_HUB_TOKEN', None)
        log = job / 'generation.log'
        started = time.monotonic()
        with log.open('w') as stream:
            with process_lock:
                if cancel_requested.is_set():
                    yield None, 'Génération annulée.', history()
                    return
                if metadata['persistent_engine']:
                    process = engine.start(cmd, log, env)
                else:
                    process = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
                child = process
            while child.poll() is None:
                if cancel_requested.is_set():
                    if hasattr(child,'cancel'):child.cancel()
                    else:
                        try:child.wait(timeout=5)
                        except subprocess.TimeoutExpired:os.killpg(child.pid, signal.SIGKILL)
                with log.open('rb') as reader:
                    reader.seek(max(0, log.stat().st_size - 10000))
                    tail = reader.read().decode(errors='replace')
                yield None, f'Calcul local · {int(time.monotonic()-started)} s · seed {seed}\n\n{tail}', gr.update()
                time.sleep(1)
            code = child.wait()
        if getattr(child, 'result', None) is not None:
            metadata['engine'] = child.result
        if continuation_video and code==0 and raw_output.is_file() and not cancel_requested.is_set():
            from continuation import trim_result
            trim_result(raw_output,output)
        elif sequence_key and code==0 and raw_output.is_file() and not cancel_requested.is_set():
            subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(raw_output),'-frames:v','168','-t','7','-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-ar','48000',str(output)],check=True,timeout=120)
        metadata['seconds'] = round(time.monotonic()-started, 3)
        metadata['exit_code'] = code
        write_parameters(job,metadata)
        if cancel_requested.is_set():
            yield None, 'Génération annulée. Les paramètres et le journal sont conservés.', history()
        elif code != 0 or not output.exists():
            detail = log.read_text(errors='replace')[-10000:]
            yield None, f'Échec du moteur (code {code}).\n{detail}', history()
        else:
            yield str(output), f'Vidéo terminée en {int(time.monotonic()-started)} s · seed {seed}\nEnregistrée dans {output}', history()
    finally:
        with process_lock:
            if process is not None and process.poll() is None:
                if hasattr(process,'cancel'):
                    process.cancel();process.wait(timeout=1800)
                else:
                    os.killpg(process.pid, signal.SIGKILL);process.wait()
            process = None
            active_sequence_key=None
        operation.release()

CSS = '''
.gradio-container {max-width: 1240px !important; margin:auto;}
#hero {padding:24px 0 12px;} #hero h1 {font-size:38px; letter-spacing:-1.5px;}
#hero p {color:#94a3b8;} footer {display:none !important;}
'''
with gr.Blocks(title='LTX Atelier · Local') as demo:
    gr.HTML('<div id="hero"><p>STUDIO VIDÉO LOCAL / LTX-2.5</p><h1>Donne du mouvement à tes idées.</h1><p>Un texte, une image, une scène. Tout le calcul reste sur ton ordinateur.</p></div>')
    state = gr.Markdown(status())
    with gr.Tab('Créer'):
        with gr.Row():
            with gr.Column(scale=5):
                prompt = gr.Textbox(label='Décris ta scène', placeholder='Un renard roux traverse une forêt brumeuse. La caméra le suit lentement, lumière douce du matin…', lines=5)
                image = gr.Image(label='Image de départ · facultatif', type='filepath', sources=['upload'], height=240)
                gr.Markdown('Texte seul, image seule ou les deux. Un prompt détaillé en anglais est généralement préférable. Sans texte, un mouvement doux est demandé automatiquement.')
                resolution = gr.Dropdown(list(RESOLUTIONS), value=next(iter(RESOLUTIONS)), label='Format')
                with gr.Row():
                    frames = gr.Dropdown([9, 17, 33, 49, 81, 121, 161, 169, 193, 241], value=81, label='Nombre d’images')
                    fps = gr.Dropdown([24, 25, 30], value=24, label='Images / seconde')
                gr.Markdown('81 images à 24 i/s ≈ 3,4 secondes. Commence petit pour vérifier le fonctionnement sur ta carte.')
                with gr.Accordion('Réglages avancés', open=False):
                    seed = gr.Number(value=-1, precision=0, label='Seed · -1 pour aléatoire')
                    strength = gr.Slider(0, 1, value=0.8, label='Fidélité à l’image de départ')
                    gr.Markdown('Modèle distilled, 8 étapes. Poids conservés en RAM et transférés par couches vers le GPU. Décodeur convolutionnel officiel, plus léger.')
                with gr.Row():
                    create = gr.Button('Générer la vidéo', variant='primary')
                    stop = gr.Button('Arrêter', variant='stop')
            with gr.Column(scale=6):
                video = gr.Video(label='Ta vidéo', interactive=False, height=440)
                logs = gr.Textbox(label='Activité du moteur', lines=10, max_lines=18, interactive=False)
    with gr.Tab('Prolonger · expérimental'):
        gr.Markdown('Prolonge une scène de 7 s en utilisant environ 1 s de vidéo et de son comme contexte. Test en 640 × 384, sans garantie de continuité parfaite de voix ou de musique. Le résultat contient uniquement les 7 nouvelles secondes ; assemble ensuite les tronçons avec FilmCraft.')
        extend_source=gr.File(label='Vidéo précédente',type='filepath',file_types=['.mp4','.mov'])
        extend_prompt=gr.Textbox(label='Scène à poursuivre',lines=3)
        extend_seed=gr.Number(value=-1,precision=0,label='Seed')
        extend_button=gr.Button('Prolonger de 7 secondes')
        extend_output=gr.Video(label='Nouveau tronçon',interactive=False)
        extend_logs=gr.Textbox(label='Activité',lines=8,interactive=False)
    with gr.Tab('Bibliothèque'):
        saved = gr.Dropdown(label='Vidéos enregistrées', choices=[])
        refresh = gr.Button('Actualiser')
        replay = gr.Video(label='Lecture', interactive=False)
        params = gr.Textbox(label='Paramètres de génération', lines=8, interactive=False)
    with gr.Tab('Installation'):
        gr.Markdown('### Connecter puis installer\nLes cinq composants officiels occupent environ **72 Go**. Internet sert uniquement à l’installation. Accepte d’abord les conditions sur [la page du modèle](https://huggingface.co/Lightricks/LTX-2.5). Le token doit disposer de l’accès en lecture à ce dépôt.\n\nLe token est enregistré par Hugging Face sur cet ordinateur. Il ne figure pas dans les paramètres des vidéos.')
        token = gr.Textbox(label='Token Hugging Face', type='password')
        login_button = gr.Button('Enregistrer la connexion locale')
        installation = gr.Textbox(label='Installation', interactive=False, lines=4)
        install = gr.Button('Télécharger / reprendre les modèles', variant='primary')
        check = gr.Button('Vérifier l’installation')
    create.click(generate, [prompt,image,resolution,frames,fps,seed,strength], [video,logs,saved], concurrency_limit=1, concurrency_id='engine')
    def extend_video(text,source,seed):
        if not source:raise gr.Error('Ajoute la vidéo à prolonger.')
        yield from generate(text,None,'Paysage · 640 × 384',193,24,seed,0.8,continuation_video=source)
    extend_button.click(extend_video,[extend_prompt,extend_source,extend_seed],[extend_output,extend_logs,saved],concurrency_limit=1,concurrency_id='engine')
    # Stable, loopback-only segment API for durable account jobs. Keys are
    # generated by KChat, never by the language model or by media contents.
    def sequence_segment(text,initial_image,previous_video,seed,key):
        if initial_image and previous_video:raise gr.Error('Choose an initial image OR a previous segment.')
        yield from generate(text,initial_image,'HD · 1280 × 768',193 if previous_video else 169,24,seed,.8,continuation_video=previous_video,sequence_key=key)
    def cancel_sequence(key):
        with process_lock:
            if active_sequence_key!=key:return 'Ce segment n’est pas le calcul actif.'
            cancel_requested.set()
            if process is not None and process.poll() is None:
                if hasattr(process,'cancel'):process.cancel()
                else:os.killpg(process.pid,signal.SIGTERM)
        return 'Arrêt du segment demandé.'
    with gr.Row(visible=False):
        sequence_text=gr.Textbox();sequence_image=gr.File(type='filepath');sequence_previous=gr.File(type='filepath');sequence_seed=gr.Number(precision=0);sequence_id=gr.Textbox()
        sequence_button=gr.Button();sequence_cancel=gr.Button();sequence_result=gr.Video();sequence_log=gr.Textbox()
    sequence_button.click(sequence_segment,[sequence_text,sequence_image,sequence_previous,sequence_seed,sequence_id],[sequence_result,sequence_log,saved],concurrency_limit=1,concurrency_id='engine',api_name='sequence_segment')
    def sequence_segment_continuous(text,initial_image,previous_video,seed,key):
        if initial_image or not previous_video:raise gr.Error('A canonical predecessor is required for continuation.')
        yield from generate(text,None,'HD · 1280 × 768',193,24,seed,.8,continuation_video=previous_video,sequence_key=key,continuity_anchor=True)
    with gr.Row(visible=False):continuous_button=gr.Button()
    continuous_button.click(sequence_segment_continuous,[sequence_text,sequence_image,sequence_previous,sequence_seed,sequence_id],[sequence_result,sequence_log,saved],concurrency_limit=1,concurrency_id='engine',api_name='sequence_segment_continuous')
    def sequence_segment_anchored(text,initial_image,previous_video,seed,key,anchor):
        if not previous_video or not anchor:raise gr.Error('A continuation and its original reference are required.')
        if initial_image:raise gr.Error('Use the anchor field for the original image.')
        yield from generate(text,None,'HD · 1280 × 768',193,24,seed,.8,continuation_video=previous_video,sequence_key=key,anchor_image=anchor)
    with gr.Row(visible=False):
        sequence_anchor=gr.File(type='filepath');anchored_button=gr.Button()
    anchored_button.click(sequence_segment_anchored,[sequence_text,sequence_image,sequence_previous,sequence_seed,sequence_id,sequence_anchor],[sequence_result,sequence_log,saved],concurrency_limit=1,concurrency_id='engine',api_name='sequence_segment_anchored')
    sequence_cancel.click(cancel_sequence,[sequence_id],sequence_log,queue=False,api_name='cancel_sequence')
    stop.click(cancel, outputs=logs, queue=False)
    login_button.click(connect, token, [installation,token,state], queue=False)
    install.click(download, outputs=[installation,state], concurrency_limit=1, concurrency_id='engine')
    check.click(status, outputs=state)
    refresh.click(history, outputs=saved)
    saved.change(show_history, saved, [replay,params])
    demo.load(history, outputs=saved)

if __name__ == '__main__':
    demo.queue(max_size=4).launch(server_name='127.0.0.1', server_port=int(os.environ.get('LTX_PORT', '7860')), share=False,
        allowed_paths=[str(OUTPUTS)], css=CSS, theme=gr.themes.Soft(primary_hue='teal', neutral_hue='slate', font=[gr.themes.Font('Arial')], font_mono=[gr.themes.Font('monospace')]),
        inbrowser=False)
