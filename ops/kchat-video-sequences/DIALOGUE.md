# Dialogue continuity in LTX sequences

LTX still generates audio and video jointly in HD 1280×768 at 24 fps.
FilmCraft still assembles normalized seven-second clips and raw continuation
clips, preserving their 25-frame handles and six-frame audio crossfades.

The continuation contains 1.041667 seconds of preserved audiovisual context.
New dialogue must begin **after** that prefix. Describing the new sentence as
though it starts at zero can overwrite its opening words with preserved audio.
The worker transcribes the actual preceding tail and explicitly separates it
from the new script. French accents remain intact.

Speaking jobs carry `dialogue_text` (the complete intended utterance) and
`dialogue_language`. Quoted per-segment utterances are used only if their joined
words reproduce that full script; otherwise the worker divides the script
without dropping words. Both the plan and final prompts survive a resume.

Since 2026-11-22, playable videos are delivered for the user's review. Speech
verification is an offline diagnostic and never gates normal publication.
It is not run on the delivery path, so neither a transcription disagreement
nor its latency can hide the final video. Metadata records speech as unverified;
the attachment simply invites the user to review. Silence is also advisory. Unreadable/truncated files, wrong format,
cancelled work, ownership and quota failures remain technical errors.

The optional blind CPU Whisper diagnostic compares the script.
Punctuation and case do not affect word comparison; accents are preserved.
French/English homophones may pass only when their complete G2P phoneme lists
are identical, with no fuzzy distance or omitted phonemes. A cached CPU
Whisper large-v3-turbo provides a second blind check if necessary. The requested
script is never supplied as an ASR prompt. A mismatch is a diagnostic, not the
user's verdict. Other language codes use exact words. A past quality rejection
with a complete final file can be recovered on the owner's status/resume call,
without rerendering; publication remains idempotent and owner-scoped.

Default speech is relaxed, about 150–170 words/minute, with brief punctuation
pauses and roughly 17–19 words per seven-second segment when the model writes
the script. Human verbatim scripts remain intact; do not cut or paraphrase them
to satisfy a pace target. Audio and video are generated together; no separate
TTS track or one-sided audio speed change is introduced.

New speaking jobs also preserve a clean original PNG reference. The provided source image
is used when available; otherwise a sharp frame is chosen once from the first
clip. Its saved hash is immutable on resume. Native Retake keeps the previous
25 audiovisual context frames, while an original-image keyframe guides each
new segment. Existing admitted legacy plans keep their original API/cache keys.

An experimental continuous XTTS soundtrack was rejected: although it reproduced
the script, frozen-audio LTX retake degraded lip synchronization. No XTTS voice,
model-service or LTX-format change belongs to this deployment.

Controlled 14-second sample, 2026-11-21:

- Original LTX speaker used as audiovisual context, no replacement TTS.
- Entire script confirmed by blind Whisper large-v3-turbo word comparison.
- SyncNet offset −40 ms before/around/after the join, confidence ≥6.61;
  a deliberately introduced 400 ms shift was detected.
- ECAPA cosine between halves 0.8398 (a similarity, not a probability).
- 336 frames, 1280×768, 24 fps, FilmCraft montage.
- Original swallowed-word segment rejected by the same dialogue checker.

Full runtime evidence and media are private experiments, not committed here:
`/home/arnaud/HERMES/experiments/ltx-dialogue-fix-20261121`.

Deployed validation, 2026-11-21:

- Real KChat request: 14 seconds, including an explicit join at seven seconds;
  complete French script and accents preserved, one final attachment.
- Script passed blind large-v3-turbo exact word comparison (`turbo_words`).
- Rendering, montage and word verification: 430.76 seconds.
- Live SyncNet: stable −80 ms before/around/after the cut, −40 ms over the
  second half; all predeclared windows and the 400 ms calibration passed.
- Live ECAPA cross-half cosine 0.8381, near-cut 0.7311.
- 58 isolated tests passed. Full portrait → speaking video → PDF → language →
  WhatsApp regression passed: `20261121-221959-ab5df023a6`.
- Synthetic accounts removed; services active; update regression timer restored.
