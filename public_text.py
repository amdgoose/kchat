"""Keep transport media references and server paths out of public chat text."""
import re

# Recognize the prefix before a complete filename is available. A word is held
# until its whitespace boundary, so even one-character upstream chunks cannot
# disclose the first half of a path or media marker.
PRIVATE_REFERENCE = re.compile(
    r'MEDIA\s*:|data:[\w/+.-]*|file:/|sandbox:/|kchat:'
    r'|(?<![\w:/])/(?:home|srv|tmp|var|root|mnt|opt|usr|run|etc|Users|workspace)/'
    r'|(?<!\w)[A-Z]:[\\/]',
    re.IGNORECASE,
)


class PublicTextStream:
    def __init__(self):
        self.word = ''
        self.hide_line = False

    def feed(self, chunk):
        visible = []
        for char in chunk:
            if self.hide_line:
                if char == '\n':
                    self.hide_line = False
                    visible.append('\n')
                continue
            if char.isspace():
                visible.append(self.word + char)
                self.word = ''
            else:
                self.word += char
                if PRIVATE_REFERENCE.search(self.word):
                    self.word = ''
                    self.hide_line = True
        return ''.join(visible)


def public_final_text(content):
    # Media extraction must run first. Suppress the whole reference line to
    # remove Markdown wrappers and quoted filenames containing spaces as well.
    return '\n'.join(line for line in content.splitlines()
                     if not PRIVATE_REFERENCE.search(line)).strip()


def clean_attachment_markers(content,files):
    """Drop redundant opaque labels only when that exact file is attached."""
    owned={f.get('id') for f in files if isinstance(f,dict)}
    marker=re.compile(r'(?mi)^[ \t]*\[(?:VIDEO|IMAGE|AUDIO|FILE):[ \t]*([a-f0-9]{48})\][ \t]*$')
    parts=re.split(r'(```[\s\S]*?```)',content)
    for index in range(0,len(parts),2):
        parts[index]=marker.sub(lambda m:'' if m.group(1) in owned else m.group(),parts[index])
    return ''.join(parts).strip()
