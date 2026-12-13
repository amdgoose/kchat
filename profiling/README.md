# KChat GPU profiling

Opt-in controls are visible only to the three verified accounts listed in `gpu_profiling.EMAILS`. Every operation is also checked by the server, reports belong to their initiating account, and activation grants one capture for five minutes. Loading, reopening or closing the dialog never starts profiling.

## Modes

* **rocprofv3 trace:** arm a 3, 5 or 10 second capture, close the dialog and send a normal message. It records kernel and HIP CPU timelines on both actual TP workers. It does not infer FLOPs or HBM traffic from these traces.
* **Full roofline:** the button waits for current KChat responses, temporarily pauses chat admission and runs a supervised maintenance job. The job measures AMD empirical reference ceilings separately on GPUs 0/1, then replays an identical request after kernel warm-up (prefill and decode included; prefix-cache reuse is not assumed) through three fresh instances of the same BF16/TP2 engine. Every pass uses the complete native gfx90a roofline counter group. The model is restored automatically before the job finishes, including after cancellation or an error. Initial loading, three restarts, empirical benchmarks and final restoration take several minutes; the selected seconds apply to each capture, not the complete maintenance.

Images/video on GPUs 2/3 are outside this workflow. There is no model download, quantization change or automatic benchmark on login.

## Runtime dependencies and reproducibility

The active Qwen4 runtime is pinned to image `vllm/vllm-openai-rocm@sha256:2cffe55386c86a93924b65bb33eb200019f336e62b300db4b3a35ce49343be48`, vLLM 0.35.0rc1.dev597+g2ef14f90f, Python 3.14 and ROCm 10.1.0. It uses its native rocprofv3/SDK 1.4.1 (7da43026e4f2), plus the existing scoped register 0.7.0 Kineto deferral. It does **not** load the old private SDK 1.5.2 collector: that collector requires a newer libstdc++ than the Qwen4 image supplies. Runtime selection is strict by pinned image, primary model alias, BF16 format, TP2 and the actual worker SDK library.

The legacy Qwen3.6 pinned image ending in `749f6f3f944f12af49966ac523c1f8573e4b229594b541954bd5f879b4496b1f`, Torch 2.13 and HIP 7.2.3 remains supported with the older private SDK setup below. Compute Profiler's native offline analysis and empirical peak microbenchmark stay isolated in their original tool environments. Do not mix the legacy SDK path into the Qwen4 library search path. HSA startup resolves `ROCM_PATH` for the wheel layout and falls back to `/opt/rocm` for the legacy image.

The ready manifest is tied to the validated engine configuration SHA256. A changed configuration disables new capture until revalidated. Controls stay off by default. See [Qwen4 hardware validation](VALIDATION-20261213-QWEN4.md) for trace, numeric counter, three-pass roofline, restoration and idle-overhead results.

Legacy build details and the shared offline analysis environment:

