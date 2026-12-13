"""Host tools bridge — permet à kchat d'exécuter des commandes système contrôlées.
Exposé sur le port 9122, derrière le même auth que le sandbox (port 9121)."""

import json
import logging
import re
import shlex
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
import secrets

import account_tools as account

logger = logging.getLogger('kchat.host_tools')


# ─── Whitelist des commandes autorisées ───
ALLOWED_COMMANDS = {
    'rocm-smi': {
        'desc': 'Status des GPU AMD',
        'args_regex': None,  # aucun argument (output complet)
    },
    'rocm-smi-gpu': {
        'desc': "Status d'un GPU spécifique",
        'args_regex': r'^--show ([0-3])$',
    },
    'pip-list': {
        'desc': 'Liste des paquets pip du venv',
        'args_regex': None,
    },
    'pip-show': {
        'desc': 'Infos sur un paquet pip',
        'args_regex': r'^[A-Za-z0-9_\-]+$',
    },
    'system-info': {
        'desc': 'Infos système (OS, CPU, RAM, disk)',
        'args_regex': None,
    },
    'env-check': {
        'desc': "Variables d'environnement utiles",
        'args_regex': r'^(CUDA|ROC|PYTHON|VIRTUAL|HERMES|DISPLAY|WAYLAND|XDG) *$',
    },
    'processes': {
        'desc': 'Processus consommateurs de RAM/CPU',
        'args_regex': None,
    },
    'disk-info': {
        'desc': 'Usage disque',
        'args_regex': None,
    },
}

# Timeout par commande (secondes)
TIMEOUTS = {
    'rocm-smi': 10,
    'rocm-smi-gpu': 10,
    'pip-list': 10,
    'pip-show': 5,
    'system-info': 5,
    'env-check': 5,
    'processes': 10,
    'disk-info': 10,
}

KEY = Path('/home/arnaud/HERMES/kchat-data/tools-bridge.key')
MAX_INPUT = 5000
MAX_OUTPUT = 200_000


@asynccontextmanager
async def lifespan(app):
    logger.info('Host tools bridge started')
    yield
    logger.info('Host tools bridge stopped')


app = FastAPI(docs_url=None, openapi_url=None, lifespan=lifespan)


def authorize(request):
    if request.client.host != '127.0.0.1':
        raise HTTPException(403, 'Accès refusé.')
    key_text = KEY.read_text().strip()
    if not secrets.compare_digest(request.headers.get('X-KChat-Tools', ''), key_text):
        raise HTTPException(403, 'Auth refusée.')


