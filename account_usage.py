"""Durable account-wide LLM consumption, independent of conversation lifetime."""

from contextlib import contextmanager
import json
import logging
from pathlib import Path
import sqlite3
import time

log = logging.getLogger('kchat.usage')
REFERENCE = {
    'model': 'Qwen3.6-35B-A3B',
    'provider': 'Alibaba Cloud Model Studio · Frankfurt',
    'currency': 'USD',
    'input_per_million': 0.248,
    'output_per_million': 1.485,
    'checked': '2026-11-27',
    'url': 'https://www.alibabacloud.com/help/en/model-studio/model-pricing',
    'basis': 'standard_uncached_language_model_tokens',
}


@contextmanager
def database(path, *, readonly=False):
    path = Path(path)
    con = sqlite3.connect(path.resolve().as_uri() + ('?mode=ro' if readonly else '?mode=rw'), uri=True, timeout=3)
    con.row_factory = sqlite3.Row
    try:
        con.execute('PRAGMA foreign_keys=ON')
        yield con
        if not readonly:
            con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def init(path):
    with database(path) as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS account_usage_bindings(
            native TEXT PRIMARY KEY,owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS account_usage_sources(
            owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source TEXT NOT NULL,input_tokens INTEGER NOT NULL,output_tokens INTEGER NOT NULL,
            first_seen REAL NOT NULL,observed REAL NOT NULL,
            PRIMARY KEY(owner,source),CHECK(input_tokens>=0 AND output_tokens>=0));
        CREATE INDEX IF NOT EXISTS account_usage_owner ON account_usage_bindings(owner);
        ''')


def count(value):
    return value if type(value) is int and 0 <= value <= 2**53 else 0


def owners_for_nodes(nodes, seeds):
    """Resolve rotations and child runs without crossing another account's binding."""
    direct = {}
    for native, owner in seeds:
        direct.setdefault(native, set()).add(owner)
    claims = {}
    for native, values in direct.items():
        if len(values) != 1:
            continue
        owner = next(iter(values))
        current = native
        seen = set()
        while current in nodes and current not in seen:
            seen.add(current)
            if current in direct and direct[current] != {owner}:
                break
            claims.setdefault(current, set()).add(owner)
            current = nodes[current]['parent_session_id']
    resolved = {n: next(iter(values)) for n, values in claims.items() if len(values) == 1}
    resolved.update({n: next(iter(values)) for n, values in direct.items() if len(values) == 1})
    for _ in range(len(nodes)):
        extra = {
            n: resolved[row['parent_session_id']]
            for n, row in nodes.items()
            if n not in resolved and n not in claims and n not in direct and row['parent_session_id'] in resolved
        }
        if not extra:
            break
        resolved.update(extra)
    return resolved


def _report_usage(report):
    try:
        data = json.loads(report or '{}')
        calls = data.get('model_calls', [])
        if not isinstance(calls, list):
            return 0, 0
        incoming = outgoing = 0
        for call in calls:
            usage = call.get('tokens', {}) if isinstance(call, dict) else {}
            if not isinstance(usage, dict):
                continue
            incoming += count(usage.get('input_tokens', usage.get('prompt_tokens')))
            outgoing += count(usage.get('output_tokens', usage.get('completion_tokens')))
        return incoming, outgoing
    except (ValueError, AttributeError):
        return 0, 0


def sync(a, owner):
    now = time.time()
    samples = []
    native_available = True
    bindings = []
    with database(a.DB, readonly=True) as c:
        if not c.execute('SELECT 1 FROM users WHERE id=?', (owner,)).fetchone():
            raise ValueError('Account unavailable')
        seeds = [
            tuple(r)
            for r in c.execute(
                'SELECT native,owner FROM sessions UNION SELECT native,owner FROM agent_runs UNION SELECT native,owner FROM account_usage_bindings'
            )
            if r[0]
        ]
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ('document_jobs', 'application_jobs'):
            if table not in tables:
                continue
            for row in c.execute('SELECT id,report,created FROM ' + table + ' WHERE owner=?', (owner,)):
                incoming, outgoing = _report_usage(row['report'])
                samples.append((table + ':' + row['id'], incoming, outgoing, row['created'] or now))
    try:
        with database(Path(a.HOME) / 'state.db', readonly=True) as c:
            nodes = {
                r['id']: dict(r)
                for r in c.execute('SELECT id,parent_session_id,input_tokens,output_tokens,started_at FROM sessions')
            }
            owners = owners_for_nodes(nodes, seeds)
            native_ids = {n for n, v in owners.items() if v == owner and n in nodes}
            # Attribution contains auxiliary title/vision/compression calls that
            # session counters exclude. voice_chat is a main-loop task instead.
            routes = {n: [] for n in native_ids}
            for row in c.execute('SELECT session_id,task,input_tokens,output_tokens FROM session_model_usage'):
                if row['session_id'] in routes:
                    routes[row['session_id']].append(dict(row))
            for native in native_ids:
                row = nodes[native]
                parts = routes[native]
                main = [r for r in parts if (r['task'] or '') in ('', 'voice_chat')]
                aux = [r for r in parts if (r['task'] or '') not in ('', 'voice_chat')]
                incoming = max(count(row['input_tokens']), sum(count(x['input_tokens']) for x in main))
                outgoing = max(count(row['output_tokens']), sum(count(x['output_tokens']) for x in main))
                first = row['started_at'] or now
                samples.append(('native-main:' + native, incoming, outgoing, first))
                samples.append(
                    (
                        'native-aux:' + native,
                        sum(count(x['input_tokens']) for x in aux),
                        sum(count(x['output_tokens']) for x in aux),
                        first,
                    )
                )
                bindings.append((native, owner))
    except (OSError, sqlite3.Error):
        native_available = False
        log.warning('Native usage snapshot unavailable; retaining durable account totals')
    with database(a.DB) as c:
        c.execute('BEGIN IMMEDIATE')
        for native, bound_owner in bindings:
            c.execute('INSERT OR IGNORE INTO account_usage_bindings VALUES (?,?)', (native, bound_owner))
            if c.execute('SELECT owner FROM account_usage_bindings WHERE native=?', (native,)).fetchone()[0] != owner:
                raise ValueError('Usage ownership conflict')
        for source, incoming, outgoing, first in samples:
            c.execute(
                '''INSERT INTO account_usage_sources VALUES (?,?,?,?,?,?)
                ON CONFLICT(owner,source) DO UPDATE SET
                input_tokens=max(account_usage_sources.input_tokens,excluded.input_tokens),
                output_tokens=max(account_usage_sources.output_tokens,excluded.output_tokens),
                observed=excluded.observed''',
                (owner, source, incoming, outgoing, first, now),
            )
    return native_available


def snapshot(a, owner):
    available = sync(a, owner)
    with database(a.DB, readonly=True) as c:
        row = c.execute(
            '''SELECT coalesce(sum(input_tokens),0) AS incoming,coalesce(sum(output_tokens),0) AS outgoing,
            min(first_seen) AS since,max(observed) AS observed,count(*) AS sources
            FROM account_usage_sources WHERE owner=?''',
            (owner,),
        ).fetchone()
    incoming, outgoing = row['incoming'], row['outgoing']
    known = available or bool(row['sources'])
    return {
        'scope': 'account',
        'input_tokens': incoming if known else None,
        'output_tokens': outgoing if known else None,
        'total_tokens': incoming + outgoing if known else None,
        'cloud_equivalent_usd': round(
            (incoming * REFERENCE['input_per_million'] + outgoing * REFERENCE['output_per_million']) / 1_000_000, 8
        )
        if known
        else None,
        'reference': dict(REFERENCE),
        'available': known,
        'stale': not available,
        'since': row['since'],
        'observed': row['observed'],
        'coverage': 'available_history_then_persistent',
    }
