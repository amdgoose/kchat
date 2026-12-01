# Qwen3.6-35B-A3B: analytical bounds versus server measurements

> Presentation superseded by V8: predictions are primary again; historical fixed
> references are archived and no longer loaded by the UI. Users supply their own
> optional observation, which never calibrates or replaces the prediction.

Measured on 2026-12-01. The old 255.3 tok/s projection is not a measured or
validated prediction of this deployment. The screenshot's 505 tok/s number is
a simplified roofline bound; neither number should be presented as an expected
KChat speed.

## Runtime and definitions

- Qwen3.6-35B-A3B, BF16, tensor parallel 2, two MI210 connected with xGMI.
- vLLM 0.31.0+rocm723, PyTorch 2.13.0+git733fca1, HIP 7.2.53211.
- Language-model-only, TRITON_ATTN, AITER disabled, custom all-reduce disabled,
  prefix caching enabled, maximum 8 sequences and 131072 context tokens.
- Decode throughput: `(output_tokens - 1) / (last_model_token - first_model_token)`.
- KChat counter: engine output tokens divided by the entire response duration,
  including context processing, reasoning and any tools. It is not a pure
  visible-text decode counter. Streamed chunks are not treated as token counts.

## Measurements

Serial text-only engine requests on an idle server; thinking disabled,
temperature 0, seed 42, `ignore_eos=true`, 256 output tokens. One short warmup
excluded; two repetitions per context. Prompt sizes below are actual engine
usage, not the approximate target lengths used to construct the input.

| Actual input tokens | Decode tok/s, median | Engine end-to-end tok/s | First engine token |
|---|---:|---:|---:|
| 564–565 | 91.7 | 87.1 | 0.16 s |
| 4144–4149 | 89.8 | 80.2 | 0.35 s |
| 16434–16436 | 83.3 | 56.0 | 1.51 s |

For every request, the metrics deltas contained exactly one successful request
and exactly its reported generation-token count. Client decode timing agrees
with the engine's decode-time metric within 1% in these runs.

Two further real KChat turns used a disposable account, normal chat context and
generation policy, no tools, files or external deliveries. The account and its
conversations were deleted through the normal account cleanup endpoint.

| Language | Input tokens | Output tokens | KChat duration | KChat counter |
|---|---:|---:|---:|---:|
| French | 24969 | 1162 | 19.2 s | 60.5 tok/s |
| English | 24962 | 1136 | 17.6 s | 64.5 tok/s |

These are workload-specific references, not a confidence interval or a universal
calibration. The public JSON contains all seven controlled engine runs, including
the excluded warmup, and sanitized KChat numeric results. No human conversation,
account identifiers, credentials or generated user content are published.

## Why the analytic projection differs

Reproducing the screenshot with 4096 input tokens, batch 1, the catalogue model
and two MI210 gives:

- Simplified ideal bound: 504.97 tok/s.
- Simplified projection: 255.28 tok/s, or 3.917 ms per token.
- Its assumed memory time: 2.829 ms; matrix compute time: 0.059 ms.
- Its assumed communication cost: 0.488 ms; other sequential cost: 0.600 ms.
- Measured engine decoding near this context: about 11.13 ms per token.

The formula uses `max(total_memory_time, total_compute_time)` plus assumed
communication and overhead. Real inference executes a sequence of kernels;
small GEMMs, routed experts, normalization, state updates, launch/scheduling and
collective costs cannot all be represented by one bandwidth efficiency and one
matrix-compute efficiency. The critical-path time of sequential heterogeneous
kernels need not equal a global roofline estimate. The hardcoded 0.6 ms and link
latencies were assumptions, not fitted measurements of this deployment.

A separate isolated microbenchmark exercised the installed packed GDN recurrent
decode kernel, one TP=2 rank, 30 independent layer states, FP32 state, BF16 input,
8 key heads and 16 value heads of dimension 128. Five HIP-graph timing samples
gave a median 0.0509 ms for the 30 recurrent updates at batch 1; batch 4 gave
0.3193 ms. This excludes convolution, projections, normalization, MoE, full
attention, collectives and CPU scheduling. It is not a profile of full-model
DeltaNet execution and cannot establish the exact attribution of the remaining
latency. Do not assign the whole gap to DeltaNet.

