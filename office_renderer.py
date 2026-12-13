"""Data-only Office exports; verify the actual saved cells and paragraphs."""

from collections import Counter
import hashlib
import math
from pathlib import Path
import document_renderer as source

MIMES = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
}


def render(blocks, title, path, kind):
    path = Path(path)
    expected = []
    for block in blocks:
        if block['kind'] == 'table':
            expected.extend([block['headers'], *block['rows']])
        elif block['kind'] == 'list':
            expected.extend([[item] for item in block['items']])
        else:
            expected.append([block['text']])
    if kind == 'docx':
        from docx import Document
        from docx.shared import Mm, Pt
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        doc = Document()
        section = doc.sections[0]
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.left_margin = section.right_margin = Mm(18)
        doc.styles['Normal'].font.name = 'DejaVu Sans'
        doc.styles['Normal'].font.size = Pt(10)
        if title:
            doc.add_heading(title, 0)
        for block in blocks:
            if block['kind'] == 'table':
                table = doc.add_table(rows=0, cols=len(block['headers']))
                table.style = 'Table Grid'
                for index, row in enumerate([block['headers'], *block['rows']]):
                    added = table.add_row()
                    for cell, text in zip(added.cells, row):
                        cell.text = text
                        if index == 0:
                            for run in cell.paragraphs[0].runs:
                                run.bold = True
                    if index == 0:
                        repeat = OxmlElement('w:tblHeader')
                        repeat.set(qn('w:val'), 'true')
                        added._tr.get_or_add_trPr().append(repeat)
            elif block['kind'] == 'list':
                for item in block['items']:
                    doc.add_paragraph(item, style='List Bullet')
            elif block['kind'] == 'heading':
                doc.add_heading(block['text'], 1)
            else:
                doc.add_paragraph(block['text'])
        doc.save(path)
        reopened = Document(path)
        actual = '\n'.join(
            [p.text for p in reopened.paragraphs] + [c.text for t in reopened.tables for r in t.rows for c in r.cells]
        )
        tables = [[[c.text for c in r.cells] for r in t.rows] for t in reopened.tables]
        if tables != [[b['headers'], *b['rows']] for b in blocks if b['kind'] == 'table']:
            raise ValueError('Cellules Word différentes de la source.')
    elif kind == 'xlsx':
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = 'Document'
        rows = ([[title]] if title else []) + expected
        columns = max(map(len, rows))
        width = min(55, max(24, 110 / columns))
        for number, row in enumerate(rows, 1):
            for column, text in enumerate(row, 1):
                cell = ws.cell(number, column, str(text))
                cell.data_type = 's'
                cell.alignment = Alignment(wrap_text=True, vertical='top')
                cell.font = Font(name='Calibri', size=11)
            lines = max(
                sum(max(1, math.ceil(len(line) / max(12, width - 5))) for line in str(text).split('\n')) for text in row
            )
            ws.row_dimensions[number].height = min(409, max(20, lines * 16 + 8))
        for column in range(1, columns + 1):
            ws.column_dimensions[get_column_letter(column)].width = width
        ws.freeze_panes = 'A2'
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = 'landscape' if columns > 3 else 'portrait'
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        wb.save(path)
        reopened = load_workbook(path, data_only=False)
        sheet = reopened.active
        for number, row in enumerate(rows, 1):
            for column, text in enumerate(row, 1):
                cell = sheet.cell(number, column)
                if cell.value != str(text) or cell.data_type == 'f':
                    raise ValueError('Cellule Excel différente de la source.')
        actual = '\n'.join(str(c.value) for row in sheet for c in row if c.value is not None)
    else:
        raise ValueError('Format Office inconnu.')
    missing = Counter(source.words('\n'.join(source.block_text(b) for b in blocks))) - Counter(source.words(actual))
    if missing:
        raise ValueError('Contenu source manquant dans le fichier Office.')
    return {
        'ok': True,
        'format': kind,
        'validation_kind': 'saved_office_content',
        'source_blocks': len(blocks),
        'missing_source_words': {},
        'issues': [],
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
    }
