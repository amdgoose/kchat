"""Data-only PDF templates and machine-verifiable layout/content checks."""

from collections import Counter
from functools import lru_cache
import io
import hashlib
from html import escape, unescape
import json
from pathlib import Path
import re
import unicodedata

import pymupdf as fitz
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    KeepTogether,
    Preformatted,
    Image as PDFImage,
)

VERSION = '1.4.1'
MAX_PAGES = 40
BLUE = colors.HexColor('#163452')
INK = colors.HexColor('#203047')
MUTED = colors.HexColor('#546579')
URL_PATTERN = r'https?://[^\s<>)]+'
EMOJI_PATTERN = re.compile(
    r'[\U0001f000-\U0001faff\u2600-\u27bf](?:[\ufe0e\ufe0f]|[\U0001f3fb-\U0001f3ff])?(?:\u200d[\U0001f000-\U0001faff\u2600-\u27bf][\ufe0e\ufe0f]?)*'
)


@lru_cache(maxsize=256)
def emoji_image(symbol):
    """Use installed color glyphs; a readable name is the portable fallback."""
    from PIL import Image, ImageDraw, ImageFont

    path = Path('/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf')
    if not path.is_file():
        return None
    try:
        font = ImageFont.truetype(str(path), 109)
        bounds = font.getbbox(symbol)
        width = max(1, bounds[2] - bounds[0])
        height = max(1, bounds[3] - bounds[1])
        picture = Image.new('RGBA', (width + 4, height + 4))
        ImageDraw.Draw(picture).text((2 - bounds[0], 2 - bounds[1]), symbol, font=font, embedded_color=True)
        output = io.BytesIO()
        picture.save(output, format='PNG')
        return output.getvalue()
    except (OSError, ValueError):
        return None


def emoji_text(symbol):
    return (
        '['
        + ' '.join(
            unicodedata.name(char, 'symbol').lower()
            for char in symbol
            if unicodedata.category(char) != 'Cf' and char not in '\ufe0e\ufe0f'
        )
        + ']'
    )


def extracted_source(text):
    # Embedded images have no text layer. A fontless host uses a visible label.
    return EMOJI_PATTERN.sub(lambda m: '' if emoji_image(m.group()) else emoji_text(m.group()), plain(text))


def content_units(blocks):
    for block in blocks:
        if block['kind'] == 'table':
            for row in [block['headers'], *block['rows']]:
                yield from row
        elif block['kind'] == 'list':
            yield from block['items']
        else:
            yield block['text']


def layout_text(text):
    # Compare letters, digits and punctuation in order, allowing only layout whitespace.
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text).replace('\u00ad', '')).casefold()


def plain(text):
    text = unescape(str(text)).replace('\u00a0', ' ')
    text = re.sub(r'\[([^\]]+)\]\((https?://[^)]+)\)', r'\1 (\2)', text)
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    text = re.sub(r'(?<!\w)[*_]([^*_]+)[*_](?!\w)', r'\1', text)
    return text.strip()


def words(text):
    return re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', plain(text)).casefold(), re.UNICODE)


def cells(line):
    line = line.strip().strip('|')
    return [plain(part.replace('\\|', '|')) for part in re.split(r'(?<!\\)\|', line)]


