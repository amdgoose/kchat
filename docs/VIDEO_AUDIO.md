# Video audio intent

LTX short clips and long non-dialogue sequences use non-vocal environmental
ambience and physical sound effects by default. They do not receive the pacing,
voice or lip-sync instructions used for requested speech. Previously the short
client always appended a 150–170 words/minute instruction; the reported helmet
clip actually spoke fragments of that technical instruction.

For KChat short videos the audio intent comes from the latest owner-scoped human
message and recent human follow-ups, not from a model-supplied override. Explicit
speech requests retain the existing voice/pacing contract. Brief edits retain the
preceding speech intent; an explicit request for no voice wins. Explicit silent
video requests remove audio at export. Ambience requests retain the original
generated soundtrack, with packet-copy audio when cropping the image.

Long clips without a dialogue script receive the same non-speaking ambience
contract. Existing admitted manifests are preserved on resume. Long speaking
videos retain their verbatim dialogue plan and audiovisual continuation path.
No LTX model, format, frame rate, voice synthesizer or FilmCraft join changes.

The video request guidance distinguishes an escrimeuse (female fencer with a
wire-mesh fencing mask) from a criminal or motorcycle rider. This addresses the
subject substitution observed in the reported conversation.

Verification: 12 focused intent/export/ownership tests, five reference tests,
93 profile checks, a tool-planning probe against Qwen without executing tools,
and a real 1280×768 / 161-frame / 24 fps LTX ambient render. Blind CPU ASR with
automatic language and VAD detected speech in the old clip and no speech in the
new test clip; volume checks confirmed that the new clip retained audible sound.
This is a checked sample, not a proof that a generative model can never add voices.

`python -m unittest test_video_sound -v` runs the focused checks.
