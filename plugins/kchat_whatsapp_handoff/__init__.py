"""Intercept a scoped delivery continuation before the legacy WhatsApp agent."""

import asyncio
import importlib
import sys

sys.path.append('/home/arnaud/HERMES/tools/kchat')
import whatsapp_handoff

importlib.reload(whatsapp_handoff)


def register(ctx):
    from gateway.platforms.base import BasePlatformAdapter

    whatsapp_handoff.init()
    previous = BasePlatformAdapter.handle_message

    async def handle(adapter, event):
        platform = getattr(getattr(event.source, 'platform', None), 'value', None)
        if platform == 'whatsapp' and getattr(adapter, '_bridge_port', None) == 3000:
            raw = getattr(event, 'raw_message', None)
            if isinstance(raw, dict) and not raw.get('isGroup') and not raw.get('fromOwner'):
                data = {**raw, 'body': event.text}
                try:
                    answer = await asyncio.to_thread(whatsapp_handoff.route, data)
                except Exception:
                    # Never let a failed forwarding lookup fall back to old secrets/history.
                    answer = whatsapp_handoff.CLARIFY if whatsapp_handoff.forwarding(event.text or '') else None
                if answer is not None:
                    await adapter.send(event.source.chat_id, answer, reply_to=event.message_id)
                    return
        return await previous(adapter, event)

    BasePlatformAdapter.handle_message = handle

    def cleanup():
        if BasePlatformAdapter.handle_message is handle:
            BasePlatformAdapter.handle_message = previous

    ctx.on_unload(cleanup)
