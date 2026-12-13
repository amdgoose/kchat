"""Restartable HD generation client. Model inference stays in the serialized LTX API."""

import contextlib, hashlib, json, os, re, shutil, sys, time
import video_dialogue
import video_requests
import video_sound
import subprocess
from pathlib import Path

STUDIO = Path('/home/arnaud/Arnaud/AI/ltx25-studio')


def continuity_profile(args, dialogue):
    """A timed original-image keyframe is suitable only for a static portrait.

    Moving shots use the previous AV tail and its actual final frame at the
    generation boundary. Forcing the original full frame as an ending keyframe
    also forces its old pose and camera scale.
    Saved manifests always retain their admitted profile on resume.
    """
    if not dialogue:
        return 'native-av-v1'
    text = ' '.join([args.get('prompt', ''), *(args.get('segment_prompts') or [])]).lower()
    motion = r'\b(?:(?:camera|caméra)\s+(?:(?:slowly|smoothly|gently|gradually|lentement)\s+){0,2}(?:zooms?|pans?|tilts?|moves?|tracks?|dollies|orbits?)|zoom(?:ing)?\s+(?:in|out|avant|arrière)|(?:slow|smooth|progressive|lent)\s+zoom|tracking\s+shot|dolly\s+(?:in|out|shot)|camera\s+movement|travelling|walk(?:s|ing)?|run(?:s|ning)?|danc(?:es|ing)|turns?\s+around|stands?\s+up|sits?\s+down)\b'
    for match in re.finditer(motion, text):
        before = text[max(0, match.start() - 40) : match.start()]
        if not re.search(
            r'\b(?:no|not|without|never|sans|aucun|aucune|pas\s+de)\s*(?:(?:any|a|an|the|de|du|le|la|un|une|camera)\s+)?$',
            before,
        ):
            return 'previous-final-frame-v1'
    static = r'\b(?:head\s+and\s+shoulders|head[- ]and[- ]shoulders|portrait|headshot|frontal\s+close[- ]?up|face\s+close[- ]?up|tête\s+et\s+épaules)\b'
    return 'original-image-v1' if re.search(static, text) else 'previous-final-frame-v1'


def atomic(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False))
    temp.chmod(0o600)
    temp.replace(path)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def video_path(result):
    value = result[0]
    while isinstance(value, dict):
        value = value.get('video') or value.get('path')
    if not value or not Path(value).is_file():
        raise RuntimeError('LTX did not return a completed video')
    return Path(value)


def probe(path):
    import subprocess

    return json.loads(
        subprocess.check_output(
            ['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)], text=True, timeout=20
        )
    )


def validate(path, frames):
    info = probe(path)
    v = next(s for s in info['streams'] if s['codec_type'] == 'video')
    a = next((s for s in info['streams'] if s['codec_type'] == 'audio'), None)
    if (
        int(v['nb_frames']) != frames
        or v['avg_frame_rate'] != '24/1'
        or (int(v['width']), int(v['height'])) != (1280, 768)
    ):
        raise ValueError('LTX changed the requested HD format or frame count')
    if a and abs(float(a.get('start_time', 0)) - float(v.get('start_time', 0))) > 1 / 24:
        raise ValueError('LTX audio/video timestamps differ')


def copy(source, target):
    temp = target.with_suffix('.part')
    shutil.copyfile(source, temp)
    temp.chmod(0o600)
    temp.replace(target)


def make_anchor(video, target):
    from PIL import Image, ImageFilter, ImageStat

    candidates = []
    for i, seconds in enumerate((0.75, 3.5, 5.5)):
        image = target.with_name(f'anchor-candidate-{i}.png')
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-y', '-ss', str(seconds), '-i', str(video), '-frames:v', '1', str(image)],
            check=True,
            capture_output=True,
            timeout=30,
        )
        with Image.open(image) as im:
            quality = ImageStat.Stat(im.convert('L').filter(ImageFilter.FIND_EDGES)).var[0]
        candidates.append((quality, image))
    copy(max(candidates, key=lambda x: x[0])[1], target)
    for _, image in candidates:
        image.unlink()


def prompts(base, count, supplied):
    if supplied:
        if (
            not isinstance(supplied, list)
            or len(supplied) != count
            or any(not isinstance(x, str) or not 3 <= len(x) <= 8000 for x in supplied)
        ):
            raise ValueError('Provide one segment prompt per seven seconds')
        result = supplied
    else:
        visual = re.sub(r'"[^"\n]*"|«[^»]*»', '', base)
        result = [base] + [
            visual + ' Continue the ongoing actions and sound naturally. Do not restart completed actions.'
            for _ in range(count - 1)
        ]
    return [
        text
        + ' Continuous single shot. Preserve the same subjects, setting, framing, light and ongoing sound. No cut or abrupt audio restart.'
        for text in result
    ]


