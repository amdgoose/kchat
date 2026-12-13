"""Text-only API turns must preserve sampling and not disable the next turn's tools."""

from gateway.platforms.api_server_model_options import request_tool_choice_overrides


def test_tool_policy_is_per_request_and_preserves_nested_sampling():
    base = {"extra_body": {"temperature": 1.0, "chat_template_kwargs": {"enable_thinking": True}}}
    selected = request_tool_choice_overrides({"tool_choice": "none"}, base)
    assert selected["tool_choice"] == "none"
    assert selected["extra_body"] == base["extra_body"]
    selected["extra_body"]["chat_template_kwargs"]["enable_thinking"] = False
    assert base["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True
    assert "tool_choice" not in request_tool_choice_overrides({}, base)
    assert request_tool_choice_overrides({"tool_choice": "auto"}, base)["tool_choice"] == "auto"


def test_unrecognized_options_do_not_override_provider_policy():
    base = {"tool_choice": "auto", "extra_body": {"top_p": 0.95}}
    for options in (None, [], {}, {"tool_choice": "invalid"}, {"tool_choice": []}):
        assert request_tool_choice_overrides(options, base) is base
