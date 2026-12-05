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

KChat currently sends 2048 only for its existing `precise` generation profile
on Qwen3.6. General/default thinking is unchanged. Explicitly brief, tool-free
informational replies use the existing `direct` profile. The 512-token default
cap tested during development was rejected and is not enabled.

The runtime helper belongs at `gateway/platforms/api_server_model_options.py`
in the Hermes checkout. The tests belong under `tests/gateway/`. Validate with
Hermes' `scripts/run_tests.sh` and KChat's `test_ttft.py`, then run the standing
portrait/video/PDF/WhatsApp/language regression after deployment.
