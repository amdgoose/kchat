# LLM performance simulator

Public route: `/simulator` (also `/simulator/`). Navigation is beside the current
conversation title. No inference request is sent: all computation is local to the
browser and independent of accounts and model services. The first version is in
French; the KChat navigation label follows its existing four-language UI.

## Files and checks

- `static/simulator-engine-v2.js`: pure, dependency-free estimator (browser / CommonJS).
- `static/simulator-v2.js`: form validation, SVG charts, JSON import/export, timed demos.
- `static/simulator.html`, `static/simulator.css`: standalone responsive page.
- `static/simulator-nav.css`: scoped addition to the existing chat header.
- `test_simulator.cjs`: `node --test test_simulator.cjs`.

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
are editable estimates, not measurements. Other recurrent, MLA or looped models
require model-specific extensions. Neither the scheduler nor individual kernels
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

The animated comparison uses prewritten French text and illustrative fragments,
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

Configuration export is now V2; V1 imports and saved settings migrate with 100%
link efficiency, one hop and ring collectives so old manual useful-bandwidth
inputs retain their previous predictions. New preset selection is always explicit.
The V2 scripts have distinct URLs. Deploy them before replacing the HTML so
in-flight V1 page loads continue to use the unchanged V1 engine and UI scripts.

Additional tests cover directionality, topology cost, fixed latency, contention,
single-GPU invariance, bridge limits, unsupported PCIe generation, host staging,
prefill chunk latency, old-config migration and cases where extra GPUs are slower.
