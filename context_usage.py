"""Read the native session's usage anchor without changing Hermes state."""
import json
from pathlib import Path
import yaml

def context_limit(home,model=None):
    try:
        config=yaml.safe_load((Path(home)/'config.yaml').read_text()) or {}
        cfg=config.get('model') or {}
        if not isinstance(cfg,dict):cfg={'default':str(cfg)}
        override=cfg.get('context_length')
        if isinstance(override,int) and not isinstance(override,bool) and override>0:return override
        from agent.model_metadata import get_model_context_length
        value=get_model_context_length(model=model or cfg.get('default',''),base_url=cfg.get('base_url',''),provider=cfg.get('provider',''),config_context_length=None)
        return int(value) if value and value>0 else None
    except Exception:return None

def native_usage(home,native):
    from hermes_state import SessionDB
    from agent.usage_anchor import anchored_context_tokens
    path=Path(home)/'state.db'
    if not path.exists():return {}
    db=SessionDB(path,read_only=True)
    try:
        session=db.get_session(native)
        if not session:return {}
        anchor=db.get_session_model_config_value(native,'_usage_anchor',None)
        messages=db.get_messages_as_conversation(native)
        used=anchored_context_tokens(messages,anchor,charge_stale_thinking=False)
        estimated=False
        if used is not None:
            delta=messages[int(anchor['base_count']):]
            if delta and delta[0].get('role')=='assistant':delta=delta[1:]
            estimated=bool(delta)
        return {'context_used':used,'context_estimated':estimated,'model':session.get('model')}
    finally:db.close()

def snapshot(home,native=None,model=None):
    result={'context_used':None,'context_limit':None,'context_estimated':False}
    if native:
        try:
            values=native_usage(home,native)
            model=values.pop('model',None) or model
            result.update(values)
        except Exception:pass  # Unavailable/stale counters must never block a conversation.
    result['context_limit']=context_limit(home,model)
    return result
