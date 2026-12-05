# MI210 BF16 MoE profile v1

Validated for Qwen3.6-35B-A3B, BF16, tensor parallel 2 on two MI210 cards,
with vLLM 0.31.0+rocm723 image digest
`749f6f3f944f12af49966ac523c1f8573e4b229594b541954bd5f879b4496b1f`.
This is a hardware/model-specific fused-MoE launch configuration, not a
universal setting for all GPUs, models, precisions or parallel layouts.

The JSON contains 15 batch-size buckets. Ten were tuned; buckets 1, 2, 4, 8
and 8192 retain the native defaults. vLLM selects the nearest bucket.
The manifest records the immutable profile hash and runtime environment.

The 2026-12-04 isolated A/B test validated 50 tuned/default BF16 shape
comparisons on both MI210 cards with identical outputs, plus four independent
FP32-reference comparisons (relative L2 below 0.02). Full-model paired
medians improved by 1.03–2.09% depending on context, with broad intervals
and some comparable baseline drift. Do not infer a 29% model speedup from
the best individual MoE-block improvement. Deterministic quality results
were unchanged (19/24); existing arithmetic errors remain.

Deployment copies the exact JSON into the existing production cache mount
at `/cache/moe-mi210-bf16-v1` and sets `VLLM_TUNED_CONFIG_FOLDER` to it.
Persistent vLLM, Triton and Inductor caches use fresh profile-specific
directories. Caching stays enabled; the A/B lab's disable-cache flags must
not be copied to production. Weights, BF16, TP2, model context limits,
attention backend and profiler hooks remain unchanged.

Before activation, save the original production-engine command JSON,
pause the regression timer, acquire the profiling capture lock, block
new chat admissions and wait for existing conversations to finish.
Restart only the conversation engine. Verify the mounted hash, the fresh
workers' tuned-config lookup logs, readiness and profiler attach hooks.
Then reopen admissions and run the complete KChat regression once for
the new source fingerprint. Restore the timer. A failed activation must
restore the exact saved command and previous source fingerprint.

Rollback: restore the deployment's saved `production-engine.before.json`,
restart `hermes-qwen36-vllm.service`, verify readiness, then remove this
profile's active source manifest only after checking no later deployment
has replaced it. Cached artifacts may be retained for later reuse.
The deployment's private evidence stays outside the public source tree.
