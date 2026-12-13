"""Exact spoken-form comparison for ASR homophones, never fuzzy similarity."""

import json, sys


def sounds(text, language):
    import gruut

    # These two French determiners are indistinguishable in speech. Gruut's
    # lexicon selects /se/ for 'ses' but /sɛ/ for 'ces'; both pronunciations occur.
    # Resolve only this known spelling ambiguity, never arbitrary e/ɛ or edits.
    if language == 'fr':
        import re

        text = re.sub(r'\bces\b', 'ses', text, flags=re.I)
    result = []
    for sentence in gruut.sentences(text, lang={'fr': 'fr-fr', 'en': 'en-us'}[language]):
        for word in sentence:
            if word.is_spoken and not word.phonemes:
                raise ValueError('Unpronounceable ASR word')
            result.extend(p for p in (word.phonemes or []) if p not in ('|', '‖'))
    return result


def main():
    spec = json.load(sys.stdin)
    a = sounds(spec['text'], spec['language'])
    b = sounds(spec['heard'], spec['language'])
    print(json.dumps({'ok': bool(a) and a == b, 'expected_phonemes': a, 'heard_phonemes': b}, ensure_ascii=False))


if __name__ == '__main__':
    main()