* ROCm Compute Profiler 3.4.0, installed under `/opt/rocm`; its Python dependencies run from `/home/arnaud/HERMES/.profilers/compute-7.2`, with **pandas==2.3.3**. Pandas 3 is incompatible with its native analyzer.
* rocprofv3 / rocprofiler-sdk **1.5.2**, rocprofiler-register **0.7.0**, built from [ROCm/rocm-systems commit 427bfd460436bc6d0d0f3995ff62db73d340ab44](https://github.com/ROCm/rocm-systems/tree/427bfd460436bc6d0d0f3995ff62db73d340ab44), installed to the private cache prefix `kchat-profiler/sdk-next`. This is a pinned development revision, not the image's bundled SDK 1.3.2.
* Apply `register-kineto-compat.patch` to that revision before building register (`git apply --check --unidiff-zero` then `git apply --unidiff-zero`; the patch intentionally contains no whitespace-only context lines). The patch defers automatic discovery of an otherwise idle **libtorch_cpu Kineto** client only when `KCHAT_ROCP_DEFER_KINETO=1`, attachment is requested, and no explicit tool was selected. Explicit profiler tools and every other client retain upstream behavior. This avoids Kineto claiming the SDK before a later requested attachment. No SDK safety assertions are removed.
* Build inside a separate CPU-only instance of the same image, with CMake, Clang and ROCm headers from that image. Build dependencies: libdw-dev, libsqlite3-dev, libzstd-dev, liblzma-dev, libnuma-dev, libcap-dev. Configure Release, GPU_TARGETS=gfx90a, tests/samples/benchmarks/docs off. Configure **both** projects with `CMAKE_SHARED_LINKER_FLAGS=-Wl,--build-id=sha1` and `CMAKE_EXE_LINKER_FLAGS=-Wl,--build-id=sha1`; remote attachment verifies ELF build identities. Keep vendor fmt/glog dependencies at their declared revisions (register glog v0.7.1, commit 7b134a5c82c0c0b5698bb6bf7a835b230c5638e4).

The engine's Docker command additionally uses:

```
ROCP_TOOL_ATTACH=1
ROCPROFILER_REGISTER_ENABLED=1
ROCPROFILER_QUEUE_INTERPOSITION=1
KCHAT_ROCP_DEFER_KINETO=1
ROCPROFILER_SET_ROCPROFILER_REGISTER_LIBRARY=0
KCHAT_PROFILER_PREPARE=1
VLLM_WORKER_MULTIPROC_METHOD=spawn
LD_PRELOAD=/cache/kchat-profiler/sdk-next/lib/librocprofiler-register.so.0
LD_LIBRARY_PATH=/cache/kchat-profiler/sdk-next/lib:/opt/rocm/lib:/usr/local/lib
PYTHONPATH=/cache/kchat-profiler/startup
```

Copy `sitecustomize.py` to that startup directory and mount private writable scratch at `/app/.rocprofv3`. The normal container keeps its original capability restrictions. Only each fixed collector exec gets scoped ptrace privilege, drops back to UID 1001 and targets validated workers inside the pinned container. There is no global ptrace setting change.

Install `kchat-profiler-full@.service` and `kchat-profiler-recover@.service` as **user** units and reload the user manager; do not enable instances at boot. Mark `ready.json` only after real hardware validation. No keys, account database, captures, generated reports, vendor binaries or runtime cache belong in Git.

## Measurement interpretation

Native Compute Profiler converts the v3 CSVs and joins kernel/grid/occurrence across passes. Matching cardinalities, counter presence and sample-window/contention checks are reported. Missing counters never become measured zero. Durations are instrumented and averaged across passes; the report is not normal tokens/s or a global inference-engine efficiency score.

Rooflines separate BF16, FP16, FP32, FP64 and INT8 and use the measured per-GPU HBM/L2/L1/LDS references. The native analyzer's BF16 ceiling lookup is corrected in a small offline wrapper to read its BF16 microbenchmark column rather than FP16. Empirical references are not absolute architectural maxima.

RCCL/NCCL kernels remain in timelines but are excluded from dispatch counters to prevent serializing mutually dependent collectives. Use the simple search expression `nccl|rccl|NCCL|RCCL`: adding leading/trailing `.*` causes pathological matching on very long vLLM kernel names in this SDK revision. Full roofline means the complete standard three-pass roofline set, not every available GPU counter, thread trace or PC sampling.

CSV exports and native analysis are stored in a CRC-verified ZIP, separate from private target-engine diagnostics. Captures and reports, including verified raw ZIPs, are retained without expiration until their owner explicitly deletes them. All retained captures remain listed. The 512 MiB admission limit refuses new captures when full; it never evicts existing reports. A failed or interrupted live attachment triggers a supervised normal-engine restart, and roofline maintenance has an independent ExecStopPost restoration path.

## Interactive chart

The localized legend explains logarithmic axes, measured ceiling lines and memory colors. A point aggregates calls with the same kernel name on one GPU; ALL can show four copies of that kernel, one for each memory level. Hover or keyboard focus shows the full kernel name, cumulative instrumented time, mean time per call, call count, selected-precision operations and throughput, memory traffic and bandwidth, and arithmetic intensity. Click or Enter pins the details; Escape or the close button dismisses them. Mobile cards stay inside the report dialog.

Point references preserve the original report array index across GPU and precision filters. Detail values come from the same authorized report as the chart. The SVG renderer escapes kernel text, and the client only imports a restricted vocabulary of SVG geometry and text. No capture is started by viewing an existing report; historical reports gain these interactions on page reload.

## Validation

Run `python -m unittest test_gpu_profiling test_gpu_profiler_runtime test_roofline_point_metadata`. Hardware validation additionally covers repeated trace attachments on both vLLM workers, all three counter groups, a BF16 GEMM numerical reference (`2*M*N*K`), a real full-button run and restoration, normal unprofiled decoding, browser interaction and the standing KChat portrait/video/PDF/WhatsApp/language regression. Unit tests alone are insufficient to mark the installation ready.
