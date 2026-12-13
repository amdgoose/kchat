import contextlib
import json
import os
import shutil
import sys
import subprocess
import tempfile
import uuid
from pathlib import Path

sys.path.append('/home/arnaud/HERMES/tools/kchat')
import video_sound

# Hermes can inject its Python 3.14 packages into this LTX Python interpreter.
# Re-exec with LTX's own environment before importing binary dependencies.
if __name__ == '__main__' and any(key in os.environ for key in ('PYTHONPATH', 'PYTHONHOME')):
    environment = dict(os.environ)
    for key in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT'):
        environment.pop(key, None)
    os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]], environment)


def prepare_reference(source, destination):
    """Keep the complete source image in LTX's fixed landscape canvas.

    LTX fills its canvas by cropping. Padding first and cropping the exported
    video back to the fitted image preserves portrait heads and image edges.
    """
    from PIL import Image, ImageOps

    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        scale = min(1280 / image.width, 768 / image.height)
        width = max(2, int(image.width * scale) // 2 * 2)
        height = max(2, int(image.height * scale) // 2 * 2)
        fitted = image.resize((width, height), Image.Resampling.LANCZOS)
        x = (1280 - width) // 4 * 2
        y = (768 - height) // 4 * 2
        canvas = Image.new('RGB', (1280, 768), image.getpixel((0, 0)))
        canvas.paste(fitted, (x, y))
        canvas.save(destination, format='PNG')
    return x, y, width, height


def export_video(source, target, crop, audio_mode='speech'):
    if crop and crop != (0, 0, 1280, 768):
        x, y, width, height = crop
        audio = ['-an'] if audio_mode == 'silent' else ['-map', '0:a?', '-c:a', 'copy']
        subprocess.run(
            [
                'ffmpeg',
                '-y',
                '-v',
                'error',
                '-i',
                str(source),
                '-map',
                '0:v:0',
                *audio,
                '-vf',
                f'crop={width}:{height}:{x}:{y}',
                '-c:v',
                'libx264',
                '-threads',
                '4',
                '-preset',
                'fast',
                '-crf',
                '18',
                '-pix_fmt',
                'yuv420p',
                '-movflags',
                '+faststart',
                str(target),
            ],
            check=True,
            timeout=180,
        )
    elif audio_mode == 'silent':
        subprocess.run(
            [
                'ffmpeg',
                '-y',
                '-v',
                'error',
                '-i',
                str(source),
                '-map',
                '0:v:0',
                '-c:v',
                'copy',
                '-an',
                '-movflags',
                '+faststart',
                str(target),
            ],
            check=True,
            timeout=180,
        )
    else:
        shutil.copy2(source, target)


def prepare_prompt(args):
    audio_mode = video_sound.mode(args.get('human_request', args['prompt']), args.get('previous_requests', ()))
    visual = args['prompt']
    if audio_mode == 'speech' and args.get('dialogue_text'):
        import video_dialogue

        language = args.get('dialogue_language', 'fr')
        line = video_dialogue.validate(args['dialogue_text'], language)
        visual = video_dialogue.continuation_prompt(visual, line, language)
    return video_sound.prompt(visual, audio_mode), audio_mode


def main():
    from gradio_client import Client, handle_file

    args = json.load(sys.stdin)
    args['prompt'], audio_mode = prepare_prompt(args)
    crop = None
    with tempfile.TemporaryDirectory(prefix='kchat-video-reference-') as temporary:
        source = args.get('image')
        if source:
            prepared = Path(temporary) / 'reference.png'
            crop = prepare_reference(source, prepared)
            source = str(prepared)
        with contextlib.redirect_stdout(sys.stderr):
            client = Client('http://127.0.0.1:7862', verbose=False)
            image = handle_file(source) if source else None
            result = client.predict(args['prompt'], image, 'HD · 1280 × 768', 161, 24, -1, 0.8, api_name='/generate')
    video = result[0]
    if isinstance(video, dict):
        video = video.get('video') or video.get('path')
    if isinstance(video, dict):
        video = video.get('path')
    if not video or not Path(video).is_file():
        raise RuntimeError(str(result[1])[-1600:])
    output = Path('/home/arnaud/HERMES/.hermes-web/generated-videos')
    output.mkdir(exist_ok=True)
    target = output / ('ltx-' + uuid.uuid4().hex + '.mp4')
    try:
        export_video(video, target, crop, audio_mode)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    width, height = crop[2:] if crop else (1280, 768)
    print(
        json.dumps(
            {
                'success': True,
                'file_path': str(target),
                'media_tag': 'MEDIA:' + str(target),
                'width': width,
                'height': height,
                'frames': 161,
                'fps': 24,
                'audio_mode': audio_mode,
                'instruction': 'Deliver MEDIA tag on its own line. Do not expose server filenames.',
            }
        )
    )


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import logging

        logging.basicConfig(filename='/home/arnaud/HERMES/logs/kchat-video-client.log', level=logging.ERROR)
        logging.exception('Video client failed')
        raise
