"""Static REA MCP client. Runs only in one account's private container."""
import atexit
import collections
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import threading
import time
import uuid

# Explicit reviewable static surface. Session-control calls are internal.
STATIC = {
    'binary_overview', 'list_procedures', 'list_functions', 'analyze_function',
    'procedure_pseudo_code', 'procedure_assembly', 'procedure_info',
    'procedure_callers', 'procedure_callees', 'procedure_references',
    'read_function_instructions', 'search_procedures', 'resolve_containing_procedure',
    'search_strings', 'list_strings', 'list_names', 'xrefs', 'get_call_graph',
    'find_xrefs_to_name', 'inspect_native_instruction', 'address_to_file_offset',
    'list_segments', 'read_bytes',
    'search_bytes', 'inspect_native_load_image', 'inspect_native_data_type',
    'analyze_javascript_application', 'inspect_artifact', 'inspect_analysis_view',
    'trace_javascript_semantics', 'trace_application_feature',
    'inspect_managed_artifact', 'inspect_managed_members', 'inspect_managed_native_boundaries',
    'inspect_go_binary', 'inspect_rust_binary', 'inspect_wasm_artifact',
}
LOCK = threading.RLock()
CLIENT = None

def target_path(value):
    if not isinstance(value, str) or not value or '\x00' in value:
        raise ValueError('target : chemin de la cible dans /workspace requis.')
    root = Path('/workspace').resolve()
    path = (root / value).resolve()
    if path == root or not path.is_relative_to(root) or not path.exists():
        raise ValueError('La cible doit exister dans /workspace, sans lien vers un autre dossier.')
    return str(path)

class MCP:
    def __init__(self):
        self.serial = 0
        self.buffer = b''
        self.log = collections.deque(maxlen=20)
        Path('/workspace/.tmp').mkdir(exist_ok=True)
        self.proc = subprocess.Popen(
            ['/usr/local/bin/node', '/opt/rea/node_modules/rea-agents/scripts/rea.mjs', 'mcp'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd='/workspace', start_new_session=True,
            env={**os.environ, 'TMPDIR': '/workspace/.tmp'})
        threading.Thread(target=self.drain, daemon=True).start()
        try:
            self.rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                'clientInfo': {'name': 'kchat-private-rea', 'version': '1.0'}}, 30)
            self.send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
            self.tools = {}
            cursor = None
            for _ in range(20):
                page = self.rpc('tools/list', {'cursor': cursor} if cursor else {}, 30)
                self.tools.update({tool['name']: tool for tool in page['tools']})
                cursor = page.get('nextCursor')
                if not cursor:
                    break
        except BaseException:
            self.close()
            raise

    def drain(self):
        for line in iter(self.proc.stderr.readline, b''):
            self.log.append(line.decode(errors='replace')[:500])

    def send(self, message):
        self.proc.stdin.write(json.dumps(message).encode() + b'\n')
        self.proc.stdin.flush()

    def rpc(self, method, params, timeout=290):
        self.serial += 1
        serial = self.serial
        self.send({'jsonrpc': '2.0', 'id': serial, 'method': method, 'params': params})
        deadline = time.monotonic() + timeout
        while True:
            if b'\n' not in self.buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('REA a dépassé le délai ; le processus sera arrêté.')
                ready, _, _ = select.select([self.proc.stdout], [], [], remaining)
                if not ready:
                    raise TimeoutError('REA a dépassé le délai ; le processus sera arrêté.')
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError('REA a fermé sa connexion : ' + ''.join(self.log)[-900:])
                self.buffer += chunk
                if len(self.buffer) > 12 * 1024 * 1024:
                    raise ValueError('Réponse REA trop volumineuse.')
                continue
            line, self.buffer = self.buffer.split(b'\n', 1)
            if not line.strip():
                continue
            message = json.loads(line)
            if message.get('id') != serial:
                continue
            if 'error' in message:
                raise ValueError('REA : ' + str(message['error'])[:1000])
            return message['result']

    def call(self, name, arguments):
        return self.rpc('tools/call', {'name': name, 'arguments': arguments})

    def close(self):
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=5)
        except ProcessLookupError:
            pass
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            stream.close()