def dialogue_scene(args, message, index, profile):
    if index and profile == 'previous-final-frame-v1' and not args.get('segment_prompts'):
        # Re-describing the opening setup can make Retake establish that shot
        # again. The AV tail and current-frame keyframe already describe it.
        return (
            'Continue the exact ongoing scene shown in the supplied video. '
            'Keep its current camera distance, viewing angle and trajectory, '
            'and the same person, clothing, objects and background. '
            'The opening setup is complete. Do not re-establish it or zoom out '
            'to show objects that have already left the frame. '
            'Continue the ongoing gesture and sound naturally. Continuous single shot.'
        )
    scene = message if args['prompt'] in message else args['prompt'] + ' ' + message
    return re.sub(r'"[^"\n]*"|«[^»]*»', '', scene)


def main():
    from gradio_client import Client, handle_file

    sys.path.insert(0, '/home/arnaud/HERMES/tools/site-chat')
    from video_client import prepare_reference

    args = json.load(sys.stdin)
    folder = Path(args['directory']).resolve()
    job = args['job']
    if (
        not re.fullmatch(r'[a-f0-9]{32}', job)
        or folder.name != job
        or not video_requests.valid_duration(args['duration'], long=True)
    ):
        raise ValueError('Invalid video job')
    count = args['duration'] // 7
    messages = prompts(args['prompt'], count, args.get('segment_prompts'))
    dialogue = args.get('dialogue_text', '')
    parts = None
    if dialogue:
        video_dialogue.validate(dialogue, args['dialogue_language'])
    if args.get('audio_required', True) and not dialogue:
        messages = [video_sound.prompt(text, 'ambient') for text in messages]
    manifest_path = folder / 'manifest.json'
    state = (
        json.loads(manifest_path.read_text())
        if manifest_path.exists()
        else {
            'segments': [],
            'crop': None,
            'continuity_profile': continuity_profile(args, dialogue),
            'continuity_policy': 'camera-aware-v2',
        }
    )
    if dialogue:
        plan = video_dialogue.admitted_plan(
            dialogue, args['dialogue_language'], count, args.get('segment_prompts'), state.get('dialogue_plan')
        )
        state['dialogue_plan'] = plan
        parts = plan['parts']
    if 'prompts' not in state:
        # Keep the exact admitted plan across later code updates and retries.
        for i in range(count):
            saved = STUDIO / 'outputs' / f'kchat-sequence-{job}-{i}' / 'parameters.json'
            if saved.is_file():
                messages[i] = json.loads(saved.read_text())['prompt']
        state['prompts'] = messages
    messages = state['prompts']
    if len(messages) != count or any(not isinstance(text, str) for text in messages):
        raise ValueError('Invalid saved video plan')

    def progress(stage, index, **extra):
        atomic(
            folder / 'progress.json',
            {'stage': stage, 'completed': index, 'segments': count, 'updated': time.time(), **extra},
        )

    def check_audio(path, index):
        import video_audio

        # A silent generated passage is still viewable. Preserve and deliver it;
        # final technical inspection adds a warning, never an invisible result.
        video_audio.validate(path, 7, False)

    image = None
    if args.get('image'):
        prepared = folder / 'reference.png'
        state['crop'] = prepare_reference(args['image'], prepared)
        image = prepared
    atomic(manifest_path, state)
    with contextlib.redirect_stdout(sys.stderr):
        client = Client('http://127.0.0.1:7862', verbose=False)
    for i in range(count):
        if (folder / 'cancel').exists():
            for number in range(count):
                with contextlib.suppress(Exception):
                    client.predict(job + '-' + str(number), api_name='/cancel_sequence')
            raise InterruptedError('Cancelled')
        if i < len(state['segments']):
            saved = state['segments'][i]
            if all(
                (folder / saved[k]).is_file() and digest(folder / saved[k]) == saved[k + '_sha256']
                for k in ['canonical', 'media']
            ):
                validate(folder / saved['canonical'], 168)
                check_audio(folder / saved['canonical'], i)
                continue
            state['segments'] = state['segments'][:i]
        progress('generating', i)
        key = job + '-' + str(i)
        anchor = None
        if i and state.get('continuity_profile') == 'original-image-v1':
            anchor = folder / 'anchor.png'
            if not state.get('anchor_sha256'):
                if image:
                    copy(image, anchor)
                else:
                    make_anchor(folder / state['segments'][0]['canonical'], anchor)
                state.update(anchor=anchor.name, anchor_sha256=digest(anchor))
                atomic(manifest_path, state)
            if not anchor.is_file() or digest(anchor) != state['anchor_sha256']:
                raise ValueError('Original video reference changed')
        if dialogue:
            saved_prompts = state.setdefault('dialogue_prompts', {})
            if str(i) not in saved_prompts:
                context = None
                if i:
                    report = folder / f'context-{i}.json'
                    env = {
                        k: v
                        for k, v in os.environ.items()
                        if k not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT')
                    }
                    env.update(
                        HIP_VISIBLE_DEVICES='', CUDA_VISIBLE_DEVICES='', OMP_NUM_THREADS='4', MKL_NUM_THREADS='4'
                    )
                    spec = {
                        'audio': str(folder / state['segments'][i - 1]['canonical']),
                        'language': args['dialogue_language'],
                        'report': str(report),
                        'transcribe_only': True,
                    }
                    try:
                        result = subprocess.run(
                            [
                                '/home/arnaud/HERMES/.venv/bin/python',
                                str(Path(__file__).with_name('dialogue_check.py')),
                            ],
                            input=json.dumps(spec),
                            text=True,
                            capture_output=True,
                            timeout=90,
                            env=env,
                        )
                        if result.returncode:
                            raise ValueError('Speech context unavailable')
                        words = [
                            w
                            for s in json.loads(report.read_text())['speech']
                            for w in s['words']
                            if w['end'] > 7 - 25 / 24
                        ]
                        context = ' '.join(w['word'].strip() for w in words)
                    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
                        context = ' '.join(parts[i - 1].split()[-6:])
                visual = dialogue_scene(args, messages[i], i, state.get('continuity_profile'))
                saved_prompts[str(i)] = video_dialogue.continuation_prompt(
                    visual, parts[i], args['dialogue_language'], context
                )
                existing = STUDIO / 'outputs' / ('kchat-sequence-' + key) / 'parameters.json'
                if existing.is_file():
                    saved_prompts[str(i)] = json.loads(existing.read_text())['prompt']
                atomic(manifest_path, state)
            messages[i] = saved_prompts[str(i)]
        initial = handle_file(str(image)) if image and i == 0 else None
        previous = handle_file(str(folder / state['segments'][i - 1]['canonical'])) if i else None
        endpoint = (
            '/sequence_segment_anchored'
            if anchor
            else '/sequence_segment_continuous'
            if i and state.get('continuity_profile') == 'previous-final-frame-v1'
            else '/sequence_segment'
        )
        with contextlib.redirect_stdout(sys.stderr):
            request = client.submit(
                messages[i],
                initial,
                previous,
                (args['seed'] + i) % (2**32),
                key,
                *([handle_file(str(anchor))] if anchor else []),
                api_name=endpoint,
            )
        while not request.done():
            if (folder / 'cancel').exists():
                with contextlib.suppress(Exception):
                    client.predict(key, api_name='/cancel_sequence')
                with contextlib.suppress(Exception):
                    request.cancel()
                raise InterruptedError('Cancelled')
            progress('generating', i)
            time.sleep(1)
        result = request.result()
        canonical = folder / f'segment-{i}.mp4'
        copy(video_path(result), canonical)
        validate(canonical, 168)
        check_audio(canonical, i)
        if (folder / 'cancel').exists():
            raise InterruptedError('Cancelled')
        raw = STUDIO / 'outputs' / ('kchat-sequence-' + key) / ('retake-full.mp4' if i else 'first-full.mp4')
        media = folder / f'media-{i}.mp4'
        copy(raw, media)
        validate(media, 193 if i else 169)
        state['segments'].append(
            {
                'canonical': canonical.name,
                'canonical_sha256': digest(canonical),
                'media': media.name,
                'media_sha256': digest(media),
                'source_in_frames': 25 if i else 0,
            }
        )
        atomic(manifest_path, state)
        progress('generating', i + 1)
    progress('generated', count)
    print(json.dumps({'success': True, 'segments': count, 'crop': state['crop']}))


if __name__ == '__main__':
    # Keep Hermes' managed Python packages out of the LTX 3.12 environment.
    if any(key in os.environ for key in ['PYTHONPATH', 'PYTHONHOME']):
        env = dict(os.environ)
        for key in ['PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT']:
            env.pop(key, None)
        os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve())], env)
    try:
        main()
    except InterruptedError:
        raise SystemExit(3)