def parse_source(content):
    if not isinstance(content, str) or not 1 <= len(content) <= 60000:
        raise ValueError('Contenu attendu entre 1 et 60 000 caractères.')
    lines = content.strip().splitlines()
    blocks = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or re.fullmatch(r'[-*_]{3,}', line):
            i += 1
            continue
        fence = re.fullmatch(r'(`{3,}|~{3,})([^`~]*)', line)
        if fence:
            marker = fence[1]
            language = fence[2].strip()
            i += 1
            code = []
            while i < len(lines) and not re.fullmatch(
                re.escape(marker[0]) + '{' + str(len(marker)) + r',}\s*', lines[i].strip()
            ):
                code.append(lines[i])
                i += 1
            if i >= len(lines):
                raise ValueError('Bloc de code non fermé : ajoute la clôture Markdown.')
            i += 1
            if not any(part.strip() for part in code):
                raise ValueError('Le bloc de code est vide.')
            blocks.append({'kind': 'code', 'text': '\n'.join(code), 'language': language})
            continue
        if re.match(r'^#{1,6}\s+', line):
            blocks.append(
                {
                    'kind': 'heading',
                    'level': len(re.match(r'^#+', line)[0]),
                    'text': plain(re.sub(r'^#{1,6}\s+', '', line)),
                }
            )
            i += 1
            continue
        if '|' in line and i + 1 < len(lines) and re.fullmatch(r'[\s|:\-]+', lines[i + 1]) and '-' in lines[i + 1]:
            headers = cells(line)
            rows = []
            i += 2
            while i < len(lines) and '|' in lines[i] and lines[i].strip():
                row = cells(lines[i])
                if len(row) != len(headers):
                    raise ValueError('Toutes les lignes du tableau doivent avoir le même nombre de colonnes.')
                rows.append(row)
                i += 1
            if not 2 <= len(headers) <= 6 or not 1 <= len(rows) <= 120:
                raise ValueError('Tableau limité à 2-6 colonnes et 120 lignes.')
            if any(len(cell) > 1800 for row in [headers, *rows] for cell in row):
                raise ValueError('Cellule trop longue ; sépare le texte et le tableau.')
            blocks.append({'kind': 'table', 'headers': headers, 'rows': rows})
            continue
        if re.match(r'^[-*+]\s+', line):
            items = []
            while i < len(lines) and re.match(r'^\s*[-*+]\s+', lines[i]):
                items.append(plain(re.sub(r'^\s*[-*+]\s+', '', lines[i])))
                i += 1
            blocks.append({'kind': 'list', 'items': items})
            continue
        parts = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r'^\s*(?:#{1,6}\s|[-*+]\s|`{3,}|~{3,})', lines[i]):
            if '|' in lines[i] and i + 1 < len(lines) and re.fullmatch(r'[\s|:\-]+', lines[i + 1]):
                break
            parts.append(lines[i].strip())
            i += 1
        blocks.append({'kind': 'paragraph', 'text': plain(' '.join(parts))})
    if len(blocks) > 160:
        raise ValueError('Document limité à 160 blocs.')
    for block in blocks:
        if block['kind'] != 'code' and re.search(
            r'</?(?:font|script|table|div|span|style|iframe)\b', block_text(block), re.I
        ):
            raise ValueError('Utilise du texte ou du Markdown simple, sans balises HTML de mise en page.')
    for n, block in enumerate(blocks):
        block['id'] = 'b' + str(n)
    if not blocks:
        raise ValueError('Le document ne contient aucun texte utilisable.')
    if not any(words(block_text(block)) for block in blocks):
        raise ValueError('Le document source est vide.')
    return blocks


def block_text(block):
    if block['kind'] == 'table':
        return '\n'.join('\n'.join(row) for row in [block['headers'], *block['rows']])
    if block['kind'] == 'list':
        return '\n'.join(block['items'])
    return block['text']


def validate_plan(plan, blocks):
    if not isinstance(plan, dict):
        raise ValueError('Plan Documents invalide.')
    groups = plan.get('groups')
    expected = [b['id'] for b in blocks]
    if not isinstance(groups, list) or not 1 <= len(groups) <= 60:
        raise ValueError('Groupes Documents invalides.')
    actual = []
    for group in groups:
        if not isinstance(group, dict) or set(group) != {'heading', 'block_ids'}:
            raise ValueError('Structure de groupe invalide.')
        if not isinstance(group['heading'], str) or len(group['heading']) > 160:
            raise ValueError('Titre de section invalide.')
        if re.search(r'<[^>]+>', group['heading']):
            raise ValueError('Les titres ne contiennent pas de balises HTML.')
        if not isinstance(group['block_ids'], list) or not group['block_ids']:
            raise ValueError('Groupe vide.')
        actual.extend(group['block_ids'])
    if actual != expected:
        raise ValueError(
            'Le plan doit conserver chaque bloc une seule fois, dans son ordre d’origine, sans ajout ni omission.'
        )
    for name in ('title', 'subtitle'):
        if not isinstance(plan.get(name), str) or len(plan[name]) > 240:
            raise ValueError('Titre ou sous-titre invalide.')
    if plan.get('orientation') not in ('portrait', 'landscape'):
        raise ValueError('Orientation invalide.')
    return plan


def register_fonts():
    if 'DocSans' in pdfmetrics.getRegisteredFontNames():
        return
    candidates = [Path('/usr/share/fonts/truetype/dejavu'), Path('C:/Windows/Fonts')]
    for root in candidates:
        normal = root / 'DejaVuSans.ttf'
        bold = root / 'DejaVuSans-Bold.ttf'
        if not normal.exists():
            normal = root / 'arial.ttf'
            bold = root / 'arialbd.ttf'
        if normal.exists() and bold.exists():
            pdfmetrics.registerFont(TTFont('DocSans', str(normal)))
            pdfmetrics.registerFont(TTFont('DocSans-Bold', str(bold)))
            pdfmetrics.registerFontFamily(
                'DocSans', normal='DocSans', bold='DocSans-Bold', italic='DocSans', boldItalic='DocSans-Bold'
            )
            return
    raise ValueError('Police Unicode du gabarit indisponible.')


