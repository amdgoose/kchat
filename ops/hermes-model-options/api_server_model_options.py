"""Per-request model options which must not mutate provider configuration."""

from copy import deepcopy


def request_tool_choice_overrides(model_options, base):
    """Keep tool schemas stable while allowing a text-only turn."""
    if not isinstance(model_options, dict):
        return base
    choice = model_options.get("tool_choice")
    valid_choice = isinstance(choice, str) and choice in ("auto", "none", "required")
    profile = model_options.get("generation_profile")
    valid_profile = isinstance(profile, str) and profile in ("direct", "precise")
    budget = model_options.get("thinking_token_budget")
    valid_budget = type(budget) is int and 0 <= budget <= 8192
    if not valid_choice and not valid_profile and not valid_budget:
        return base
    overrides = deepcopy(base or {})
    if valid_choice:
        overrides["tool_choice"] = choice
    if valid_budget:
        overrides.setdefault("extra_body", {})["thinking_token_budget"] = budget
    if valid_profile:
        extra = overrides.setdefault("extra_body", {})
        extra.update(
            temperature=0.7 if profile == "direct" else 0.6,
            top_p=0.8 if profile == "direct" else 0.95,
            top_k=20,
            min_p=0.0,
            presence_penalty=0.0,
            repetition_penalty=1.0,
        )
        template = extra.setdefault("chat_template_kwargs", {})
        template["enable_thinking"] = profile == "precise"
    return overrides
