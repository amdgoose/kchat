# Long-context TTFT experiments on MI210 (5 December 2026)

Decision: retain the existing production settings. This archive adds evidence only;
it does not enable any candidate configuration or change deployment settings.

The tests used an isolated Qwen3.6-35B-A3B BF16 TP2 engine on MI210 GPUs 2/3,
with the existing GEMV and MoE profiles. The production conversation engine on
GPUs 0/1 stayed unchanged. Media services were restored and checked afterward.
Validation records describe their state on 5 December, not a current health check.

- `batch-and-sampling/`: larger prefill budgets (16384/32768 versus 8192) did
  not improve long-context TTFT and increased pauses in an ongoing response.
  Presence penalty 1.5 was also rejected for code/numerical quality regressions.
- `scheduler/`: thresholds 2048/4096 improved the first engine token for a
  short request queued behind a large prefill. At 4096 this fell from 20.60s
  to 1.51s, but the complete short response stayed near 23.3s. Two large cold
  requests delayed the background request from 21.23s to 37.79s. Manual review
  found a new format/language failure despite an aggregate 14/20 to 16/20 score.

Start with `scheduler/bilan-ttft.txt` for the combined French report. Machine
readable reports, paired CSV comparisons and the scheduler's synthetic outputs
are included. First engine token and first visible text after reasoning are
distinct metrics. Results come from small fixed synthetic case/seed sets via the
model API, excluding KChat UI, Hermes orchestration and tool execution. They do
not establish a general quality or performance improvement.

The frozen scheduler protocol is in `scheduler/protocol/`. It requires an
independently provisioned laboratory engine at loopback port 8019, a local
tokenizer, `httpx`, `transformers`, and its original lab-key configuration.
Credentials and engine lifecycle controllers are deliberately excluded. Never
redirect the harness to production. Threshold selection is an engine startup
setting; the harness's threshold argument labels the measured configuration.

Original artifact bytes and scheduler hashes are preserved; the top-level
`SHA256SUMS.json` covers every archived file except itself. No real conversation
history, account data, credentials, weights or generated media are included.