def _run_command(cmd_name, raw_args):
    timeout = TIMEOUTS.get(cmd_name, 30)

    # --- system-info (Python, pas shell) ---
    if cmd_name == 'system-info':
        import platform
        import os

        info = {
            'os': platform.platform(),
            'python': platform.python_version(),
            'hostname': platform.node(),
            'kernel': platform.release(),
            'cpu_model': platform.processor() or 'unknown',
            'cpus': os.cpu_count(),
        }
        try:
            with open('/proc/meminfo') as f:
                mem = dict(line.split(':') for line in f)
            info['ram_total_gb'] = round(int(mem['MemTotal'].strip().split()[0]) / 1024 / 1024, 1)
        except Exception:
            info['ram_total_gb'] = 'unknown'
        try:
            st = os.statvfs('/home')
            info['disk_total_gb'] = round(st.f_blocks * st.f_bsize / 1e9, 1)
            info['disk_free_gb'] = round(st.f_bavail * st.f_bsize / 1e9, 1)
        except Exception:
            info['disk_total_gb'] = 'unknown'
        return {'ok': True, 'info': info}

    # --- env-check ---
    if cmd_name == 'env-check':
        wanted = ['CUDA', 'ROC', 'PYTHON', 'VIRTUAL', 'HERMES', 'DISPLAY', 'WAYLAND', 'XDG']
        vars_found = {}
        for prefix in wanted:
            for k, v in dict(sorted(sys.environ.items())).items():
                if k.startswith(prefix):
                    vars_found[k] = v
        return {'ok': True, 'env': vars_found}

    # --- processes ---
    if cmd_name == 'processes':
        procs = []
        try:
            for pid_path in Path('/proc').glob('[0-9]*'):
                pid = pid_path.name
                try:
                    with open(f'/proc/{pid}/status') as f:
                        status = f.read()
                    cmd = ''
                    rss_kb = 0
                    for line in status.splitlines():
                        if line.startswith('Name:'):
                            cmd = line.split(':', 1)[1].strip()
                        elif line.startswith('VmRSS:'):
                            rss_kb = int(line.split()[1])
                    if rss_kb > 50_000:
                        procs.append({'pid': pid, 'name': cmd, 'ram_mb': round(rss_kb / 1024, 1)})
                except (PermissionError, FileNotFoundError, ProcessLookupError):
                    pass
            procs.sort(key=lambda p: p['ram_mb'], reverse=True)
            return {'ok': True, 'processes': procs[:50]}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # --- disk-info ---
    if cmd_name == 'disk-info':
        disks = []
        try:
            result = subprocess.run(
                ['df', '-h', '/home', '/srv', '/tmp'],
                capture_output=True,
                text=True,
                timeout=10,
            )
            for line in result.stdout.strip().split('\n')[1:]:
                parts = line.split()
                if len(parts) >= 7:
                    disks.append(
                        {
                            'filesystem': parts[0],
                            'size': parts[1],
                            'used': parts[2],
                            'available': parts[3],
                            'use_pct': parts[4],
                            'mount': parts[5],
                        }
                    )
            return {'ok': True, 'disks': disks}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # --- pip-show ---
    if cmd_name == 'pip-show':
        pkg = raw_args
        try:
            result = subprocess.run(
                ['/home/arnaud/HERMES/.venv/bin/python', '-m', 'pip', 'show', pkg],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode != 0:
                return {'ok': False, 'error': result.stderr.strip() or 'Paquet non trouvé'}
            return {'ok': True, 'info': result.stdout.strip()}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # --- pip-list ---
    if cmd_name == 'pip-list':
        try:
            result = subprocess.run(
                ['/home/arnaud/HERMES/.venv/bin/python', '-m', 'pip', 'list'],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode != 0:
                return {'ok': False, 'error': result.stderr.strip()}
            return {'ok': True, 'output': result.stdout.strip()}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # --- rocm-smi (et variantes) ---
    if cmd_name in ('rocm-smi', 'rocm-smi-gpu'):
        args = [] if cmd_name == 'rocm-smi' else raw_args.split()
        try:
            result = subprocess.run(
                ['rocm-smi'] + args,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            output = result.stdout
            if result.stderr and result.returncode != 0:
                output += '\n' + result.stderr
            if result.returncode != 0:
                return {'ok': False, 'error': output.strip()}
            return {'ok': True, 'output': output.strip()}
        except subprocess.TimeoutExpired:
            return {'ok': False, 'error': f'Timeout après {timeout}s'}
        except FileNotFoundError:
            return {'ok': False, 'error': 'rocm-smi non trouvé (ROCm pas installé ?)'}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    return {'ok': False, 'error': 'Commande non supportée'}


@app.get('/health')
def health():
    return {'ok': True}


@app.post('/call')
async def call(request: Request):
    authorize(request)
    if int(request.headers.get('Content-Length', '0')) > MAX_INPUT:
        raise HTTPException(413, 'Requête trop longue.')

    payload = await request.json()
    cmd_name = payload.get('command')
    raw_args = payload.get('args', '')

    if not cmd_name:
        return JSONResponse({'error': 'commande requise'}, status_code=400)

    if cmd_name not in ALLOWED_COMMANDS:
        return JSONResponse(
            {'error': f'Commande inconnue: {cmd_name}'},
            status_code=400,
        )

    pattern = ALLOWED_COMMANDS[cmd_name].get('args_regex')
    if pattern and raw_args:
        if not re.match(pattern, str(raw_args)):
            return JSONResponse(
                {'error': f'Arguments invalide pour {cmd_name}'},
                status_code=400,
            )

    result = _run_command(cmd_name, raw_args)

    if 'output' in result and isinstance(result['output'], str) and len(result['output']) > MAX_OUTPUT:
        result['output'] = result['output'][:MAX_OUTPUT] + '\n... (tronqué)'
    if 'info' in result and isinstance(result['info'], str) and len(result['info']) > MAX_OUTPUT:
        result['info'] = result['info'][:MAX_OUTPUT] + '\n... (tronqué)'
    if 'disks' in result and isinstance(result['disks'], str) and len(result['disks']) > MAX_OUTPUT:
        result['disks'] = result['disks'][:MAX_OUTPUT] + '\n... (tronqué)'

    return JSONResponse(result)