def stop():
    global CLIENT
    client, CLIENT = CLIENT, None
    if client:
        client.close()

atexit.register(stop)

def dispatch(args):
    global CLIENT
    action = args.get('action', 'catalog')
    if action not in ('catalog', 'describe', 'call', 'close'):
        raise ValueError('action : catalog, describe, call ou close.')
    with LOCK:
        if action == 'close':
            stop()
            return {'success': True, 'closed': True}
        try:
            if CLIENT is None or CLIENT.proc.poll() is not None:
                stop()
                CLIENT = MCP()
            allowed = {name: tool for name, tool in CLIENT.tools.items() if name in STATIC}
            if action == 'catalog':
                query = str(args.get('query', '')).lower()[:200]
                installed=json.loads(Path('/opt/rea/node_modules/rea-agents/package.json').read_text())['version']
                return {'success': True, 'version': installed, 'provider': 'ghidra',
                    'scope': 'private_account_container', 'tools': [
                        {'name': name, 'description': tool.get('description', '')[:220],
                         'required': tool.get('inputSchema', {}).get('required', [])}
                        for name, tool in sorted(allowed.items()) if not query or query in name.lower()],
                    'instruction': 'describe retourne les schémas exacts. Pour call, target est un chemin /workspace ou file un identifiant privé ; parameters contient les autres arguments. Analyse statique uniquement. Rust et Cargo sont disponibles dans le même espace.'}
            name = args.get('tool')
            if name not in allowed:
                raise ValueError('Outil statique non autorisé ou inconnu ; consulte catalog.')
            if action == 'describe':
                tool = allowed[name]
                return {'success': True, 'tool': {key: tool[key] for key in ('name', 'description', 'inputSchema')}}
            params = args.get('parameters', {})
            if not isinstance(params, dict) or len(json.dumps(params)) > 30000:
                raise ValueError('parameters doit être un objet JSON de moins de 30 Ko.')
            # Never accept an arbitrary host path embedded in a provider argument.
            # Target-free readers are bound to the supplied private target below.
            if any(key in params for key in ('path', 'target', 'file', 'output', 'output_path', 'snapshot', 'directory', 'root')):
                raise ValueError('Fournis le chemin uniquement via target au premier niveau.')
            path = target_path(args.get('target'))
            props = allowed[name].get('inputSchema', {}).get('properties', {})
            path_key = next((key for key in ('input_path', 'path', 'target', 'file', 'directory', 'root', 'application_path', 'artifact_path', 'assembly_path', 'binary_path') if key in props), None)
            if path_key:
                params = {**params, path_key: path}
            else:
                # Rebind every time: another conversation of this account may
                # have used REA in between calls. One lock owns open + query.
                opened = CLIENT.call('open_binary', {'path': path, 'provider_id': 'ghidra'})
                if opened.get('isError'):
                    return {'success': False, 'result': opened}
            result = CLIENT.call(name, params)
            report_root = Path('/workspace/rea-reports')
            report_root.mkdir(exist_ok=True)
            report = report_root / (uuid.uuid4().hex + '.json')
            report.write_text(json.dumps({'tool': name, 'target': path, 'parameters': params,
                'result': result}, ensure_ascii=False, indent=2))
            # Full evidence remains in a real file even when the chat is compact.
            raw = json.dumps(result, ensure_ascii=False)
            view = result if len(raw) <= 48000 else {'excerpt': raw[:48000], 'truncated': True}
            return {'success': not result.get('isError', False), 'result': view,
                'report_path': str(report), 'instruction': 'Preuves complètes dans report_path ; lis le rapport si nécessaire. Le résultat est une analyse, pas une validation de reconstruction. Exporte le rapport seulement si demandé.'}
        except BaseException:
            stop()
            raise
