"""Validate actual media/document outputs, not just a successful HTTP response."""

import hashlib, importlib.util, json, re, subprocess
from pathlib import Path
import numpy as np
from PIL import Image
from common import require

LINE = "I love AMD! It's better than Nvidia!"


def craft(cfg, native):
    """Check every installed app through the same private broker used by KChat."""
    import httpx

    prefix = cfg['app'].parent / 'craft-pilot'
    manifest = prefix / 'apps-manifest.json'
    if not manifest.exists():
        return {'status': 'NOT_CONFIGURED'}
    apps = json.loads(manifest.read_text())['apps']
    schemas = json.loads((prefix / 'tool-schemas.json').read_text())
    key = (cfg['data'] / 'tools-bridge.key').read_text().strip()
    checked = []
    with httpx.Client(
        base_url='http://127.0.0.1:9121', headers={'X-KChat-Tools': key}, timeout=150, trust_env=False
    ) as client:

        def invoke(action, **args):
            response = client.post('/hermes/call', json={'native': native, 'action': action, **args})
            response.raise_for_status()
            value = response.json()
            require(
                not value.get('error')
                and value.get('success') is not False
                and not value.get('is_error')
                and not value.get('isError'),
                'Craft private broker failed: ' + str(value)[:300],
            )
            return value

        catalog = invoke('search', query='craft')
        tools = [t for t in catalog['tools'] if t['name'].startswith('mcp__kchat_craft__')]
        require(len(tools) == 4 and all(t.get('available') for t in tools), 'Craft gateway is not available')
        listed = invoke('call', name='mcp__kchat_craft__craft_list_apps', args={})
        text = json.dumps(listed)
        require(all(app['id'] in text for app in apps), 'Private Craft registry is missing installed applications')
        for app in apps:
            tool = next(
                t['name']
                for t in schemas[app['id']]['tools']
                if not t['name'].startswith('ui_') and 'screenshot' not in t['name']
            )
            description = invoke(
                'call', name='mcp__kchat_craft__craft_describe_tool', args={'app': app['id'], 'tool': tool}
            )
            require('inputSchema' in json.dumps(description), 'Craft app did not answer tool discovery: ' + app['id'])
            checked.append(app['id'])
    return {'status': 'PASS', 'gateway_tools': 4, 'apps': checked, 'servers_checked': len(checked), 'mutations': 0}


def words(text):
    return re.sub(r'[^a-z]', '', text.casefold())


def probe(path):
    return json.loads(
        subprocess.check_output(
            ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], text=True, timeout=30
        )
    )


def audio_hash(path):
    return subprocess.check_output(
        ['ffmpeg', '-v', 'error', '-i', str(path), '-map', '0:a:0', '-f', 'hash', '-hash', 'sha256', '-'],
        text=True,
        timeout=30,
    ).strip()


