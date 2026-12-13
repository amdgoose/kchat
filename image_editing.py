"""Owned reference selection, bounded logo edits and honest text checks."""

import csv
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import uuid
import unicodedata
from PIL import Image, ImageOps, ImageFilter, ImageDraw
import account_tools as account
import image_references


def plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()


def task(user, args):
    with account.db() as db:
        rows = db.execute(
            "SELECT id,content,files FROM messages WHERE session=? AND role='user' ORDER BY id DESC LIMIT 30",
            (user['session'],),
        ).fetchall()
    current = rows[0] if rows else {'id': 0, 'content': '', 'files': '[]'}
    text = plain(current['content'])
    attached = json.loads(current['files'] or '[]')
    images = [f for f in attached if f.get('mime', '').startswith('image/')]
    key = args.get('reference_file') or (
        'latest_uploaded_image'
        if args.get('use_identity') or args.get('portrait_style') == 'professional'
        else 'latest_image'
    )
    if re.search(r'\b(?:premiere?|first)\s+(?:image|photo|picture)\b', text):
        key = 'first_image'
    if len(images) == 1 and (
        key in ('latest_image', 'latest_uploaded_image') or re.search(r'joint|cette image|this image', text)
    ):
        key = images[0]['id']
    editing = bool(
        args.get('edit_previous')
        or args.get('use_identity')
        or args.get('reference_file')
        or args.get('portrait_style') == 'professional'
    )
    reference = account.file_for(user, key) if editing else None
    if reference and not reference['mime'].startswith('image/'):
        raise ValueError('Une image du compte est requise.')
    expected = args.get('expected_text')
    history = '\n'.join(row['content'] or '' for row in rows)
    declared = None
    for row in rows:
        match = re.search(
            r'\b(?:logo|casquette|inscription|texte)\s+[«"\']?([A-Z][A-Z0-9]{1,15})\b', row['content'] or ''
        )
        if match:
            declared = match[1]
            break
    if expected is not None:
        if not isinstance(expected, str) or not expected.strip() or not 1 <= len(expected) <= 64 or '\n' in expected:
            raise ValueError('expected_text doit être le texte exact demandé, 1 à 64 caractères.')
        if not re.search(r'(?<!\w)' + re.escape(expected) + r'(?!\w)', history, re.I):
            raise ValueError('Le texte à inscrire doit être présent dans les messages de l’utilisateur.')
        explicit_change = re.search(
            r'plutot|au lieu|remplac|ecri|inscri|\bmets\b|instead|replace|write|\bput\b', text
        ) and re.search(r'(?<!\w)' + re.escape(expected) + r'(?!\w)', current['content'] or '', re.I)
        if declared and declared.casefold() != expected.casefold() and not explicit_change:
            raise ValueError(
                'Le texte explicitement demandé est « '
                + declared
                + ' ». Ne valide pas une ancienne inscription erronée à sa place.'
            )
    elif re.search(r'logo|casquette|inscription|lettre|lettering', text) and not re.search(
        r'enlev|effac|supprim|retir', text
    ):
        # Only an explicit literal after a label in raw HUMAN messages grants a
        # target. Descriptions from vision and generated assistant text do not.
        expected = declared
    local = bool(
        reference
        and (
            args.get('edit_region')
            or (
                expected
                and re.search(r'logo|casquette|inscription|texte|lettre', text)
                and re.search(r'\b(?:que|seulement|uniquement)\b|corrig|manqu|remplac', text)
            )
        )
    )
    if local and expected:
        with account.db() as db:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='account_image_checks'").fetchone()
            failures = (
                db.execute(
                    "SELECT count(*) FROM account_image_checks WHERE owner=? AND session=? AND turn_id=? AND json_extract(report,'$.text_check.matched')=0",
                    (user['id'], user['session'], current['id']),
                ).fetchone()[0]
                if exists
                else 0
            )
        if failures >= 2:
            raise ValueError(
                'Deux tentatives de texte non confirmées pour cette demande. Présente cette limite et la dernière image ; ne relance pas automatiquement.'
            )
    return {
        'reference': reference,
        'expected': expected,
        'local': local,
        'region': args.get('edit_region'),
        'turn': current['id'],
    }


def ocr(path, psm=11):
    result = subprocess.run(
        ['tesseract', str(path), 'stdout', '--psm', str(psm), 'tsv'],
        capture_output=True,
        text=True,
        timeout=12,
        check=True,
    )
    return [row for row in csv.DictReader(io.StringIO(result.stdout), delimiter='\t') if row.get('text', '').strip()]


def region_for(image, path, expected, region):
    width, height = image.size
    if region is not None:
        if not isinstance(region, list) or len(region) != 4 or any(type(n) is not int for n in region):
            raise ValueError('edit_region attend [gauche,haut,droite,bas] en pixels de l’original.')
        left, top, right, bottom = region
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise ValueError('Zone de retouche hors de l’image.')
        if (right - left) * (bottom - top) > width * height * 0.4:
            raise ValueError('La zone locale doit couvrir moins de 40 % de l’image.')
        return tuple(region)
    candidates = []
    for row in ocr(path):
        word = re.sub(r'\W', '', row['text']).upper()
        target = re.sub(r'\W', '', expected).upper()
        if len(word) < 2 or SequenceMatcher(None, word, target).ratio() < 0.7:
            continue
        x, y, w, h = (int(row[key]) for key in ('left', 'top', 'width', 'height'))
        if w * h > width * height * 0.12:
            continue
        candidates.append((x, y, w, h))
    if len(candidates) != 1:
        raise ValueError(
            'Impossible d’isoler une seule inscription. Précise edit_region depuis les dimensions de l’image ; aucune retouche globale ne sera substituée.'
        )
    x, y, w, h = candidates[0]
    dx = max(12, round(w * 0.28))
    dy = max(8, round(h * 0.3))
    return (max(0, x - dx), max(0, y - dy), min(width, x + w + dx), min(height, y + h + dy))


