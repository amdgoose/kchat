"""Read the native session's usage anchor without changing Hermes state."""

import json
from pathlib import Path
import hermes_yaml as yaml


def context_limit(home, model=None):
    try:
        config = yaml.safe_load((Path(home) / 'config.yaml').read_text()) or {}
        cfg = config.get('model') or {}
        if not isinstance(cfg, dict):
            cfg = {'default': str(cfg)}
        override = cfg.get('context_length')
        if isinstance(override, int) and not isinstance(override, bool) and override > 0:
            return override
        from agent.model_metadata import get_model_context_length

        value = get_model_context_length(
            model=model or cfg.get('default', ''),
            base_url=cfg.get('base_url', ''),
            provider=cfg.get('provider', ''),
            config_context_length=None,
        )
        return int(value) if value and value > 0 else None
    except Exception:
        return None


def native_usage(home, native):
    from persistence_assembly import open_persistence_reader
    from persistence.conversation.messages import ConversationRequest
    from agent.usage_anchor import anchored_context_tokens

    path = Path(home) / 'state.db'
    if not path.exists():
        return {}
    with open_persistence_reader(path) as db:
        session = db.sessions.get(native)
        if not session:
            return {}
        anchor = db.sessions.get_model_config_value(native, '_usage_anchor', None)
        messages = [
            message.as_openai_message() for message in db.messages.read_conversation(native, ConversationRequest())
        ]
        used = None
        # A resumed gateway anchor may already include its bookkeeping row in
        # the hashed prefix. Preserve that proof; exclude only unpriced metadata.
        count = anchor.get('base_count') if isinstance(anchor, dict) else None
        for projection in (messages, [m for m in messages if m.get('role') not in ('system', 'session_meta')]):
            if type(count) is int and count > 0:
                projection = projection[:count] + [
                    m for m in projection[count:] if m.get('role') not in ('system', 'session_meta')
                ]
            used = anchored_context_tokens(projection, anchor, charge_stale_thinking=False)
            if used is not None:
                messages = projection
                break
        estimated = False
        if used is not None:
            delta = messages[int(anchor['base_count']) :]
            if delta and delta[0].get('role') == 'assistant':
                delta = delta[1:]
            estimated = bool(delta)
        return {'context_used': used, 'context_estimated': estimated, 'model': session.model}


def snapshot(home, native=None, model=None):
    result = {'context_used': None, 'context_limit': None, 'context_estimated': False}
    if native:
        try:
            values = native_usage(home, native)
            model = values.pop('model', None) or model
            result.update(values)
        except Exception:
            pass  # Unavailable/stale counters must never block a conversation.
    result['context_limit'] = context_limit(home, model)
    return result
