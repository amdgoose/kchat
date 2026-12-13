# Source export validation — 2026-12-13

Source-only sync to amdgoose/kchat. No production service was restarted and
no model weights, user content, accounts, credentials or runtime profiles
were copied. Only the deployed application and its validated integration
sources, tests and documentation are included. Sandbox worker sources were
read from the immutable kchat-private-tools:rea-v2 image.

Checks in the exact exported checkout:

- 90 application/document/language tests passed.
- 30 profiling/runtime/retention/roofline metadata tests passed.
- 3 installation-preparation tests passed, including relocation and a
  validated, explicit target profiler email allowlist (empty by default).
- 16 LTX residency/worker/video-export tests passed without loading model weights.
- 4 native request-options tests passed.
- Frontend drop/upload/feedback tests and Markdown/streaming-prefix tests passed.
- Profiling JavaScript syntax, changed Python syntax, example TOML and
  snapshot JSON were checked. Credential/source scan returned no issues.
- The existing archived benchmark and binary-sensitive GEMV/MoE paths were
  checked unchanged. Git's staged whitespace and byte checks run before push.

The installation check initially exposed the reference server's hard-coded
profiling accounts in relocated bundles. The preparer now replaces that list
with the explicitly configured target accounts; existing TOML configs remain
compatible and default to no profiling access. This affects new bundles only,
not the live KChat allowlist.

The earlier six live French/English typo cases and their quality limits are
documented in DOCUMENT-REQUESTS.md. They were not rerun merely for this push.
No live GPU profiling or full video generation was repeated by the source sync.
