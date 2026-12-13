"""FIFO admission and per-answer measurements for the single KChat web worker."""

import asyncio
import json
import time

from fastapi import HTTPException

ACTIVE_LIMIT = 3
WAITING_LIMIT = 30


def reserve(running, sid, owner):
    if sum(item.get('phase') == 'queued' for item in running.values()) >= WAITING_LIMIT:
        raise HTTPException(429, 'La file est pleine. Réessaie dans quelques instants.')
    running[sid] = {'owner': owner, 'task': None, 'phase': 'queued'}


async def admit(running, sid, events):
    previous = None
    while True:
        waiting = [key for key, item in running.items() if item.get('phase') == 'queued']
        active = sum(item.get('phase', 'active') == 'active' for item in running.values())
        position = waiting.index(sid) + 1
        if position == 1 and active < ACTIVE_LIMIT:
            running[sid]['phase'] = 'active'
            events.admitted = time.monotonic()
            return
        if position != previous:
            await events.put(
                {
                    'type': 'status',
                    'persistent': True,
                    'position': position,
                    'text': f'En attente · position {position} dans la file',
                }
            )
            previous = position
        await asyncio.sleep(0.25)


class TurnEvents(asyncio.Queue):
    def __init__(self, app, sid):
        super().__init__()
        self.app = app
        self.sid = sid
        self.started = time.monotonic()
        self.created = time.time()
        self.admitted = None
        self.first_text = None

    async def put(self, event):
        if event and event.get('type') == 'delta' and event.get('text') and self.first_text is None:
            self.first_text = time.monotonic() - self.started
        if event and event.get('type') == 'complete':
            now = time.monotonic()
            if self.first_text is None and event.get('text'):
                self.first_text = now - self.started
            metrics = event.setdefault('stats', {})
            metrics['queue_seconds'] = round((self.admitted or now) - self.started, 2)
            metrics['total_seconds'] = round(now - self.started, 2)
            metrics['first_text_seconds'] = round(self.first_text, 2) if self.first_text is not None else None
            with self.app.db() as connection:
                message = connection.execute(
                    "SELECT id FROM messages WHERE session=? AND role='assistant' AND created>=? ORDER BY id DESC LIMIT 1",
                    (self.sid, self.created),
                ).fetchone()
                if message:
                    event['message_id'] = message['id']
                    connection.execute(
                        'INSERT OR REPLACE INTO answer_metrics VALUES (?,?)', (message['id'], json.dumps(metrics))
                    )
                connection.execute('UPDATE sessions SET stats=? WHERE id=?', (json.dumps(metrics), self.sid))
        await super().put(event)
