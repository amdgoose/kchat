# MI210 MoE production activation — 2026-12-05

The operator authorized activation of the BF16 TP2 profile previously tested
in the isolated `moe-mi210-tuning-20261204` experiment. The live engine now
loads `profiling/moe-mi210-bf16-v1`; its config SHA256 is
`4d4370048f44c962532fd1a309fe488939b038c7688bc294eee5b6d2173ae546`.

Only the MoE config-folder environment and three profile-specific persistent
compile-cache directories changed. A structural comparison confirmed all
other production-command settings are identical. Weights, BF16, TP2,
attention backend, profiler hooks and media services were preserved.
New chat admissions were gated, all active responses and engine requests
were allowed to finish, and only the conversation engine was restarted.
The original command is retained privately for exact rollback. A supervised
post-stop recovery path restored admissions and the regression timer.

## Verification

- Mounted config hash matched the A/B-tested artifact; fresh worker logs
  confirmed its MoE configuration lookup.
- Both TP workers retained their live-profiler attach hooks.
- French, English and JSON smoke cases passed before and after deployment.
- All nine HTTP health checks passed; LTX prewarm remained ready.
- Complete KChat regression: PASS, cleanup complete, run
  `20261205-065508-39530cc7a7`, fingerprint `39530cc7a785dd8f17fb226fd0f96c649117dcafba5d52f58c228a2d2d7816a7`.
- Portrait, talking video, PDF, expected language and the authorized WhatsApp
  PDF delivery all passed. This was the version's single regression send.

## Performance and limits

A bounded production check after activation generated 256 tokens at an
exact 4096-token input. After discarding one warmup, three sequential
requests measured median decode throughput **89.64 tok/s**
and median first-token latency **0.327 s**.
These are engine-only controls, not end-to-end KChat throughput and not
a new same-day A/B comparison.

The prior seven-pair isolated A/B test showed full-model median gains of
1.03–2.09%, depending on context, with broad intervals and baseline drift.
There is no claim of a universal 29% model acceleration. Deterministic
quality remained 19/24 in both variants; existing arithmetic failures were
not repaired by launch-configuration tuning. The full demo regression
validates its own synthetic scenario, not every possible conversation.
