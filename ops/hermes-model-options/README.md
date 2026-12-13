# Hermes request-level model options

This is the installed KChat adapter extension used by Hermes
`gateway.platforms.api_server_model_options.request_tool_choice_overrides`.
The native API imports that function in `_create_agent`. Keep that existing
integration when updating Hermes; copying the helper without the API call site
does not enable these options.

`model_options.thinking_token_budget` accepts integers from 0 to 8192. Invalid
values are ignored. It is copied into the request extra body, leaving shared
provider configuration, `max_tokens`, tool schemas and conversation history
unchanged. The inference backend must support a configured reasoning parser.

Qwen4 now uses native `reasoning_effort=low` on ordinary thinking turns and
an 8192-token reasoning safety budget, while direct turns request
`reasoning_effort=none`. The API's native reasoning-config handling transports
that effort separately from this extra-body helper. The legacy Qwen3.6 precise
profile retains its 2048-token setting. A global 2048-token cutoff for Qwen4
was rejected and is not enabled. Visible output capacity and tools remain
independent. See `docs/TTFT-DEFAULT.md` for measured limits.

Apply `patches/hermes-api-request-model-options.patch` against the pinned
Hermes base revision as well as installing this helper. The patch contains
only the request-options import and `_create_agent` call site.

The runtime helper belongs at `gateway/platforms/api_server_model_options.py`
in the Hermes checkout. The tests belong under `tests/gateway/`. Validate with
Hermes' `scripts/run_tests.sh` and KChat's `test_ttft.py`, then run the standing
portrait/video/PDF/WhatsApp/language regression after deployment.
