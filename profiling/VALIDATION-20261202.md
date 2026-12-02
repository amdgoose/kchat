# GPU profiling validation — 2026-12-02

Hardware: Qwen3.6-35B-A3B BF16, TP2, two MI210s on the existing pinned vLLM 0.31 / ROCm 7.2.3 image. No model or precision substitution. SDK/register build and compatibility patch are pinned in README.md.

* Repeated trace attachment/detachment passed on both actual model workers; the real KChat UI was used to arm captures and generate requests. Captures start disabled, consume one lease, and remain disabled after reopening.
* All three standard gfx90a roofline counter groups passed first on an isolated synthetic four-layer vLLM instance (not a quality/performance benchmark), then on the actual model through KChat's full Roofline button.
* Full model counter joins matched **9,148 / 9,148 / 9,148** eligible dispatches on GPU 0 and **8,908 / 8,908 / 8,908** on GPU 1. All 30 counter columns were present. The complete sequence, including empirical ceilings, restarts, native analysis and normal-engine restoration, took **715 seconds**.
* Each real pass replayed 425 input tokens and 8 output tokens, same prompt/seed after warm-up. All samples fit their requested five-second windows and metrics confirmed no competing requests. Prefill is included; prefix-cache reuse is not assumed.
* Numerical hardware reference: a 512×512 BF16 GEMM measured **268,435,456 operations per call**, exactly `2*M*N*K`.
* Both GPUs, BF16/FP16/FP32/FP64/INT8, and HBM/L2/L1/LDS chart selections were checked. JSON/Markdown exports and the ZIP passed; all six raw counter CSVs were retained, CRC checked, and private engine diagnostics excluded.
* Actual HTTP checks: anonymous access denied, unauthorized account hidden/denied, a second allowed account unable to read another owner's report. All three whitelist addresses are covered by unit tests. Controls/locales fr/en/es/de, mobile width and recovery of UI availability without page reload passed, with no browser page errors.

## Unprofiled decoding sanity check

Four identical 256-token requests per stage, seed 123, temperature zero, ignoring EOS. Decode excludes prefill; these small samples are not a controlled estimate of profiling infrastructure overhead.

| Stage | Median decode tokens/s |
| --- | ---: |
| Before preparation | 92.93 |
| SDK 1.5.2 infrastructure, no capture | 90.84 |
| After repeated trace detachments | 91.72 |
| Final normal engine after full-roofline restoration | 91.45 |

## Regression fixes caught during validation

The complete existing demo recipe exposed two mechanical document issues and one language issue. Document image references now accept an exact owned attachment ID plus its matching image extension, preserving the original pixels and account checks. Missing document request IDs get a deterministic owner/session/human-turn/arguments key, retaining retry idempotency. Language repair now checks later prose paragraphs and image alt text while protecting references, numbers, code and file-link names.

**43 focused profiling/document/language tests and 8 recipe/fingerprint tests passed.** The final real portrait → speaking video → one-page PDF → WhatsApp → language recipe passed, with the original portrait preserved, one document-tool call, exactly one accepted WhatsApp delivery, and cleanup complete. Final run: `20261202-113446-0dba2356d9`.

The profiling counter plan and startup code are included in the standing post-update regression fingerprint. SDK/image changes still require explicit hardware profiling revalidation; ordinary login or regression checks never activate profiling automatically.