def register_code_font():
    if 'DocMono' in pdfmetrics.getRegisteredFontNames():
        return
    for path in (Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'), Path('C:/Windows/Fonts/consola.ttf')):
        if path.is_file():
            pdfmetrics.registerFont(TTFont('DocMono', str(path)))
            return
    raise ValueError('Police monospace Unicode indisponible pour le code.')


def markup(text, asset_dir=None):
    value = escape(plain(text))
    # The renderer owns every tag. Caller markup is never executed or interpreted.
    value = re.sub(
        '(' + URL_PATTERN + ')',
        lambda m: '<link href="' + m.group(1) + '" color="#265f8f">' + m.group(1) + '</link>',
        value,
    )

    def symbol(match):
        image = emoji_image(match.group())
        if image and asset_dir is not None:
            directory = Path(asset_dir)
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            asset = directory / (hashlib.sha256(image).hexdigest() + '.png')
            if not asset.exists():
                asset.write_bytes(image)
                asset.chmod(0o600)
            return '<img src="' + escape(str(asset), quote=True) + '" width="11" height="11" valign="middle"/>'
        return escape(emoji_text(match.group()))

    value = EMOJI_PATTERN.sub(symbol, value)
    return value.replace('\n', '<br/>')


def render_pdf(plan, blocks, path, attempt=0, *, media=None, document_style='report'):
    validate_plan(plan, blocks)
    register_fonts()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    media = media or []
    if document_style == 'resume':
        import resume_renderer

        if resume_renderer.render(plan, blocks, path, media):
            return path

    def format_text(text):
        return markup(text, path.parent / 'emoji-assets')

    glyphs = pdfmetrics.getFont('DocSans').face.charToGlyph
    missing = {
        character
        for text in [
            plan['title'],
            plan['subtitle'],
            *(group['heading'] for group in plan['groups']),
            *(block_text(block) for block in blocks),
        ]
        for character in EMOJI_PATTERN.sub('', text)
        if not character.isspace() and ord(character) not in glyphs
    }
    if missing:
        raise ValueError('Le gabarit ne dispose pas de glyphes pour : ' + ''.join(sorted(missing))[:20])
    code_blocks = [block for block in blocks if block['kind'] == 'code']
    if code_blocks:
        register_code_font()
    code_width = max(
        (
            pdfmetrics.stringWidth(line.expandtabs(8), 'DocMono', 9.2)
            for block in code_blocks
            for line in block['text'].splitlines()
        ),
        default=0,
    )
    page_size = landscape(A4) if plan['orientation'] == 'landscape' or code_width > A4[0] - 36 * mm else A4
    if code_width > page_size[0] - 36 * mm:
        raise ValueError(
            'Une ligne de code dépasse la largeur A4 paysage. Fournis des lignes plus courtes avec des retours syntaxiquement valides ; aucun code n’a été tronqué.'
        )
    doc = SimpleDocTemplate(
        str(path),
        pagesize=page_size,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=22 * mm,
        bottomMargin=22 * mm,
        title=plain(plan['title']),
        author='KChat - Agent Documents',
        pageCompression=1,
    )
    body = ParagraphStyle(
        'DocBody', fontName='DocSans', fontSize=10.2, leading=14.4, textColor=INK, spaceAfter=8, splitLongWords=True
    )
    heading = ParagraphStyle(
        'DocHeading',
        parent=body,
        fontName='DocSans-Bold',
        fontSize=12.5,
        leading=17,
        spaceBefore=14,
        spaceAfter=8,
        keepWithNext=True,
        textColor=BLUE,
    )
    title = ParagraphStyle('DocTitle', parent=heading, fontSize=21, leading=26, spaceBefore=0, spaceAfter=8)
    subtitle = ParagraphStyle('DocSubtitle', parent=body, fontSize=10.4, leading=14, textColor=MUTED, spaceAfter=14)
    cell = ParagraphStyle('DocCell', parent=body, fontSize=9.2, leading=12.8, spaceAfter=0)
    headcell = ParagraphStyle('DocHeadCell', parent=cell, fontName='DocSans-Bold', textColor=colors.white)
    source = ParagraphStyle('DocSource', parent=body, fontSize=8.8, leading=12.5, spaceAfter=8)
    code_style = ParagraphStyle(
        'DocCode', fontName='DocMono', fontSize=9.2, leading=12.5, textColor=INK, spaceBefore=6, spaceAfter=10
    )
    story = [Paragraph(format_text(plan['title']), title)]
    if plan['subtitle']:
        story.append(Paragraph(format_text(plan['subtitle']), subtitle))
    for picture in media:
        ratio = picture['width'] / picture['height']
        w = min(doc.width, 110 * mm, 90 * mm * ratio)
        h = w / ratio
        story.extend([PDFImage(io.BytesIO(picture['data']), width=w, height=h, hAlign='LEFT'), Spacer(1, 12)])
    by_id = {b['id']: b for b in blocks}
    for group in plan['groups']:
        grouped = [by_id[key] for key in group['block_ids']]
        if group['heading'] and grouped[0]['kind'] != 'heading':
            story.append(Paragraph(format_text(group['heading']), heading))
        for block in grouped:
            if block['kind'] == 'heading':
                story.append(Paragraph(format_text(block['text']), heading))
            elif block['kind'] == 'paragraph':
                story.append(Paragraph(format_text(block['text']), source if block['text'].startswith('[S') else body))
            elif block['kind'] == 'code':
                story.append(Preformatted(block['text'].expandtabs(8), code_style, dedent=0))
            elif block['kind'] == 'list':
                for item in block['items']:
                    story.append(Paragraph(format_text(item), body, bulletText='-'))
            elif block['kind'] == 'table':
                n = len(block['headers'])
                weights = [0.23] + [(0.77 / (n - 1))] * (n - 1)
                if n > 3:
                    weights = [1 / n] * n
                widths = [doc.width * weight for weight in weights]
                data = [
                    [Paragraph(format_text(text), headcell if i == 0 else cell) for text in row]
                    for i, row in enumerate([block['headers'], *block['rows']])
                ]
                table = Table(data, colWidths=widths, repeatRows=1, hAlign='LEFT', splitByRow=1)
                table.setStyle(
                    TableStyle(
                        [
                            ('BACKGROUND', (0, 0), (-1, 0), BLUE),
                            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f1f5f9')]),
                            ('LINEBELOW', (0, 0), (-1, 0), 0.4, BLUE),
                            ('GRID', (0, 1), (-1, -1), 0.3, colors.HexColor('#d5dee9')),
                            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                            ('LEFTPADDING', (0, 0), (-1, -1), 7),
                            ('RIGHTPADDING', (0, 0), (-1, -1), 7),
                            ('TOPPADDING', (0, 0), (-1, -1), 7),
                            ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
                        ]
                    )
                )
                story.extend([table, Spacer(1, 10)])

    def page_frame(canvas, document):
        canvas.saveState()
        width, height = page_size
        canvas.setStrokeColor(colors.HexColor('#d5dee9'))
        canvas.setLineWidth(0.5)
        canvas.line(18 * mm, height - 14 * mm, width - 18 * mm, height - 14 * mm)
        canvas.setFont('DocSans', 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, height - 11 * mm, 'KChat | Documents')
        canvas.line(18 * mm, 16 * mm, width - 18 * mm, 16 * mm)
        canvas.drawString(18 * mm, 11 * mm, 'KChat')
        canvas.drawRightString(width - 18 * mm, 11 * mm, str(document.page))
        canvas.restoreState()

    doc.build(story, onFirstPage=page_frame, onLaterPages=page_frame)
    path.chmod(0o600)
    return path


def validate_pdf(path, blocks, preview_dir):
    path = Path(path)
    preview_dir = Path(preview_dir)
    preview_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.read_bytes().startswith(b'%PDF-'):
        raise ValueError('Signature PDF invalide.')
    pdf = fitz.open(path)
    issues = []
    texts = []
    body_texts = []
    previews = []
    min_font = 100
    if not 1 <= len(pdf) <= MAX_PAGES:
        raise ValueError('Le document dépasse la limite de 40 pages.')
    for number, page in enumerate(pdf, 1):
        texts.append(page.get_text(sort=False))
        lines = []
        body_texts.append(
            page.get_text(clip=fitz.Rect(0, 17 * mm, page.rect.width, page.rect.height - 17 * mm), sort=False)
        )
        for block in page.get_text('dict')['blocks']:
            for line in block.get('lines', []):
                spans = [span for span in line['spans'] if span['text'].strip()]
                if not spans:
                    continue
                bounds = fitz.Rect(line['bbox'])
                content = ''.join(span['text'] for span in spans)
                in_body = bounds.y0 >= 17 * mm and bounds.y1 <= page.rect.height - 17 * mm
                if (
                    bounds.x0 < 17 * mm
                    or bounds.x1 > page.rect.width - 17 * mm
                    or bounds.y0 < 5 * mm
                    or bounds.y1 > page.rect.height - 5 * mm
                ):
                    issues.append(f'Page {number}: texte hors des marges.')
                if in_body:
                    min_font = min(min_font, min(span['size'] for span in spans))
                    lines.extend((fitz.Rect(span['bbox']), span['text']) for span in spans)
                elif not (
                    content == 'KChat'
                    or content.startswith('KChat |')
                    or content.startswith('Document vérifié')
                    or content.isdigit()
                ):
                    issues.append(f'Page {number}: texte dans la zone réservée au pied ou à l’en-tête.')
        for i, (one, text) in enumerate(lines):
            for two, other in lines[i + 1 :]:
                if (one & two).is_empty:
                    continue
                overlap = one & two
                if overlap.width > 2 and overlap.height > min(one.height, two.height) * 0.25:
                    issues.append(f'Page {number}: lignes de texte superposées.')
        text = texts[-1]
        if '\ufffd' in text or re.search(r'</?(?:font|table|div|span)\b', text, re.I):
            issues.append(f'Page {number}: balise brute ou caractère invalide affiché.')
        if len(words(text)) < 3:
            issues.append(f'Page {number}: page vide.')
        target = preview_dir / ('page-' + str(number) + '.png')
        page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).save(target)
        target.chmod(0o600)
        previews.append(str(target))
    if min_font < 8.7:
        issues.append('Police du corps de document trop petite.')
    source_text = '\n'.join(block_text(block) for block in blocks)
    # Long URLs may split inside a word when rendered. Validate their complete
    # clickable destinations separately; ordinary content still uses word counts.
    link_text = '\n'.join(block_text(block) for block in blocks if block['kind'] != 'code')
    expected_links = set(re.findall(URL_PATTERN, link_text))
    actual_links = {link['uri'] for page in pdf for link in page.get_links() if link.get('uri')}
    missing_links = expected_links - actual_links
    if missing_links:
        issues.append('Liens sources absents ou incomplets : ' + ', '.join(sorted(missing_links)))
    expected = Counter(words(re.sub(URL_PATTERN, '', source_text)))
    # A word can wrap across several spans or pages. Word counters misclassify
    # e.g. "node-inspect-debugger" as lost. Match each complete source cell/item
    # in reading order, ignoring whitespace only; omissions and duplicates fail.
    actual = layout_text(''.join(body_texts))
    cursor = 0
    missing = Counter()
    for block in blocks:
        for unit in content_units([block]):
            wanted = layout_text(unit if block['kind'] == 'code' else extracted_source(unit))
            if not wanted:
                continue
            found = actual.find(wanted, cursor)
            if found < 0:
                missing.update(words(unit))
            else:
                cursor = found + len(wanted)
    # Whitespace-insensitive prose checks are insufficient for executable source.
    # Each nonblank source line must survive in order, including leading spaces.
    actual_lines = '\n'.join(body_texts).splitlines()
    line_cursor = 0
    code_lines = 0
    for block in blocks:
        if block['kind'] != 'code':
            continue
        for line in block['text'].expandtabs(8).splitlines():
            if not line.strip():
                continue
            wanted = line.rstrip()
            code_lines += 1
            found = next((n for n in range(line_cursor, len(actual_lines)) if actual_lines[n].rstrip() == wanted), None)
            if found is None:
                issues.append('Indentation ou ligne de code non conservée dans ' + block['id'] + '.')
                break
            line_cursor = found + 1
    if missing:
        issues.append('Contenu source manquant dans le PDF : ' + ', '.join(list(missing)[:12]))
    report = {
        'ok': not issues,
        'pages': len(pdf),
        'minimum_body_font_pt': round(min_font, 2),
        'source_blocks': len(blocks),
        'source_words': sum(expected.values()),
        'missing_source_words': dict(missing),
        'issues': sorted(set(issues)),
        'source_links': len(expected_links),
        'missing_source_links': sorted(missing_links),
        'code_lines_checked': code_lines,
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'previews': previews,
        'renderer_version': VERSION,
    }
    pdf.close()
    return report
