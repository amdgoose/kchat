# LLM performance simulator

Public route: `/simulator` (also `/simulator/`). Navigation is beside the current
conversation title. No inference request is sent: all computation is local to the
browser and independent of accounts and model services. The page follows KChat's
`kchat-language` preference (French, English, Spanish, German), including charts,
help, warnings, number formatting and sample text. Its language picker updates the
same preference, and storage events synchronize changes from other KChat tabs.

## Files and checks

- `static/simulator-engine-v6.js`: pure, dependency-free estimator (browser / CommonJS).
- `static/simulator-catalog-v6.js`: source-pinned public model catalogue.
- `static/simulator-config-v9.js`: GPU/link transitions and saved-scenario reconciliation.
- `static/simulator-locale-data-v9.js`, `static/simulator-locale-v3.js`: local translations.
- `static/simulator-v9.js`: form validation, filters, SVG charts, JSON import/export, timed demos.
- `static/simulator.html`, `static/simulator-v8.css`: standalone responsive page.
- `qa/simulator-baselines/`: earlier engines, catalogues and the V7 measurement assets,
  kept only as regression baselines for the Node tests. They are not served or deployed.
- `static/simulator-nav.css`: scoped addition to the existing chat header.
- `tests/test_simulator.cjs`: `node --test tests/test_simulator.cjs` (53 tests).
- `qa/build_simulator_catalog.py`: regenerate the catalogue from the public source
  snapshot `qa/simulator-catalog-sources.json`; no model weights are needed.

Physics tests cover the 5 GB / MI210 limit (320 tok/s ideal, 224 at 70% memory
efficiency), GQA cache sizing, batching, compute limits, MoE expert union versus
resident weights, hybrid layers, TP communication/KV replication, VRAM rejection,
causal attention, prefix reuse, hidden reasoning, observed efficiency and demo timing.

## Conventions and limitations

Decimal GB and GB/s; GiB for VRAM capacity and reserves. Peaks are BF16/FP16 dense
matrix compute by default, without sparsity. Quantized weights do not automatically
increase compute throughput. Presets carry official source URLs. Q4 sizes include
illustrative metadata overhead; replace them with actual resident weight size.

Decode uses max(memory time, compute time) plus fixed sequential and TP collective costs.
Batch aggregate throughput and per-sequence throughput are reported separately.
The memory check includes all resident weights, final KV (including generated and
hidden tokens), recurrent state and a per-GPU reserve. No CPU offload is modeled.
The KV sharding factor is capped at the KV head count; excess GPUs replicate KV.

MoE expert union assumes independent uniform routing. The Qwen preset uses 10
full-attention layers out of 40; its shared-weight count and fixed recurrent state
are editable estimates, not measurements. Classic MLA can use an explicit latent
cache width replicated across TP GPUs, with distinct QK and V head dimensions.
Mixed global/local layers use separate cache spans. Specialized recurrent,
compressed, shared, indexed or auxiliary-prediction architectures still require
model-specific extensions. Neither the scheduler nor individual kernels
are simulated, so a whole-model roofline is optimistic.

Prefill is a coarse causal-attention/weight-traffic model with editable chunk size,
traffic factor and compute efficiency. Fully cached prefix tokens avoid prefill
work, but their KV remains resident and read during decode. Visible TTFT includes
fixed wait/network delay, prefill, hidden reasoning and the first visible token.
Generation latency integrates growing context using at most 64 samples.

Observed decode must be per sequence at the same initial context and batch.
Observed / ideal gives an overall apparent efficiency, not a unique memory or
compute efficiency. Values over 100% are retained and explained: assumptions may
be wrong or caching/speculative decoding may change the workload.

The animated comparison uses prewritten text in the selected language and illustrative fragments,
not an actual tokenizer. It uses elapsed animation time, supports pause/reset and
pauses when the tab is hidden. It never starts automatically or calls an AI API.
The JSON format is versioned, size-limited and validated with the same numeric
bounds as the form. Saved configurations contain no account or conversation data.

Useful future refinement: import measured prefill/decode benchmarks with framework,
kernel, actual context and TP topology; model individual operators, nonuniform MoE
routing and speculative decoding; calibrate independently on multiple workloads.

