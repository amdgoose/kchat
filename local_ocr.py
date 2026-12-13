"""Local document extraction in a bounded worker; no network or external OCR API."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading

SLOTS = threading.BoundedSemaphore(2)
MAX_PAGES = 500
MAX_OCR_PAGES = 100
TIMEOUT = 600
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.tif', '.tiff', '.bmp'}


class OcrError(ValueError):
    pass


def extract(path, suffix, max_chars=1_000_000):
    if not SLOTS.acquire(timeout=1):
        raise OcrError('OCR occupé. Réessaie dans quelques instants.')
    try:
        with tempfile.TemporaryDirectory(prefix='kchat-ocr-') as folder:
            # All descendants share a process group, so a timeout also kills renderers.
            env = {**os.environ, 'OMP_THREAD_LIMIT': '1', 'OPENBLAS_NUM_THREADS': '1'}
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    str(Path(path).resolve()),
                    suffix,
                    str(max_chars),
                    folder,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                env=env,
            )
            try:
                out, _ = proc.communicate(timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate()
                raise OcrError('OCR trop long. Divise le document en fichiers plus petits.')
            if proc.returncode:
                raise OcrError('Lecture OCR impossible. Vérifie le fichier ou divise-le en fichiers plus petits.')
            result = json.loads(out)
            if result.get('error'):
                raise OcrError(result['error'])
            return result
    finally:
        SLOTS.release()


def run(args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45).stdout


def recognize(image):
    return (
        run(['tesseract', str(image), 'stdout', '-l', 'fra+eng+spa+deu', '--psm', '3'])
        .decode('utf-8', errors='replace')
        .strip()
    )


def has_images(resources, depth=0):
    # Includes images in nested PDF forms, not just direct page images.
    if not resources or depth > 8:
        return False
    resources = resources.get_object()
    objects = resources.get('/XObject')
    if not objects:
        return False
    for value in objects.get_object().values():
        obj = value.get_object()
        if obj.get('/Subtype') == '/Image':
            return True
        if obj.get('/Subtype') == '/Form' and has_images(obj.get('/Resources'), depth + 1):
            return True
    return False


def worker(path, suffix, max_chars, folder):
    from PIL import Image, ImageOps

    folder = Path(folder)
    parts = []
    used = 0
    ocr_pages = 0
    empty_pages = []
    truncated = False

    def append(number, text):
        nonlocal used, truncated
        if not text.strip():
            empty_pages.append(number)
            return
        block = f'[Page {number}]\n{text.strip()}\n'
        if len(block) + used > max_chars:
            truncated = True
        parts.append(block[: max_chars - used])
        used += len(parts[-1])

    if suffix == '.pdf':
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(''):
            raise OcrError('PDF protégé. Retire son mot de passe avant de l’importer.')
        pages = len(reader.pages)
        if pages > MAX_PAGES:
            raise OcrError('500 pages maximum. Divise le PDF avant de l’importer.')
        for index, page in enumerate(reader.pages):
            if used >= max_chars:
                truncated = True
                break
            native = (page.extract_text() or '').strip()
            # OCR image-bearing pages too: a selectable header can hide a scanned body.
            if len(''.join(native.split())) < 80 or has_images(page.get('/Resources')):
                ocr_pages += 1
                if ocr_pages > MAX_OCR_PAGES:
                    raise OcrError('100 pages OCR maximum. Divise le document avant de l’importer.')
                stem = folder / 'page'
                run(
                    [
                        'pdftoppm',
                        '-f',
                        str(index + 1),
                        '-l',
                        str(index + 1),
                        '-singlefile',
                        '-r',
                        '220',
                        '-scale-to',
                        '3200',
                        '-png',
                        str(path),
                        str(stem),
                    ]
                )
                image = stem.with_suffix('.png')
                recognized = recognize(image)
                image.unlink(missing_ok=True)
                if native and ''.join(native.split()).casefold() not in ''.join(recognized.split()).casefold():
                    text = native + '\n' + recognized
                else:
                    text = recognized or native
            else:
                text = native
            append(index + 1, text)
    else:
        with Image.open(path) as source:
            pages = getattr(source, 'n_frames', 1)
            if pages > MAX_OCR_PAGES:
                raise OcrError('100 pages OCR maximum. Divise le document avant de l’importer.')
            for index in range(pages):
                if used >= max_chars:
                    truncated = True
                    break
                source.seek(index)
                im = ImageOps.exif_transpose(source).convert('RGB')
                im.thumbnail((3200, 3200))
                image = folder / 'page.png'
                im.save(image)
                ocr_pages += 1
                append(index + 1, recognize(image))
                image.unlink(missing_ok=True)
    return {
        'text': '\n'.join(parts),
        'ocr_pages': ocr_pages,
        'pages': pages,
        'empty_pages': empty_pages,
        'truncated': truncated,
    }


if __name__ == '__main__':
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128 * 1024**2, 128 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
    try:
        print(json.dumps(worker(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4])))
    except OcrError as exc:
        print(json.dumps({'error': str(exc)}))
