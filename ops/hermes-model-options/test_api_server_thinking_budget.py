"""Per-request thinking limits must not mutate shared provider settings."""

from gateway.platforms.api_server_model_options import request_tool_choice_overrides


def test_budget_does_not_change_visible_cap_or_next_request():
    base = {"extra_body": {"max_tokens": 32768, "chat_template_kwargs": {"enable_thinking": True}}}
    selected = request_tool_choice_overrides({"generation_profile": "precise", "thinking_token_budget": 2048}, base)
    assert selected["extra_body"]["thinking_token_budget"] == 2048
    assert selected["extra_body"]["max_tokens"] == 32768
    assert selected["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True
    assert "thinking_token_budget" not in base["extra_body"]
    assert request_tool_choice_overrides({}, base) is base


def test_budget_option_validation_and_zero_budget():
    base = {"tool_choice": "auto", "extra_body": {"top_p": 0.95}}
    for budget in (True, "512", 1.5, -1, 8193, [], {}):
        assert request_tool_choice_overrides({"thinking_token_budget": budget}, base) is base
    assert request_tool_choice_overrides({"thinking_token_budget": 0}, base)["extra_body"]["thinking_token_budget"] == 0
