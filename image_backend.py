"""Local visual tools with conversation-scoped reference images."""

from pathlib import Path
import json
import sys
import subprocess
import urllib.request

sys.path.insert(0, '/home/arnaud/HERMES/tools/site-chat')
from media_context import remember, previous

OFFICIAL_PORTRAIT = '/home/arnaud/HERMES/.hermes-web/generated-images/identity/khassoum-official.png'
OFFICIAL_URL = 'https://khassoum.toure.pro/site/khassoum-profile/official-portrait.png'


def official_portrait(args, session_id=None, **kwargs):
    if not Path(OFFICIAL_PORTRAIT).is_file():
        return json.dumps({'success': False, 'error': 'Official portrait unavailable. Do not substitute another face.'})
    remember(session_id, OFFICIAL_PORTRAIT)
    return json.dumps(
        {
            'success': True,
            'file_path': OFFICIAL_PORTRAIT,
            'url': OFFICIAL_URL,
            'media_tag': 'MEDIA:' + OFFICIAL_PORTRAIT,
            'instruction': 'Use this exact portrait for Khassoum profile photos. For a new scene use use_identity=true in khassoum_generate_image. Do not invent or search for another face.',
        }
    )


def generate_image(args, session_id=None, reference_image=None, **kwargs):
    try:
        if type(args.get('edit_previous')) is not bool:
            raise ValueError(
                'Explicit edit_previous boolean required. For a correction, same image, logo or colour change, retry with edit_previous=true and describe ONLY the change. Use false only for an explicitly new image. No image was generated.'
            )
        payload = {'prompt': args.get('prompt', ''), 'aspect': args.get('aspect', 'square')}
        if args.get('use_identity') and not args.get('edit_previous'):
            payload['image_path'] = OFFICIAL_PORTRAIT
            if not Path(OFFICIAL_PORTRAIT).is_file():
                raise ValueError('Official identity reference missing; do not generate a substitute.')
            payload['prompt'] = (
                'Use the reference portrait as the identity of KHASSOUM. Preserve his facial features and recognizable appearance in the requested scene. '
                + payload['prompt']
            )
        if args.get('edit_previous'):
            payload['image_path'] = reference_image or previous(session_id)
            if not payload['image_path']:
                raise ValueError(
                    'No reference image available; ask the user to attach it. Do not generate a replacement.'
                )
            if args.get('portrait_style') != 'professional':
                payload['prompt'] = (
                    'Edit the supplied reference image. Preserve the original subject, appearance, colors, structure and composition except for the explicitly requested changes. Requested edits: '
                    + payload['prompt']
                )
        req = urllib.request.Request(
            'http://127.0.0.1:8011/generate',
            data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(req, timeout=300) as response:
            result = json.load(response)
        result['mode'] = 'edit' if args['edit_previous'] else ('identity' if args.get('use_identity') else 'new')
        result['reference_image'] = payload.get('image_path')
        remember(session_id, result['file_path'])
        result['media_tag'] = 'MEDIA:' + result['file_path']
        result['instruction'] = 'Deliver media_tag verbatim on its own line. Do not speak unless explicitly requested.'
        return json.dumps(result, ensure_ascii=False)
    except Exception as error:
        return json.dumps({'success': False, 'error': str(error)[:600]})


def generate_video(args, session_id=None, **kwargs):
    try:
        payload = {'prompt': args.get('prompt', '')}
        from video_sound import owned_request

        payload.update(owned_request(session_id))
        # Short clips use the same structured speech contract as sequences.
        # Audio intent still comes only from the actual human request below.
        if args.get('dialogue_text'):
            from video_dialogue import validate

            language = args.get('dialogue_language', 'fr')
            payload['dialogue_text'] = validate(args['dialogue_text'], language)
            payload['dialogue_language'] = language
        mode = args.get('use_previous_image')
        if mode is not None and type(mode) is not bool:
            return json.dumps(
                {
                    'success': False,
                    'error_code': 'video_mode_required',
                    'error': 'use_previous_image must be a boolean.',
                }
            )
        # Omission must never silently turn an animation into text-to-video.
        if mode is not False:
            try:
                reference = previous(session_id)
                if not reference or not Path(reference).is_file():
                    raise ValueError('Missing reference')
            except (ValueError, FileNotFoundError):
                return json.dumps(
                    {
                        'success': False,
                        'error_code': 'missing_reference',
                        'error': 'No image in this conversation. Ask for an image to animate, or explicitly set use_previous_image=false for a new text-only video.',
                    }
                )
            payload['image'] = reference
            payload['prompt'] = (
                'Animate the supplied reference image as the starting frame. Preserve its subject identity, appearance, setting, lighting and composition while adding the requested motion. '
                + payload['prompt']
            )
        result = subprocess.run(
            [
                '/home/arnaud/Arnaud/AI/ltx25-studio/.venv/bin/python',
                '/home/arnaud/HERMES/tools/site-chat/video_client.py',
            ],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=3600,
        )
        if result.returncode:
            raise RuntimeError(result.stderr[-600:])
        return result.stdout
    except Exception as error:
        return json.dumps({'success': False, 'error': str(error)[:600]})


def register(ctx):
    ctx.register_tool(
        name='khassoum_official_portrait',
        toolset='khassoum_images',
        handler=official_portrait,
        schema={
            'name': 'khassoum_official_portrait',
            'description': 'Get KHASSOUM official profile photo, local file and public URL. Use for his own avatar, social profile or website. No generated replacement face.',
            'parameters': {'type': 'object', 'properties': {}},
        },
    )
    ctx.register_tool(
        name='khassoum_generate_image',
        toolset='khassoum_images',
        handler=generate_image,
        schema={
            'name': 'khassoum_generate_image',
            'description': 'Create or EDIT images locally with FLUX. To change the same/previous image (colour, clothing, hat etc), MUST set edit_previous=true: it uses the actual previous image from this conversation, not a new random person. Return MEDIA tag.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'prompt': {
                        'type': 'string',
                        'description': 'Description in English; for editing describe only requested changes.',
                    },
                    'use_identity': {
                        'type': 'boolean',
                        'description': 'True for a NEW image depicting KHASSOUM himself: uses his official portrait as reference. For editing the previous image, edit_previous=true takes priority.',
                    },
                    'aspect': {'type': 'string', 'enum': ['square', 'landscape', 'portrait']},
                    'edit_previous': {
                        'type': 'boolean',
                        'description': 'True for editing the previous generated or uploaded image; false for a new image.',
                    },
                },
                'required': ['prompt', 'edit_previous'],
            },
        },
    )
    ctx.register_tool(
        name='khassoum_generate_video',
        toolset='khassoum_images',
        handler=generate_video,
        schema={
            'name': 'khassoum_generate_video',
            'description': 'Generate a video locally using LTX-2.5. For animate this photo/image, MUST set use_previous_image=true: the actual latest image from this conversation is supplied as the starting frame. Use false ONLY for an explicitly new video unrelated to the image. Fixed HD 1280x768, 161 frames at 24fps (~6.7 seconds). Generation can take several minutes.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'prompt': {
                        'type': 'string',
                        'description': 'Detailed English description of the action, motion, scene and camera.',
                    },
                    'use_previous_image': {
                        'type': 'boolean',
                        'description': 'True to animate the image already provided/generated in this conversation; false for text-to-video.',
                    },
                },
                'required': ['prompt', 'use_previous_image'],
            },
        },
    )
