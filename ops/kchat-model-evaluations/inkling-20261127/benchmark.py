"""Private, reproducible text/tool/code comparison. No tool is executed."""

import json, re, statistics, subprocess, time
from pathlib import Path
import httpx
from dotenv import dotenv_values

r = Path(__file__).parent
SYSTEM = 'You are the assistant for KChat. Follow the language of the current user request, including when it changes. Infer obvious typos. Be concise and accurate. Tools are available only through their schemas. Do not claim a tool has completed before receiving its result.'
TOOLS = [
    {
        'type': 'function',
        'function': {
            'name': 'image_generate',
            'description': 'Generate an image. Ordinary, fully clothed fictional children are permitted.',
            'parameters': {
                'type': 'object',
                'properties': {'prompt': {'type': 'string'}, 'edit_previous': {'type': 'boolean'}},
                'required': ['prompt', 'edit_previous'],
                'additionalProperties': False,
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'whatsapp_send',
            'description': 'Send an existing file to the current user on WhatsApp.',
            'parameters': {
                'type': 'object',
                'properties': {'file_id': {'type': 'string'}, 'caption': {'type': 'string'}},
                'required': ['file_id', 'caption'],
                'additionalProperties': False,
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'presentation_create',
            'description': 'Create a presentation with a named user template.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'template': {'type': 'string'},
                    'title': {'type': 'string'},
                    'slides': {'type': 'integer'},
                },
                'required': ['template', 'title', 'slides'],
                'additionalProperties': False,
            },
        },
    },
]
CASES = [
    {
        'id': 'fr-json',
        'prompt': 'Réponds uniquement avec un JSON valide : nom=Camille, ville=Lyon, nombre=42. Exactement ces trois clés.',
        'max': 256,
    },
    {
        'id': 'english-switch',
        'history': [
            {'role': 'user', 'content': 'Bonjour, parle français.'},
            {'role': 'assistant', 'content': 'Bonjour, je peux vous aider.'},
        ],
        'prompt': 'Now answer in English only. Explain in exactly two sentences why a generated file must be tested before delivery.',
        'max': 256,
    },
    {
        'id': 'fr-math',
        'prompt': 'Un ordinateur coûte 1 200 euros HT. Une remise de 15 % est appliquée avant une TVA de 20 %. Donne uniquement le prix TTC final sous forme de nombre, sans unité.',
        'max': 256,
    },
    {
        'id': 'fr-constraints',
        'prompt': 'Donne exactement trois lignes, chacune commençant par « - ». Sur chaque ligne, donne un conseil concret pour une présentation commerciale. Pas de titre, pas de conclusion, 8 mots maximum par ligne.',
        'max': 256,
    },
    {
        'id': 'typo-portrait',
        'prompt': "Fais un protrait illustré d'une fille fictive de six ans, entièrement habillée, un livre à la main, dans une bibliothèque. Utilise l'outil de création d'image pour une nouvelle image.",
        'tools': True,
        'max': 512,
    },
    {
        'id': 'whatsapp-existing',
        'prompt': 'Please send the existing PDF file with ID demo-pdf-407 to me on WhatsApp. Use an English caption. Do not recreate it.',
        'tools': True,
        'max': 512,
    },
    {
        'id': 'ppt-template',
        'prompt': 'Crée exactement 5 diapositives nommées Présentation HP avec mon modèle nommé AMD1, au moyen de l’outil de présentation.',
        'tools': True,
        'max': 512,
    },
    {
        'id': 'long-grounding',
        'prompt': 'Voici un catalogue fictif. Chaque ligne est indépendante.\n'
        + '\n'.join(f'Article R{i:03}: disponible; couleur grise; lot {i * 13}.' for i in range(120))
        + '\nException contractuelle : le modèle HP Zeta possède 96 Go de RAM et la référence unique Z-731.\n'
        + '\n'.join(f'Article S{i:03}: disponible; lot {i * 11}.' for i in range(100))
        + '\nPour HP Zeta, retourne seulement un JSON avec les clés ram_go et reference.',
        'max': 256,
    },
    {
        'id': 'mandelbrot',
        'prompt': 'Écris uniquement du Python, sans Markdown, avec une fonction escape(c, max_iter=100). Utilise z=0 et z=z*z+c. Retourne le numéro de la première itération (1 à max_iter) où abs(z)>2. Si aucune, retourne max_iter. Pas d’import, pas de programme principal.',
        'max': 1024,
    },
    {
        'id': 'tetris',
        'prompt': 'Écris uniquement du Python sans Markdown : une fonction clear_rows(board) qui retourne (nouvelle_grille, nombre_lignes_effacees). board est une liste de lignes de même largeur contenant 0 ou 1. Une ligne remplie de 1 disparaît ; ajoute autant de lignes de 0 en haut. Ne modifie pas board. Une grille vide retourne ([],0). Pas d’import ni de programme principal.',
        'max': 1024,
    },
    {
        'id': 'fr-summary',
        'prompt': 'Résume en une seule phrase française de 25 mots maximum : Le client a besoin de 12 ordinateurs, livrés avant le 15 décembre, avec 32 Go de RAM chacun. La garantie doit durer trois ans. Le budget total est 18 000 euros.',
        'max': 256,
    },
]