def check_text(path, expected, region=None):
    if not expected:
        return {'status': 'not_checked', 'matched': None}
    try:
        import label_reading

        result = label_reading.read(path, expected, region, ocr, region_for)
        result.update(characters=list(expected), character_counts=dict(Counter(expected)))
        return result
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'status': 'unavailable', 'expected': expected, 'matched': None, 'retry_recommended': False}


def generate_local(handler, args, native, task):
    reference = task['reference']
    root = image_references.REFERENCE_DIR
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with Image.open(reference['path']) as opened:
        original = ImageOps.exif_transpose(opened).convert('RGB')
    region = region_for(original, reference['path'], task['expected'], task['region'])
    x0, y0, x1, y1 = region
    side = min(max((x1 - x0) * 2, (y1 - y0) * 3), *original.size)
    if side < max(x1 - x0, y1 - y0):
        raise ValueError('La zone est trop large pour ce cadrage local. Fournis une référence recadrée.')
    cx = max(0, min(original.width - side, (x0 + x1 - side) // 2))
    cy = max(0, min(original.height - side, (y0 + y1 - side) // 2))
    with tempfile.TemporaryDirectory(prefix='local-edit-', dir=root) as temp:
        source = Path(temp) / 'reference.png'
        original.crop((cx, cy, cx + side, cy + side)).save(source)
        prompt = (
            'Edit this close-up reference. Replace only the existing lettering with exactly '
            + json.dumps(task['expected'], ensure_ascii=False)
            + '. Characters in order: '
            + ' '.join(task['expected'] or '')
            + '. Keep the fabric, lighting, perspective and location of the letters. No additional text.'
        )
        if not task['expected']:
            prompt = args.get('prompt', '')
        result = json.loads(
            handler({**args, 'prompt': prompt, 'aspect': 'square'}, session_id=native, reference_image=str(source))
        )
    if result.get('success') is False or result.get('error'):
        return result
    with Image.open(result['file_path']) as generated:
        patch = (
            generated.convert('RGB')
            .resize((side, side), Image.Resampling.LANCZOS)
            .crop((x0 - cx, y0 - cy, x1 - cx, y1 - cy))
        )
    mask = Image.new('L', patch.size, 0)
    draw = ImageDraw.Draw(mask)
    edge = min(6, max(1, min(patch.size) // 12))
    draw.rectangle((edge, edge, patch.width - edge - 1, patch.height - edge - 1), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(edge / 2))
    edited = original.copy()
    edited.paste(patch, (x0, y0), mask)
    output = Path(result['file_path']).parent / ('local-edit-' + uuid.uuid4().hex + '.png')
    edited.save(output)
    output.chmod(0o600)
    result.update(
        file_path=str(output),
        media_tag='MEDIA:' + str(output),
        local_edit=True,
        edit_region=list(region),
        outside_region_unchanged=True,
        source_sha256=hashlib.sha256(reference['path'].read_bytes()).hexdigest(),
    )
    return result


def record(user, file, result, task):
    check = check_text(result['file_path'], task.get('expected'), result.get('edit_region'))
    report = {
        'reference_file': task['reference']['id'] if task.get('reference') else None,
        'text_check': check,
        'local_edit': bool(result.get('local_edit')),
        'edit_region': result.get('edit_region'),
        'outside_region_unchanged': result.get('outside_region_unchanged', False),
    }
    with account.db() as db:
        db.execute(
            'CREATE TABLE IF NOT EXISTS account_image_checks(file TEXT PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,owner TEXT REFERENCES users(id) ON DELETE CASCADE,session TEXT,turn_id INTEGER,report TEXT)'
        )
        db.execute(
            'INSERT INTO account_image_checks VALUES (?,?,?,?,?)',
            (file['id'], user['id'], user['session'], task.get('turn', 0), json.dumps(report, ensure_ascii=False)),
        )
    return report


def reconcile(owner, session, since, final):
    with account.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='account_image_checks'").fetchone():
            return final
        rows = db.execute(
            'SELECT c.report FROM account_image_checks c JOIN account_artifacts a ON a.id=c.file WHERE c.owner=? AND c.session=? AND a.created>=? ORDER BY a.created',
            (owner, session, since),
        ).fetchall()
    if not rows:
        return final
    report = json.loads(rows[-1]['report'])
    check = report['text_check']
    if check.get('expected') and check.get('status') in ('uncertain', 'unavailable'):
        return (
            'L’image générée est jointe. La lecture automatique de l’inscription reste incertaine ; '
            'cela ne prouve pas que le logo est incorrect. Aucune nouvelle génération n’est nécessaire sur cette seule base.'
        )
    if check.get('matched') is False:
        return (
            'Une image est jointe, mais le texte « '
            + check['expected']
            + ' » n’a pas été confirmé par le contrôle automatique.'
            + (' L’OCR lit « ' + check['observed'] + ' ».' if check.get('observed') else '')
            + (' L’image a été conservée hors de la zone du logo.' if report.get('outside_region_unchanged') else '')
            + ' Je ne peux donc pas annoncer que le logo est corrigé.'
        )
    return final