A separate representative torch.distributed/RCCL graph microbenchmark failed to
complete and was stopped. Its dedicated processes were cleaned up and a real
engine request passed afterwards. No communication timing was inferred from it;
the actual vLLM collective path still needs its own isolated profiler run.

Checkpoint header inspection confirms 35,951,822,704 BF16 stored parameters:
32,212,254,720 routed experts; 446,571,248 vision; 844,640,768 auxiliary MTP;
508,559,360 input embedding; 508,559,360 output head; other components comprise
the remainder. Full checkpoint residency, deployed language-only residency,
weights touched per token and arithmetic work are different quantities. The
simulator's shared 2B assumption must not be interpreted as measured routing.

During controlled checks, there were no pending engine requests or preemptions.
The hardware reported xGMI links, 1700 MHz core clocks and approximately
43–51 °C core/junction temperatures on GPU 0/1 during load. No evidence in these
checks points to thermal throttling or a service leak as the explanation.
No inference service, model, GPU allocation or runtime configuration was changed.

## Presentation change

For the matching Qwen3.6 BF16 / 2 MI210 / xGMI / batch 1 preset, show the measured
engine and KChat reference tables first and close the analytical metrics by
default. Users can still inspect the calculation, its assumptions, memory,
roofline and scaling studies. References have an explicit date and runtime.

Measurements stay fixed when context/output controls change; they do not predict
the selected scenario, interpolate, extrapolate or become a universal efficiency
factor. Other models, precision, TP, batch, topology and manual architecture/GPU
changes do not acquire a measured badge. The fourth speed demo uses the nearest
measured reference context and labels that context, rather than silently showing
the old theoretical projection as the server's speed.

Invalid memory/context/link/TP configurations continue to show no achievable
headline throughput or timings. Generic analytical estimates remain available
for other feasible models, including Olala, with their existing coverage notices.
The simplified score is labelled as such and its limiting resource is explicitly
the calculation's assumption, not a measured hardware bottleneck.

The physical formulas have not been retuned to force agreement with 60–70 tok/s.
A proper operator model requires per-kernel measurements, separate prefill and
decode profiles, explicit serial dependencies, and validation on unseen workloads
for each software/hardware combination.

Validation: 59 Node tests (53 physical + 6 measurement-contract tests), 93 KChat
profile contracts, existing frontend checks, all 172 catalogue entries, scoped
reference visibility, fixed values under control changes, four languages and
responsive layouts. The standing portrait/video/PDF/WhatsApp/language recipe is
run after deploying the static update.

The first post-deploy media run (`20261201-101206-107d266bae`) failed the exact
speech check: small Whisper transcribed the final brand as "Nividia". Independent
cached base/small recognizers retained ambiguous spellings ("Nyvidia"/"Nividia");
this does not establish whether pronunciation or recognition caused the mismatch.
That run and its artifacts remain failed, with account cleanup complete and no
external delivery attempted. One reviewed fresh full run is permitted; no speech
assertion, normalization, generated audio or production media configuration is
changed to obtain acceptance. A subsequent pass would not erase the first
attempt's speech-reliability limitation.

The reviewed second run (`20261201-101615-107d266bae`) passed greeting, portrait,
video (including the unchanged exact speech check), PDF and language. It then
failed WhatsApp: one guarded delivery record was `failed`, and the live tool
reported that the WhatsApp service was disconnected and no delivery occurred.
Authenticated bridge health independently reported `disconnected`, with an empty
queue. No further send or recipe retry was attempted. Account cleanup completed.
The standing recipe remains **FAIL / not validated**; it is not labelled PASS or
deferred. This independent bridge outage does not invalidate the simulator's
unit, browser and measured-performance checks, and no media/runtime settings were
changed by this static update. Reconnection is required before validating the
complete demonstration path. Publishing this simulator fix does not claim that
the WhatsApp path is working.