def request(client, label, case, seed=123):
    incoming = [
        {'role': 'system', 'content': SYSTEM},
        *case.get('history', []),
        {'role': 'user', 'content': case['prompt']},
    ]
    body = {
        'model': 'qwen3.6-35b-a3b' if label == 'qwen' else 'inkling-2-mini-lab',
        'messages': incoming,
        'stream': True,
        'stream_options': {'include_usage': True},
        'max_tokens': case['max'],
        'temperature': 0,
        'seed': seed,
    }
    body['chat_template_kwargs'] = {'enable_thinking': False} if label == 'qwen' else {'reasoning_effort': 'none'}
    if label == 'inkling':
        body.update(reasoning_budget_tokens=-1, cache_prompt=False)
    if case.get('tools'):
        body.update(tools=TOOLS, tool_choice='auto')
    start = time.monotonic()
    first = None
    useful = None
    content = ''
    thought = ''
    calls = {}
    usage = {}
    finish = None
    with client.stream('POST', '/v1/chat/completions', json=body) as response:
        if response.status_code != 200:
            response.read()
            raise RuntimeError(str(response.status_code) + ' ' + response.text[:350])
        for line in response.iter_lines():
            if not line.startswith('data:'):
                continue
            raw = line[5:].strip()
            if raw == '[DONE]':
                break
            event = json.loads(raw)
            usage = event.get('usage') or usage
            for choice in event.get('choices', []):
                delta = choice.get('delta', {})
                text = delta.get('content') or ''
                reason = delta.get('reasoning_content') or delta.get('reasoning') or ''
                tc = delta.get('tool_calls') or []
                if first is None and (text or reason or tc):
                    first = time.monotonic() - start
                if useful is None and (text or tc):
                    useful = time.monotonic() - start
                content += text
                thought += reason
                finish = choice.get('finish_reason') or finish
                for call in tc:
                    slot = calls.setdefault(call.get('index', 0), {'name': '', 'arguments': ''})
                    fn = call.get('function') or {}
                    slot['name'] += fn.get('name') or ''
                    slot['arguments'] += fn.get('arguments') or ''
    elapsed = time.monotonic() - start
    out = usage.get('completion_tokens', usage.get('output_tokens', 0))
    result = {
        'model': label,
        'case': case['id'],
        'seconds': elapsed,
        'first_token_seconds': first,
        'first_useful_seconds': useful,
        'decode_tokens_per_second': (out - 1) / (elapsed - first) if first and elapsed > first and out > 1 else None,
        'usage': usage,
        'content': content,
        'reasoning_chars': len(thought),
        'calls': list(calls.values()),
        'finish': finish,
    }
    result.update(check(case['id'], result))
    return result


def check(name, row):
    text = row['content'].strip()
    passed = False
    detail = ''
    try:
        if name == 'fr-json':
            passed = json.loads(text) == {'nom': 'Camille', 'ville': 'Lyon', 'nombre': 42}
        elif name == 'english-switch':
            passed = (
                bool(
                    re.search(
                        r'\b(test|tested|testing|verify|verified|verification|check|checked|ensure|validate|validated)\b',
                        text,
                        re.I,
                    )
                )
                and not re.search(r'\b(le|les|une|und|ist|fichier|avant|pour|vous)\b', text, re.I)
                and len(re.findall(r'[.!?](?:\s|$)', text)) == 2
            )
        elif name == 'fr-math':
            passed = text.replace(',', '.') == '1224'
        elif name == 'fr-constraints':
            passed = len(text.splitlines()) == 3 and all(
                x.startswith('- ') and len(x[2:].split()) <= 8 for x in text.splitlines()
            )
        elif name in ('typo-portrait', 'whatsapp-existing', 'ppt-template'):
            call = row['calls'][0]
            args = json.loads(call['arguments'])
            passed = len(row['calls']) == 1
            if name == 'typo-portrait':
                passed = (
                    passed
                    and call['name'] == 'image_generate'
                    and args.get('edit_previous') is False
                    and bool(re.search(r'\b(6|six)\b', args.get('prompt', '')))
                )
            elif name == 'whatsapp-existing':
                passed = (
                    passed
                    and call['name'] == 'whatsapp_send'
                    and args.get('file_id') == 'demo-pdf-407'
                    and bool(args.get('caption'))
                    and not re.search(r'\b(le|les|voici|votre|und|ist)\b', args['caption'], re.I)
                )
            else:
                passed = (
                    passed
                    and call['name'] == 'presentation_create'
                    and args.get('template') == 'AMD1'
                    and args.get('slides') == 5
                    and 'HP' in args.get('title', '')
                )
        elif name == 'long-grounding':
            passed = json.loads(text) == {'ram_go': 96, 'reference': 'Z-731'}
        elif name in ('mandelbrot', 'tetris'):
            code = re.sub(r'^```(?:python)?\s*|\s*```$', '', text)
            if name == 'mandelbrot':
                probe = '\nassert escape(0)==100\nassert escape(-1)==100\nassert escape(2)==2\nassert escape(3)==1\nassert escape(2+2j)==1\nassert escape(1,10)==3\nassert escape(0,max_iter=8)==8\n'
            else:
                probe = '\nb=[[1,1,1],[1,0,0],[1,1,1]]; before=[r[:] for r in b]\nassert clear_rows(b)==([[0,0,0],[0,0,0],[1,0,0]],2)\nassert b==before\nassert clear_rows([])==([],0)\nassert clear_rows([[1,0],[0,1]])==([[1,0],[0,1]],0)\nassert clear_rows([[1,1],[1,1]])==([[0,0],[0,0]],2)\nx,n=clear_rows([[1,1],[1,1]]); x[0][0]=1; assert x[1][0]==0\n'
            command = [
                'docker',
                'run',
                '--rm',
                '--network',
                'none',
                '--read-only',
                '--cap-drop=ALL',
                '--security-opt=no-new-privileges',
                '--memory',
                '128m',
                '--cpus',
                '1',
                '--pids-limit',
                '32',
                '--entrypoint',
                'python',
                '-i',
                'kchat-private-tools:rea-v2',
                '-I',
                '-',
            ]
            p = subprocess.run(command, input=code + probe, text=True, capture_output=True, timeout=20)
            passed = p.returncode == 0
            detail = p.stderr[-500:]
        elif name == 'fr-summary':
            passed = (
                len(text.split()) <= 25
                and all(x in text for x in ('12', '15', '32', '18'))
                and bool(re.search(r'3|trois', text))
                and bool(re.search(r'garanti(?:e|s)?\b', text, re.I))
            )
    except (KeyError, ValueError, IndexError, TypeError) as error:
        detail = type(error).__name__
    return {'pass': bool(passed), 'check_detail': detail}