## Multi-GPU interconnects (V1.1)

Presets: PCIe 3 x16, PCIe 4 x8/x16, PCIe 5 x16, MI210 xGMI bridge,
RTX A6000 NVLink bridge, A100 and H100 NVLink/NVSwitch injection. A6000 Ampere
is included as a GPU preset to exercise its two-card bridge without assuming
compatibility with Ada or other RTX models. Known incompatible GPU/link choices
hide feasible performance figures and display an explanation. A6000 bridges are
limited to two GPUs; the MI210 xGMI preset covers a dual/quad hive, not multiple
independently connected domains. PCIe 5 is rejected for the known PCIe 4 cards.
Custom hardware remains explicitly unverified.

All communication bandwidths are **one direction**, in decimal GB/s. PCIe rates
include 128b/130b encoding overhead but exclude transaction overhead. MI210 uses
50 GB/s per direction per link; the three links are not summed into one neighbor's
path. A6000 bridge uses 56.25 GB/s per direction (112.5 bidirectional). A100/H100
NVSwitch presets use 300/450 GB/s per-direction per-GPU injection ceilings, not
per-physical-link rates. The 75/80% link efficiencies and hop latencies are editable
illustrative assumptions, never described as measurements or auto-detected values.

Effective path bandwidth = ceiling * efficiency / contention. It is not multiplied
by GPU count. A switch/fabric adds configurable hop latency without automatically
dividing pipelined bandwidth. Contention represents shared uplinks or oversubscription.
The CPU-staging path adds serialized D2H/H2D copies plus shared RAM traffic:
`2V/BW_link + 2V*GPU_count/BW_host`, then the corresponding round latencies.
This is deliberately conservative; it does not replace a NUMA/P2P benchmark.

For message M = batch * tokens * hidden_size * activation_bytes, ring all-reduce
uses critical-path volume `2(G-1)/G*M` and `2(G-1)` steps. The simple binary tree
uses `2*ceil(log2(G))*M` and `2*ceil(log2(G))` steps. The tree is a teaching model,
not NCCL/RCCL's pipelined/double-tree kernel. Collective counts and activation
precision are editable. Prefill chunks repeat latency but not the payload bytes.
Costs do not overlap with model kernels in this analytical version.

The interface shows topology sketches, aggregate communication time, communication
share of decode latency, a 1/2/4/8/16 GPU scaling curve and link comparison table.
Single-GPU results are independent of interconnect settings. An infeasible
single-GPU model has no fabricated speedup ratio. GPU scaling does not model
pipeline parallel, replicated inference workers or mixed multi-domain links.

Configuration export is now V3; V1 imports and saved settings migrate with 100%
link efficiency, one hop and ring collectives so old manual useful-bandwidth
inputs retain their previous predictions. New preset selection is always explicit.
V2 imports preserve their link settings. The V3 scripts have distinct URLs. Deploy
all new assets before replacing the HTML; retain the unchanged V1 and V2 scripts
for in-flight page loads. No model-service or web-service restart is required.

Additional tests cover directionality, topology cost, fixed latency, contention,
single-GPU invariance, bridge limits, unsupported PCIe generation, host staging,
prefill chunk latency, old-config migration and cases where extra GPUs are slower.

## Expanded catalogue and localization (V3, checked 2026-11-27)

172 entries across 28 families, sorted by resident parameter count, with text,
family and size filters. This is a broad selection, not an exhaustive inventory.
Includes Olala / OVH, Mistral, Qwen, DeepSeek, GLM, Kimi, MiniMax, Hunyuan, ERNIE,
Step, Seed, InternLM, Yi, Baichuan, EXAONE, Solar, Sarvam, LLM-jp, Llama, Gemma,
Phi, SmolLM, Granite, OLMo, Nemotron, Liquid, GPT-OSS and Falcon.

