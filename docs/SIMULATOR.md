# LLM performance simulator

Public route: `/simulator` (also `/simulator/`). Navigation is beside the current
conversation title. No inference request is sent: all computation is local to the
browser and independent of accounts and model services. The first version is in
French; the KChat navigation label follows its existing four-language UI.

## Files and checks

- `static/simulator-engine.js`: pure, dependency-free estimator (browser / CommonJS).
- `static/simulator.js`: form validation, SVG charts, JSON import/export, timed demos.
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

Decode uses max(memory time, compute time) plus fixed sequential and TP ring costs.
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