def media(cfg, root, portrait, video):
    info = probe(video['path'])
    v = next(s for s in info['streams'] if s['codec_type'] == 'video')
    audio = next(s for s in info['streams'] if s['codec_type'] == 'audio')
    require(
        int(v['nb_frames']) == cfg['frames'] and v['avg_frame_rate'] == str(cfg['fps']) + '/1',
        'Unexpected frame count/FPS',
    )
    require(float(v['start_time']) == float(audio['start_time']) == 0, 'Audio/video start times differ')
    spec = importlib.util.spec_from_file_location('video_client', cfg['app'].parent / 'site-chat/video_client.py')
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    expected = root / 'expected-reference.png'
    crop = client.prepare_reference(portrait['path'], expected)
    require((v['width'], v['height']) == crop[2:], 'Reference framing changed')
    with Image.open(expected) as image:
        pixels = np.asarray(image.convert('RGB'), dtype=float)
    matches = []
    for path in (cfg['studio'] / 'outputs').glob('*/parameters.json'):
        if path.stat().st_mtime < video['started']:
            continue
        params = json.loads(path.read_text())
        if not params.get('image'):
            continue
        with Image.open(params['image']) as image:
            actual = np.asarray(image.convert('RGB'), dtype=float)
        if actual.shape != pixels.shape:
            continue
        diff = actual - pixels
        mae = float(np.abs(diff).mean())
        psnr = float(10 * np.log10(255**2 / max(float((diff**2).mean()), 1e-20)))
        if mae < 3 and psnr > 32:
            matches.append((path, params, psnr))
    require(len(matches) == 1, 'The video did not use the generated portrait as its reference')
    path, params, psnr = matches[0]
    require(params.get('exit_code') == 0, 'Video engine reported failure')
    require(audio_hash(path.with_name('video.mp4')) == audio_hash(video['path']), 'Video export changed the audio')
    wav = root / 'dialogue.wav'
    subprocess.run(
        ['ffmpeg', '-y', '-v', 'error', '-i', video['path'], '-vn', '-ar', '16000', '-ac', '1', str(wav)],
        check=True,
        timeout=30,
    )
    from faster_whisper import WhisperModel

    model = WhisperModel(
        'small', device='cpu', compute_type='int8', cpu_threads=4, num_workers=1, local_files_only=True
    )
    segments, _ = model.transcribe(str(wav), language='en', beam_size=5, vad_filter=False)
    transcript = ' '.join(s.text.strip() for s in segments)
    require(words(transcript) == words(LINE), 'Spoken dialogue differs from the requested line: ' + transcript)
    frames = []
    for moment in [0.1, 2.8, 5.8]:
        target = root / ('frame-' + str(moment) + '.png')
        subprocess.run(
            ['ffmpeg', '-y', '-v', 'error', '-ss', str(moment), '-i', video['path'], '-frames:v', '1', str(target)],
            check=True,
            timeout=30,
        )
        frames.append(str(target))
    require(
        len({hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in frames}) > 1, 'The generated video is static'
    )
    return {
        'status': 'PASS',
        'duration': float(info['format']['duration']),
        'fps': cfg['fps'],
        'frames': cfg['frames'],
        'dimensions': [v['width'], v['height']],
        'reference_file': portrait['file']['id'],
        'reference_psnr_db': psnr,
        'transcript': transcript,
        'export_audio_unchanged': True,
        'frame_previews': frames,
        'lip_sync_quality': 'timestamps verified; no claim of a phoneme-level lip-sync score',
    }


def pdf(cfg, root, pdf, portrait, owner, session, db, language):
    import pymupdf

    document = pymupdf.open(pdf['path'])
    text = '\n'.join(page.get_text() for page in document)
    require(len(document) == 1, 'The PDF must stay on one page')
    require('kchat regression' in text.casefold(), 'Wrong PDF title')
    require(words(LINE) in words(text), 'The spoken line is missing from the PDF')
    require(language.detect(text) == 'anglais', 'The PDF did not remain in English')
    require('Document vérifié' not in text, 'A French footer was added to the English PDF')
    require(sum(len(page.get_images()) for page in document) > 0, 'Portrait missing from PDF')
    with db() as connection:
        row = connection.execute(
            "SELECT report FROM document_jobs WHERE owner=? AND session=? AND file_id=? AND state='completed'",
            (owner, session, pdf['file']['id']),
        ).fetchone()
    require(row is not None, 'No completed document validation')
    validation = json.loads(row[0])
    require(validation.get('ok') and validation['sha256'] == pdf['sha256'], 'PDF validation/hash mismatch')
    require(
        any(i['file'] == portrait['file']['id'] and i.get('embedded') for i in validation.get('images', [])),
        'The PDF used a different portrait',
    )
    reviews = validation.get('visual_review', [])
    require(
        len(reviews) == len(document) and all(r.get('layout_ok') for r in reviews),
        'Document visual review is incomplete',
    )
    subprocess.run(['pdftoppm', '-r', '100', '-png', pdf['path'], str(root / 'pdf-page')], check=True, timeout=30)
    return {
        'status': 'PASS',
        'pages': 1,
        'language': 'English',
        'sha256': pdf['sha256'],
        'portrait_file': portrait['file']['id'],
        'visual_review': reviews,
        'rendered_pages': [str(p) for p in root.glob('pdf-page-*.png')],
    }
