"""Normalize format vocabulary for routing only, never the original request."""

import re
from request_understanding import one_typo

TARGETS = ('excel', 'spreadsheet', 'workbook', 'tableur', 'classeur', 'powerpoint', 'presentation', 'diaporama')
SHORT_TYPOS = {
    'pfd': 'pdf',
    'pdff': 'pdf',
    'xslx': 'xlsx',
    'xlxs': 'xlsx',
    'ppxt': 'pptx',
    'ptpx': 'pptx',
    'pptsx': 'pptx',
}
ACTION_TYPOS = {
    'fai': 'fais',
    'cre': 'cree',
    'craete': 'create',
    'creat': 'create',
    'genrate': 'generate',
    'wrtie': 'write',
    'wrte': 'write',
    'preapre': 'prepare',
    'prpare': 'prepare',
    'genrer': 'generer',
}
PROTECTED = re.compile(r'```[\s\S]*?```|`[^`]*`|"[^"\n]*"|«[^»]*»|\bhttps?://\S+|\b\S+@\S+\b')


def normalize(text):
    def prose(value):
        # A tiny acronym such as PDG can be a real word; do not fuzz short
        # identifiers. Only a few unambiguous transpositions are accepted.
        def token(match):
            word = match.group().lower()
            prefix = value[: match.start()].strip().lower()
            if word in ACTION_TYPOS and re.fullmatch(
                r'(?:(?:please|stp|can you|could you|would you|peux-tu|peux tu|tu peux|tu me|svp|s.il te plait)\s*)*',
                prefix,
            ):
                return ACTION_TYPOS[word]
            if word in SHORT_TYPOS:
                return SHORT_TYPOS[word]
            candidates = [target for target in TARGETS if one_typo(word, target)]
            return candidates[0] if len(candidates) == 1 else match.group()

        value = re.sub(r'(?<![\w./:@-])[a-z]{3,14}(?![\w/:@-]|\.\w)', token, value, flags=re.I)
        value = re.sub(r'\b(?:power\s+point|slide\s*(?:deck|show))\b', 'pptx', value, flags=re.I)
        value = re.sub(
            r'\b(?:excel|xls|spreadsheet|workbook|tableur|classeur)\b|\bfeuille\s+de\s+calcul\b',
            'xlsx',
            value,
            flags=re.I,
        )
        value = re.sub(
            r'\b(?:powerpoint|ppt|presentation|diaporama|diapos?|diapositives?|slides?)\b', 'pptx', value, flags=re.I
        )
        return value

    result = []
    end = 0
    for match in PROTECTED.finditer(text or ''):
        result.extend((prose(text[end : match.start()]), match.group()))
        end = match.end()
    result.append(prose((text or '')[end:]))
    return ''.join(result)


def context(formats):
    if not formats:
        return ''
    lines = [
        '\n\n[REQUESTED DOCUMENT OUTPUT — derived from the current human request]',
        'Requested formats: '
        + ', '.join(formats)
        + '. Common synonyms and clear spelling mistakes have already been interpreted; do not ask for the same format again.',
        'Create and attach the real requested files. For an explicit resend of an existing result, reuse the matching real file instead of regenerating it. Keep the requested content and the selected response language. Format recognition does not authorize an external send.',
    ]
    if any(kind in formats for kind in ('pdf', 'docx', 'xlsx')):
        lines.append(
            'Use kchat_document with format pdf, docx or xlsx respectively, always with the complete content to put in the file. Spreadsheet/tableur/workbook/Excel means a real XLSX workbook, not just a Markdown table. For a table, supply a complete Markdown table including its header separator row, such as | Product | Quantity | followed by | --- | --- | and then one row per item. Use modern DOCX/XLSX extensions for colloquial doc/xls requests.'
        )
    if 'pptx' in formats:
        lines.append(
            'PowerPoint/presentation/slides/diaporama means a real PPTX. kchat_document supports only pdf, docx and xlsx: do not call it with pptx. Use the available DeckCraft presentation tools/guide or the supported presentation libraries in kchat_execute, save the .pptx under /workspace and export it with kchat_workspace. Honor any selected private PowerPoint template. Do not substitute PDF, pictures or an outline for the PPTX.'
        )
    return '\n'.join(lines) + '\n'


def spreadsheet_source(content):
    """Repair one unambiguous table syntax omission without changing cells.

    Accept rectangular pipe-separated tables missing the Markdown header
    separator. Do not infer arbitrary CSV dialects, change values or touch code.
    """
    lines = content.splitlines()
    out = []
    i = 0
    fence = None
    while i < len(lines):
        line = lines[i]
        mark = re.match(r'^\s*(`{3,}|~{3,})', line)
        if mark:
            if fence is None:
                fence = mark[1][0]
            elif mark[1][0] == fence:
                fence = None
            out.append(line)
            i += 1
            continue
        if fence or '|' not in line:
            out.append(line)
            i += 1
            continue
        group = []
        while i < len(lines) and '|' in lines[i] and lines[i].strip():
            group.append(lines[i])
            i += 1
        cells = [re.split(r'(?<!\\)\|', row.strip().strip('|')) for row in group]
        separator = len(group) > 1 and bool(re.fullmatch(r'[\s|:\-]+', group[1]))
        if (
            len(group) >= 2
            and not separator
            and 2 <= len(cells[0]) <= 6
            and all(len(row) == len(cells[0]) for row in cells)
        ):
            out.extend((group[0], ' | '.join(['---'] * len(cells[0])), *group[1:]))
        else:
            out.extend(group)
    return '\n'.join(out)
