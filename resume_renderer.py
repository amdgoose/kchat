"""Measured one-page CV layout; preserve source text and the actual portrait."""

import io, re, unicodedata
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Paragraph, Spacer, BaseDocTemplate, Frame, PageTemplate, Preformatted, KeepTogether


def normalized(text):
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()


def render(plan, blocks, path, media):
    import document_renderer as renderer

    renderer.register_fonts()
    width, height = A4
    margin = 51
    usable = width - 2 * margin
    left_width = 153
    gap = 24
    main_width = usable - left_width - gap
    section_names = (
        r'profil|experience|formation|competence|qualite|centre|interet|reference|contact|langue|certification'
    )
    count = 0
    while count < min(2, len(blocks)) and blocks[count]['kind'] == 'heading':
        if count and re.search(section_names, normalized(blocks[count]['text'])):
            break
        count += 1
    while count < len(blocks) and count < 5 and blocks[count]['kind'] == 'paragraph':
        text = normalized(blocks[count]['text'])
        if len(text) <= 130 or re.search(r'@|adresse\s*:|telephone\s*:', text):
            count += 1
        else:
            break
    header = blocks[:count]
    body = blocks[count:]
    sections = []
    section_level = min((b.get('level', 2) for b in body if b['kind'] == 'heading'), default=2)
    for block in body:
        if (block['kind'] == 'heading' and block.get('level', section_level) <= section_level) or not sections:
            sections.append({'heading': block['text'] if block['kind'] == 'heading' else '', 'blocks': []})
        sections[-1]['blocks'].append(block)

    def style(size, bold=False, color='#1d2938', space=3):
        return ParagraphStyle(
            'cv',
            fontName='DocSans-Bold' if bold else 'DocSans',
            fontSize=size,
            leading=size * 1.29,
            textColor=colors.HexColor(color),
            spaceAfter=space,
            splitLongWords=True,
            keepWithNext=bold,
        )

    def paragraph(text, s):
        return Paragraph(renderer.markup(text, path.parent / 'emoji-assets'), s)

    def height_of(p, w):
        return p.wrap(w, 10000)[1]

    def flow(p, x, y, w):
        h = height_of(p, w)
        p.drawOn(sheet, x, height - y - h)
        return y + h + p.style.spaceAfter

    header_items = []
    hx = margin + (100 if media else 0)
    hw = width - margin - hx
    for i, block in enumerate(header):
        if block['kind'] == 'heading':
            label = bool(re.match(r'^(?:curriculum vitae|cv)\b', normalized(block['text']).strip()))
            s = style(9.4 if label else 22, bold=not label, color='#586574' if label else '#172332', space=5)
        else:
            s = style(9.5, color='#465363', space=3)
        text = renderer.block_text(block)
        if block['kind'] == 'paragraph':
            text = re.sub(r'\s+(?=(?:Téléphone|Email|Date de naissance)\s*:)', '\n', text)
            text = re.sub(r'\s+(?=[📞✉📍🔗])', '\n', text)
        header_items.append(paragraph(text, s))
    header_height = sum(height_of(p, hw) + p.style.spaceAfter for p in header_items)
    top = margin + max(88 if media else 0, header_height) + 23

    def make_items(section, size, w):
        items = []
        for block in section['blocks']:
            kind = block['kind']
            if kind == 'heading':
                items.append(
                    paragraph(
                        block['text'],
                        style(
                            10.5 if block.get('level', section_level) <= section_level else size,
                            True,
                            space=5 if block.get('level', section_level) <= section_level else 3,
                        ),
                    )
                )
            elif kind == 'list':
                for text in block['items']:
                    items.append(paragraph('- ' + text, style(size, space=2.2)))
            elif kind == 'table':
                items.append(paragraph(' / '.join(block['headers']), style(size, True, space=4)))
                for row in block['rows']:
                    items.append(paragraph(' — '.join(row), style(size, space=3)))
            elif kind == 'paragraph':
                s = style(
                    size, bold='|' in block['text'] and len(block['text']) < 180, space=5 if '|' in block['text'] else 3
                )
                items.append(paragraph(block['text'], s))
            else:
                return None
        return items

    layouts = None
    for size in (10.0, 9.7, 9.4):
        for sidebar in (153, 170, 185, 210, 235):
            cursors = {'left': top, 'main': top}
            candidate = []
            for section in sections:
                side = (
                    'left'
                    if re.search(
                        r'formation|competence|qualite|reference|contact|langue|certification',
                        normalized(section['heading']),
                    )
                    else 'main'
                )
                w = sidebar if side == 'left' else usable - sidebar - gap
                items = make_items(section, size, w)
                if items is None:
                    break
                y = cursors[side]
                if y > top:
                    y += 12
                candidate.append((side, y, items))
                cursors[side] = y + sum(height_of(p, w) + p.style.spaceAfter for p in items)
            else:
                if max(cursors.values()) <= height - margin:
                    layouts = candidate
                    left_width = sidebar
                    main_width = usable - sidebar - gap
                    break
        if layouts is not None:
            break
    if layouts is None:
        # A long CV keeps its portrait and measured typography; never fall back
        # to the generic report, which displays a large illustration on page 1.
        story = []
        for section in sections:
            items = make_items(section, 10.0, usable)
            if items is None:
                items = []
                for block in section['blocks']:
                    if block['kind'] == 'code':
                        renderer.register_code_font()
                        items.append(
                            Preformatted(
                                block['text'], ParagraphStyle('cv-code', fontName='DocMono', fontSize=9.4, leading=12.5)
                            )
                        )
                    else:
                        items.append(paragraph(renderer.block_text(block), style(10.0)))
            if story:
                story.append(Spacer(1, 9))
            section_height = sum(height_of(p, usable) + p.style.spaceAfter for p in items)
            if section_height <= height - 2 * margin - 25:
                story.append(KeepTogether(items))
            else:
                story.extend(items)

        def first_page(c, doc):
            nonlocal sheet
            sheet = c
            y = margin
            for p in header_items:
                y = flow(p, hx, y, hw)
            if media:
                image = media[0]
                ratio = image['width'] / image['height']
                iw = 88 if ratio >= 1 else 88 * ratio
                ih = 88 / ratio if ratio >= 1 else 88
                c.drawImage(
                    ImageReader(io.BytesIO(image['data'])),
                    margin + (88 - iw) / 2,
                    height - margin - ih,
                    iw,
                    ih,
                    mask='auto',
                )

        def continuation(c, doc):
            c.saveState()
            c.setFont('DocSans', 9.4)
            c.setFillColor(colors.HexColor('#465363'))
            c.drawString(margin, height - margin - 12, plan['title'])
            c.restoreState()

        doc = BaseDocTemplate(str(path), pagesize=A4, title=plan['title'], author='KChat', pageCompression=1)
        doc.addPageTemplates(
            [
                PageTemplate(
                    id='first',
                    frames=[
                        Frame(
                            margin,
                            margin,
                            usable,
                            height - top - margin,
                            leftPadding=0,
                            rightPadding=0,
                            topPadding=0,
                            bottomPadding=0,
                        )
                    ],
                    onPage=first_page,
                    autoNextPageTemplate='continued',
                ),
                PageTemplate(
                    id='continued',
                    frames=[
                        Frame(
                            margin,
                            margin,
                            usable,
                            height - 2 * margin - 25,
                            leftPadding=0,
                            rightPadding=0,
                            topPadding=0,
                            bottomPadding=0,
                        )
                    ],
                    onPage=continuation,
                ),
            ]
        )
        doc.build(story)
        path.chmod(0o600)
        return True
    sheet = canvas.Canvas(str(path), pagesize=A4, pageCompression=1)
    sheet.setTitle(plan['title'])
    sheet.setAuthor('KChat')
    # Draw in source order so the PDF text layer is checked against every block.
    y = margin
    for p in header_items:
        y = flow(p, hx, y, hw)
    if media:
        image = media[0]
        ratio = image['width'] / image['height']
        iw = 88 if ratio >= 1 else 88 * ratio
        ih = 88 / ratio if ratio >= 1 else 88
        sheet.drawImage(
            ImageReader(io.BytesIO(image['data'])), margin + (88 - iw) / 2, height - margin - ih, iw, ih, mask='auto'
        )
    sheet.setStrokeColor(colors.HexColor('#d8dee5'))
    sheet.setLineWidth(0.6)
    sheet.line(margin, height - top + 11, width - margin, height - top + 11)
    for side, y, items in layouts:
        x = margin if side == 'left' else margin + left_width + gap
        w = left_width if side == 'left' else main_width
        for p in items:
            y = flow(p, x, y, w)
    sheet.save()
    path.chmod(0o600)
    return True