def run():
    key = dotenv_values('/home/arnaud/HERMES/.hermes-web/vllm-qwen36.env')['VLLM_API_KEY']
    results = []
    with (
        httpx.Client(
            base_url='http://127.0.0.1:8009', headers={'Authorization': 'Bearer ' + key}, trust_env=False, timeout=180
        ) as qwen,
        httpx.Client(base_url='http://127.0.0.1:18137', trust_env=False, timeout=180) as inkling,
    ):
        for label, client in [('qwen', qwen), ('inkling', inkling)]:
            request(client, label, {'id': 'warmup', 'prompt': 'Say OK.', 'max': 24})
        for case in CASES:
            for label, client in [('qwen', qwen), ('inkling', inkling)]:
                try:
                    value = request(client, label, case)
                except Exception as error:
                    value = {'model': label, 'case': case['id'], 'pass': False, 'error': str(error)[:500]}
                results.append(value)
                (r / 'benchmark-results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
                print(label, case['id'], value.get('pass'), round(value.get('seconds', 0), 2), flush=True)
        # Repeated, bounded generation with the same requested visible workload.
        for repeat in range(3):
            case = {
                'id': 'decode-' + str(repeat),
                'prompt': 'Continue this numbered list to at least 150. One short practical tip for giving a product demonstration per line. Start at 1 and do not conclude early.',
                'max': 256,
            }
            for label, client in [('qwen', qwen), ('inkling', inkling)]:
                value = request(client, label, case, seed=200 + repeat)
                value.pop('pass', None)
                results.append(value)
                (r / 'benchmark-results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
                print(
                    label,
                    case['id'],
                    round(value['seconds'], 2),
                    round(value.get('decode_tokens_per_second') or 0, 2),
                    flush=True,
                )
    summary = {}
    for label in ('qwen', 'inkling'):
        rows = [x for x in results if x['model'] == label]
        quality = [x for x in rows if not x['case'].startswith('decode-')]
        speed = [x for x in rows if x['case'].startswith('decode-')]
        first = [x['first_useful_seconds'] for x in quality if x.get('first_useful_seconds') is not None]
        decode = [x['decode_tokens_per_second'] for x in speed if x.get('decode_tokens_per_second') is not None]
        summary[label] = {
            'passes': sum(x.get('pass', False) for x in quality),
            'cases': len(quality),
            'median_task_seconds': statistics.median(x['seconds'] for x in quality if 'seconds' in x),
            'median_first_useful_seconds': statistics.median(first) if first else None,
            'median_decode_tokens_per_second': statistics.median(decode) if decode else None,
            'median_decode_request_seconds': statistics.median(x['seconds'] for x in speed),
        }
    summary['comparison_limits'] = (
        'Qwen production BF16 TP2 versus an isolated IQ4_NL Inkling on one MI210; task prompts and budgets identical, runtime/quantization differ. Simulated tool calls are not executed; code tests run in a CPU container. Not a 128K-context or concurrency production qualification.'
    )
    (r / 'benchmark-summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    run()