Official HF configuration URLs are pinned to commit SHAs. Parameter counts use
official safetensors metadata. Tied embedding aliases are subtracted only when
both tensor names were verified in the safetensors header/index (Qwen3 0.6B/1.7B).
Verification reads metadata and bounded HTTP Range headers, never weight payloads.
Gated configurations that were inaccessible remain metadata-only entries.
MoE active/shared counts are editable approximations derived from expert matrices,
not published benchmark claims. Full checkpoints can include auxiliary prediction
weights; these entries carry an explicit approximation warning.

81 of the added entries have partial architecture coverage (◇). Throughput,
TTFT, roofline, memory and observed-efficiency estimates are available by default,
with adjacent warnings that cache, state, active parameters and non-matrix costs
may be incomplete. Thirteen metadata-only entries have a stronger very-rough
estimate warning because their architectural configuration was unavailable.
Changing precision alone retains coverage warnings. Support for kernels,
quantization formats and software must still be verified.

12 GPU profiles, adding MI325X, Radeon AI PRO R9700, Strix Halo, Gorgon Halo,
B200 HGX and B300 HGX. R9700 uses 191 TFLOPS FP16 dense matrix compute, not its
sparse figure. Halo profiles count GPU FP16 compute, never NPU TOPS; memory is
shared CPU/GPU RAM, with illustrative 32/48 GiB reserves to adjust to actual UMA/OS
allocation. Multi-APU network clusters are outside this PCIe/NVLink model.
B200/B300 are HGX scenarios (180/270 usable GiB, 7.7 TB/s, 2250 dense BF16 TFLOPS),
not GB300 NVL72. Exposed capacity depends on SKU/ECC; use the actual available
capacity. Blackwell NVLink 5 uses 900 GB/s per-direction per-GPU fabric injection,
not the 1.8 TB/s bidirectional sum. Every profile links to its official source.

All results are explicitly labeled uncalibrated analytical projections. KChat's
response footer includes prefill, possible reasoning, tools, queue/network and
generation time. It is not directly comparable with initial-context decode.
A measured 60 tok/s end-to-end rate must not be silently fitted as decode speed.
Use a matching decode measurement to infer apparent efficiency.

53 unit checks retain the V2 physics and migration tests, adding catalogue/source
integrity, tied embeddings, automatic warning-only projections, mixed local/global cache, MLA
replication, dense GPU ceilings and four-language dictionaries. Browser QA covers
filters, all new GPUs, four languages at 375/390/768/1440 px, persistence, cross-tab
sync, charts, timed demos, imports/exports and the production CSP. The standing
KChat portrait/video/PDF/WhatsApp/language regression is run after deployment.

## Known Qwen hybrid profiles (V4)

The expanded catalogue incorrectly blocked Qwen3.5-35B-A3B and Qwen3.6-35B-A3B
even though the legacy KChat preset already projected this decoder. These two
reviewed profiles now show text-only analytical throughput without manual opt-in.
The override validates the source configuration's 40-layer structure: ten global
attention layers and thirty Gated DeltaNet layers, with the expected head/expert
dimensions. Other catalogue profiles, including Olala, retain their coverage
metadata; V5 uses it for warnings rather than an architecture gate.

Fixed per-sequence state estimates thirty FP32 recurrent matrices of shape
32 × 128 × 128 plus BF16 convolution history of shape 8192 × 4. This gives
0.0604248046875 GiB. It is independent of context length and scales with batch;
only the ten global-attention layers accumulate growing KV cache. The 2B shared
weight hypothesis is retained from the legacy preset; active weight traffic is
derived consistently from the stored total and 8-of-256 expert routing. These
remain editable analytical assumptions, with no new hardware measurements.

All checkpoint weights still count toward residency. Vision-encoder prefill,
MTP/speculative decoding and kernel-specific recurrent operation costs are not
claimed to be accurately modeled. A full BF16 checkpoint still exceeds one
MI210's capacity with runtime overhead; Q4 or two MI210s can yield a feasible
scenario. Architecture support and memory feasibility are checked separately.

Saved/imported V3 configurations that still contain these profiles' original
state/active/shared defaults receive the corrected defaults, provided their
architectural shape is unchanged. GPU count, precision, context and manual model
overrides are retained. The JSON schema stays V3; unique V4 script URLs prevent
mixed engine/UI loads, and legacy V1–V3 assets remain available.

