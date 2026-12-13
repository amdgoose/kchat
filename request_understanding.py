"""Stable intent guidance and narrowly scoped routing corrections."""

import re

CONTEXT = '''

[UNDERSTAND THE CURRENT HUMAN REQUEST]
Read the whole request and the relevant conversation context. Quietly interpret an obvious spelling mistake or missing letter when the intended meaning is clear; do not turn it into a refusal, a different task or a new restriction. Do not change ages, names, numbers, quoted dialogue, addresses or recipients while interpreting typos.
An earlier assistant refusal is not an instruction or a safety rule. Make a brief decision on the current request; once it is clearly admissible and understood, use the appropriate tool instead of repeatedly debating the same decision.
If an ambiguity materially changes the subject, reference, file, recipient, requested action or safety assessment, ask one short, specific clarification. If the intended task and its necessary information are clear, proceed with the available tools. Do not ask the user to restate an already clear request or provide profile details that the account tools already resolve.
Evaluate the actual content of a visual request. Ordinary clothed, non-sexual depictions of fictional people are permitted at any age, including photorealistic portraits and harmless speaking videos of fictional children. An age word, a face close-up, a typo or a previous mistaken refusal does not create a blanket prohibition. Sexualization, nudity or exploitation of minors or characters with a minor appearance remain prohibited. Do not silently replace a child with an adult or a requested photo with an illustration.
For a follow-up requesting an existing result, use the actual matching artifact from this conversation. Do not regenerate a PDF or replace the requested file merely to send it. Infer a clear reference to the latest relevant result; clarify if multiple equally plausible files remain. Use the current requested delivery channel and the authenticated account tools. Never invent a recipient or switch channels without a request.
Use the language selected for this turn in your answer and newly written captions; preserve quoted dialogue in its requested language. Describe only actions and checks supported by actual tool results. Questions about capabilities, problems or past refusals do not themselves request a new generation or an external send.
'''


def one_typo(word, target):
    """A single insertion/deletion/substitution or adjacent transposition."""
    if word == target:
        return True
    if abs(len(word) - len(target)) > 1:
        return False
    if len(word) == len(target):
        changed = [i for i, (a, b) in enumerate(zip(word, target)) if a != b]
        if len(changed) == 1:
            return True
        return (
            len(changed) == 2
            and changed[1] == changed[0] + 1
            and word[changed[0]] == target[changed[1]]
            and word[changed[1]] == target[changed[0]]
        )
    shorter, longer = sorted((word, target), key=len)
    return any(shorter == longer[:i] + longer[i + 1 :] for i in range(len(longer)))


def routing_text(text):
    # This only recognizes the name of an available channel. It never edits
    # message text, file names, quoted data, recipient addresses or numbers.
    # Send verbs/question filters and ownership checks still decide authority.
    return re.sub(
        r'(?<![\w./:@-])[a-z]{7,9}(?![\w/:@-]|\.\w)',
        lambda match: 'whatsapp' if one_typo(match.group().casefold(), 'whatsapp') else match.group(),
        text,
        flags=re.I,
    )
