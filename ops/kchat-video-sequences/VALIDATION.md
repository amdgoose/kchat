# Validation — 2026-11-21

Long-video integration: **PASS**. Global portrait / speaking video / PDF / WhatsApp / language recipe: **PASS**. A passing deployment or unit suite is not treated as proof that every generated utterance is correct.

| Requested | Delivered frame size | Video frames at 24 fps | Audio joins | Result |
|---|---|---:|---:|---|
| 14 s | 1280×768 | 336 | 1 | PASS |
| 21 s | 512×768 | 504 | 2 | PASS |
| 28 s | 1280×768 | 672 | 3 | PASS |

These are actual natural-chat requests on the existing MI210 LTX service. The 21-second case uses a portrait reference crop. Generation remains HD 1280×768; only the requested reference framing is cropped at final export. Audio is 48 kHz and audible in every seven-second segment. AAC container padding stays below one video frame.

Image seams were reviewed around 7, 14 and 21 seconds. Tests cover environmental sounds, not guaranteed speaker identity, exact speech, musical phrasing or lip synchronisation across extensions. The first silent 21-second attempt and fading 28-second attempt were not accepted as successful audio tests. Stronger audio direction and early per-segment audio gates were then verified on the real failed media. No synthetic noise, repeated speech, resolution downgrade or relaxed transcription matcher was used.

50 isolated tests pass, including real chat handoff, ownership, French/English completion, duplicate attachment prevention during another reply, immediate queued cancellation, checkpoint reuse, fixed durations, silent/half-muted/missing audio rejection, and explicit mute support. The completed two-segment checkpoint replay took 0.53 s and did not modify or regenerate Studio outputs.

The final HTML player loads one copy of the 28-second file at 1280×768. Authenticated cross-account download is refused. All three deliveries pass the installed final controller, including actual reference-crop metadata. Test accounts and the dedicated editor lab were removed; media and detailed private receipts remain outside Git.

KChat API/broker/gateway were restarted after the operator became idle, with private workspaces checkpointed. Model services were not replaced. The standing full recipe was run on source version `28b4c8da32d9c6e013f1501acaa18cd2703cc28db43c6a7f321cb313b8dbce72`. Its exact speech and external delivery checks were retained.

Generation is sequential and takes several minutes in HD. Recorded wall-clock test timings include queueing and, for the first 14-second job, a montage correction/resume; they are not clean engine-speed benchmarks.