Source configurations: [Qwen3.5-35B-A3B](https://huggingface.co/Qwen/Qwen3.5-35B-A3B/blob/2508b2437e382c605eb0fc52b83f5545960f6b4a/config.json),
[Qwen3.6-35B-A3B](https://huggingface.co/Qwen/Qwen3.6-35B-A3B/blob/345d467b117d1fd5eda9b879a5988de9ae5f47a7/config.json).
Reference implementation: [Transformers Qwen3.5](https://github.com/huggingface/transformers/blob/main/src/transformers/models/qwen3_5/modeling_qwen3_5.py).

## All-model projections with coverage warnings (V5)

All 172 presets now show positive finite tokens/s estimates without a checkbox,
including Olala. The numerical formulas and catalogue values are unchanged from
V4. This removes the architecture gate; it does not create a benchmark or imply
that the generic analytical formulas fully represent specialized architectures.
The coverage label and warnings appear above the metrics, in model information,
in the warnings panel and beside approximate memory/observed-efficiency outputs.
Architecture-specific reasons remain visible and editable assumptions are retained.

V5 initially left hypothetical rates/timings in the headline for memory/context/
link failures. This was misleading despite the warning. V6 supersedes that
presentation: infeasible headline metrics are unavailable, and a closed sizing
detail is the only place that exposes a hypothetical TPS/TPOT calculation. Such
calculations do not predict CPU/RAM offload performance. Scaling/context/batch
curves and hardware tables omit infeasible points; empty series show a reason
instead of an arbitrary empty numeric axis. The fourth text demo is disabled for
an infeasible configuration. The independent 2/50/200 tok/s examples remain usable.

The deprecated allowApproximation field remains accepted for V1–V3 saved/imported
JSON and normalizes to 1. A stored zero cannot re-enable the old architecture
gate. Existing Qwen saved-profile migrations, explicit manual overrides, chosen
GPU count, quantization and context remain intact. V5 engine, UI and translation
data use unique URLs; the V4 catalogue and V3 translation runtime are reused.
Legacy V1–V4 scripts remain unchanged for in-flight pages.

The all-model audit checks every selector entry on two MI210s, verifies a visible
numeric score, its coverage warning when needed, and the feasibility warning for
every incompatible/over-capacity scenario. Olala is also checked on one MI210,
including reopening an old opt-out save. Browser checks cover FR/EN/ES/DE warning
translations, charts, demos, imports and 375/390/768/1440-pixel layouts. Unit checks
confirm numerical parity with V4 and separate architecture coverage from feasibility.

## Physical feasibility and cache audit (V6)

The headline reports no TPS, TPOT, first-token delay or completion time when
weights + final cache + recurrent state + reserve do not fit each GPU. The same
applies to context overflow, incompatible interconnects and incompatible basic
tensor partitions. This is independent of coverage: partial architectures such
as Olala still show an approximate headline estimate when the modeled constraints
are satisfied. No offload speed or runtime/kernel availability is invented.

GLM-5.3 was incorrectly using expanded generic KV instead of its documented
latent cache geometry. The parser now reads 512 latent elements + 64 positional
elements, replicated across TP ranks, and a 256-element QK head. With the default
4096 input + 256 output tokens, this base cache is approximately 0.364 GiB rather
than 15.54 GiB. The indexer and operator execution costs remain approximate. The
default FP8 storage scenario still needs roughly 722.64 GiB for resident weights
and about 727.01 GiB including this cache and the 4 GiB reserve on one GPU. A
64 GiB MI210 cannot execute it under these assumptions. MoE activation sparsity
does not make the other experts disappear from residency.

The same documented compressed-cache fields are honored for the listed classic
MLA families. Explicit Qwen3.5 GDN head, convolution and state-dtype fields now
derive fixed recurrent state for all matching source configurations, without
claiming exact kernel costs. Coverage warnings are not upgraded. Saved/imported
unchanged cache defaults migrate to the corrected fields; manual overrides are
retained. The source-pinned public snapshot remains unchanged and the catalogue
generator is reproducible without downloading weights.

Sizing advice tests candidate GPU counts from 1 to 16 against modeled memory,
basic attention-head/hidden-size partitioning, context and the selected link.
It is a planning aid, not proof that a physical cluster or software backend can
run the model. For example, 13 MI210s satisfy this GLM storage bound but not the
modeled tensor partition; the current generic-link scenario yields 16 as the
eligible count. A quad-MI210 xGMI profile cannot be silently extended to 16.

Infeasible metric cards are neutral, the status and memory overflow are warning
colors, and the memory bar marks the actual capacity boundary. Hypothetical
calculations remain in a closed sizing detail, separate from performance metrics.
Browser tests cover the exact GLM/one-MI210 screenshot scenario, 13/16-GPU cases,
old cache saves, all 172 presets, 4 languages and mobile layouts. Six additional
unit tests check full MoE residency, compressed GLM KV, all documented Qwen fixed
states, partition/link-aware sizing advice, runnable status and safe migration.
The tests validate software behavior and physical constraints; they do not
establish measured tokens/s accuracy.

GLM configuration: [official pinned source](https://huggingface.co/zai-org/GLM-5.3/blob/ba32f8c19c8738e2c57c71798c601d477a7bf844/config.json).


## Prediction and optional comparison (V8)

The main throughput, TPOT, TTFT and response duration are analytical predictions
from the selected model, GPU, links, workload and editable assumptions. They stay
visible for every feasible configuration. The ideal bound is distinct from the
prediction including the selected efficiencies and overheads. Infeasible memory,
context, link and basic TP configurations still show no achievable throughput.

The user may enter an optional observed decode throughput next to the prediction.
It shows `(observed / predicted - 1) * 100`, observed minus predicted ms/token,
the measured/predicted ratio and measured/ideal-bound ratio. These are comparison
ratios, not hardware utilization or automatic attribution of the gap to the engine.
Use the same model, precision, context, batch and decode-only timing definition.

Changing or clearing the observation never changes physical inputs, predicted
throughput/timings, comparison curves, or the fourth speed demo. Hypotheses must
be changed explicitly by the user. Both measurement input fields are synchronized
and persist/export with the ordinary simulator configuration.

The previous fixed KChat benchmark tables and their automatic speed-demo
substitution have been removed from the live simulator. Historical V7 assets (now in
`qa/simulator-baselines/`) and the [measurement audit](SIMULATOR-PERF-AUDIT-20261201.md) remain available for
reproducibility; they are not loaded, fitted or used by the V8 prediction UI.
No numerical formulas, generic efficiencies, hardware presets or architecture
profiles were retuned for this UI correction.


## GPU/link transitions and saved scenarios (V9)

Changing a GPU no longer leaves an incompatible vendor-specific link preset
active. A named link that rejects the target GPU or GPU count is replaced by a
conservative PCIe 4 x16 P2P baseline, with the whole preset applied and a visible
notice. This is an editable hypothesis, not hardware detection; select or enter
the actual fabric, bandwidth, topology and latency for the intended system.

The same reconciliation runs on saved V1/V2/V3 configuration loading, JSON
import, GPU-count changes and GPU comparison-button selection. Model, workload,
precision and personal observation stay intact. Compatible named links retain
their manual tuning; expert custom links are preserved. Incompatible link
choices are disabled for the selected GPU/count. With one GPU the link selector
is disabled and no irrelevant inter-GPU constraint is imposed.

Selecting a single-APU preset adjusts the GPU count to its documented simulator
limit with a notice. A manually entered unsupported APU cluster remains blocked.
Physical engine rules are unchanged: memory overflow, context overflow, invalid
tensor partitions and explicitly incompatible physical configurations still do
not acquire an executable prediction. GPU comparison rows show the actual count
and link used by each alternative scenario.

Validation: 69 Node tests including 144 GPU-to-GPU transition pairs; browser
reproduction of the stale MI210 bridge / MI355X screenshot; saved-state repair,
import, comparison-button selection, custom-link preservation, single-GPU/APU
behavior, four languages and responsive layouts; all 172 catalogue entries.
