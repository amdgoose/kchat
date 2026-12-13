"""Build a source-pinned, reviewable catalogue, without downloading any weights."""

import argparse, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--sources', type=Path, default=ROOT / 'simulator-catalog-sources.json')
parser.add_argument('--output', type=Path, default=ROOT.parent / 'static/simulator-catalog-v6.js')
parser.add_argument('--audit', type=Path)
args = parser.parse_args()
rows = json.loads(args.sources.read_text(encoding='utf-8'))
STANDARD = {
    'llama',
    'qwen2',
    'qwen3',
    'qwen3_moe',
    'mistral',
    'mixtral',
    'phi3',
    'seed_oss',
    'internlm2',
    'internlm3',
    'baichuan',
    'baichuan_m1',
    'exaone',
    'exaone4',
    'granite',
    'olmo2',
    'olmo3',
    'olmoe',
    'minimax_m2',
    'glm4_moe',
    'glm4_moe_lite',
    'hunyuan_v1_moe',
    'ernie4_5',
    'ernie4_5_moe',
    'solar_open',
    'solar_open2',
    'gpt_oss',
    'smollm3',
}
MLA = {'deepseek_v2', 'deepseek_v3', 'kimi_k2'}
MODELS = {}
audit = []


def scalar(value, default=1):
    if isinstance(value, list):
        return round(sum(x for x in value if isinstance(x, (int, float))) / len(value)) if value else default
    return value if isinstance(value, (int, float)) else default


for row in rows:
    repo = row['repo']
    cfg = row.get('config', {})
    t = cfg.get('text_config', cfg)
    if not cfg and row.get('native_config'):
        n = row['native_config']
        moe = n.get('moe', {})
        cfg = {
            **n,
            'model_type': 'mistral_native',
            'hidden_size': n['dim'],
            'num_hidden_layers': n['n_layers'],
            'num_attention_heads': n['n_heads'],
            'num_key_value_heads': n['n_kv_heads'],
            'num_experts': moe.get('num_experts', 1),
            'num_experts_per_tok': moe.get('num_experts_per_tok', 1),
            'moe_intermediate_size': moe.get('expert_hidden_dim', 0),
        }
        t = cfg
    total = row.get('parameters', {}).get('total')
    if not total:
        continue
    total -= row.get('tied_embedding_count', 0)
    params = total / 1e9
    kind = t.get('model_type', cfg.get('model_type', 'unknown'))
    layers = scalar(t.get('num_hidden_layers', t.get('n_layer', t.get('n_layers', 32))), 32) or 32
    hidden = scalar(t.get('hidden_size', t.get('n_embd', 4096)), 4096) or 4096
    heads = scalar(t.get('num_attention_heads', t.get('n_head', t.get('num_heads', 32))), 32) or 32
    dim = t.get('head_dim', (t.get('qk_nope_head_dim') or 0) + (t.get('qk_rope_head_dim') or 0)) or hidden // heads
    kv = t.get('num_key_value_heads', t.get('num_kv_heads', heads)) or 1
    exp = (
        scalar(
            t.get(
                'num_experts', t.get('n_routed_experts', t.get('num_local_experts', t.get('moe_num_routed_experts', 1)))
            )
        )
        or 1
    )
    selected = (
        scalar(
            t.get(
                'num_experts_per_tok',
                t.get('num_experts_per_token', t.get('moe_num_active_experts', t.get('top_k_experts', 1))),
            )
        )
        or 1
    )
    ismoe = exp > 1
    full = layers
    local = 0
    window = 0
    state = 0
    kvElements = 0
    kvReplicated = 0
    vDim = t.get('v_head_dim') or dim
    layerTypes = t.get('layer_types', [])
    if layerTypes:
        full = sum(x in ('full_attention', 'attention') for x in layerTypes)
        local = sum(x == 'sliding_attention' for x in layerTypes)
    if t.get('sliding_window') and (t.get('use_sliding_window', True)):
        window = int(t['sliding_window'])
        if local:
            window = 0
    reason = ''
    limited = False
    if any(
        isinstance(t.get(k), list)
        for k in ['hidden_size', 'num_attention_heads', 'num_experts', 'intermediate_size', 'moe_intermediate_size']
    ):
        limited = True
        reason = 'Dimensions variables entre les couches : approximation homogène à paramétrer.'
    if not cfg:
        limited = True
        reason = 'Configuration architecturale non accessible dans la source officielle ; poids seuls.'
    elif kind not in STANDARD | MLA:
        limited = True
        reason = 'Architecture spécialisée : cache et/ou état récurrent non modélisés précisément.'
    if cfg.get('vision_config') or cfg.get('audio_config'):
        limited = True
        reason = 'Modèle multimodal : séparation des poids encodeur/décodeur et caches spécifiques à vérifier.'
    if layerTypes and any(x not in ('full_attention', 'attention', 'sliding_attention') for x in layerTypes):
        limited = True
        reason = 'Architecture hybride : état récurrent et trafic non matriciel à paramétrer.'
    if kind == 'smollm3' and t.get('no_rope_layers'):
        pass
    if t.get('num_nextn_predict_layers', 0) or t.get('num_mtp_layers', 0):
        limited = True
        reason = 'Couches de prédiction auxiliaires ou structure de cache à vérifier.'
    if kind in MLA:
        kvElements = int(t.get('kv_lora_rank', 0)) + int(t.get('qk_rope_head_dim', 0))
        kvReplicated = 1
        if not kvElements:
            limited = True
            reason = 'Dimensions du cache MLA non documentées dans cette configuration.'
    # Models with a dynamic sparse indexer have traffic beyond generic dense MLA.
    if any(
        k in t
        for k in ['compress_ratios', 'index_topk', 'kv_source_layer_ids', 'num_kv_shared_layers', 'attention_k_eq_v']
    ):
        if (
            t.get('index_topk')
            or t.get('compress_ratios')
            or t.get('num_kv_shared_layers')
            or t.get('attention_k_eq_v')
        ):
            limited = True
            reason = (
                'Attention compressée, partagée ou indexée : trafic spécifique non couvert par le modèle générique.'
            )
    shared = 0.0
    active = params
    if ismoe:
        intermediate = scalar(
            t.get('moe_intermediate_size', t.get('expert_intermediate_size', t.get('intermediate_size', 0))), 0
        )
        dense = int(t.get('first_k_dense_replace', 0))
        frequency = t.get('moe_layer_freq', t.get('decoder_sparse_step', 1))
        step = 1 if isinstance(frequency, list) else int(frequency or 1)
        moeLayers = (
            sum(bool(x) for x in frequency[:layers])
            if isinstance(frequency, list)
            else max(0, (layers - dense + step - 1) // step)
        )
        if t.get('mlp_only_layers'):
            moeLayers = max(0, moeLayers - len(t['mlp_only_layers']))
        routed = moeLayers * exp * 3 * hidden * intermediate / 1e9
        if 0 < routed < params:
            shared = params - routed
            active = shared + routed * selected / exp
        else:
            # An explicit approximation is needed; never claim exact active count.
            shared = params * 0.04
            active = shared + (params - shared) * selected / exp
            limited = True
            reason = reason or 'Organisation des experts non standard : paramètres actifs à vérifier.'
    quant = cfg.get('quantization_config', t.get('quantization_config', {})) or {}
    if row.get('nominalActive'):
        active = row['nominalActive']
        shared = max(0, (active - params * selected / exp) / (1 - selected / exp)) if exp > selected else 0
    if row['family'] == 'Olala / OVH':
        active = 1.0
        shared = max(0, (active - params * selected / exp) / (1 - selected / exp))
    q = str(quant.get('quant_method', '')).lower()
    bits = 4 if any(s in q for s in ['mxfp4', 'nvfp4', 'int4']) else 8 if 'fp8' in q else 16
    overhead = 12 if bits == 4 else 3 if bits == 8 else 0
    identifier = 'hf_' + re.sub('[^a-z0-9]+', '_', repo.lower()).strip('_')
    name = repo.split('/', 1)[1]
    model = {
        'name': name,
        'family': row['family'],
        'repo': repo,
        'revision': row.get('sha'),
        'source': 'https://huggingface.co/'
        + repo
        + '/blob/'
        + str(row.get('sha', 'main'))
        + ('/params.json' if row.get('native_config') else '/config.json'),
        'architecture': 'moe' if ismoe else 'dense',
        'modelType': kind,
        'params': round(params, 6),
        'active': round(active, 6),
        'shared': round(shared, 6),
        'experts': exp,
        'selected': min(selected, exp),
        'bits': bits,
        'weightOverhead': overhead,
        'actualWeights': 0,
        'layers': layers,
        'attentionLayers': full,
        'localLayers': local,
        'localWindow': int(t.get('sliding_window') or 4096),
        'heads': heads,
        'kvHeads': min(kv, heads),
        'headDim': max(8, dim),
        'valueDim': max(8, vDim),
        'hidden': hidden,
        'maxContext': int(t.get('max_position_embeddings', t.get('seq_length', 32768)) or 32768),
        'window': window,
        'state': state,
        'kvElements': kvElements,
        'kvReplicated': kvReplicated,
        'allowApproximation': 0,
        'limited': limited,
        'limitation': reason,
        'downloads': row.get('downloads', 0),
        'parameterSource': 'Métadonnées safetensors officielles ; alias d’embedding dédupliqués si vérifiés.',
        'activeSource': 'Approximation à partir des matrices des experts ; modifiable.'
        if ismoe
        else 'Modèle dense : totalité des paramètres hors adaptation spécialisée.',
    }
    # Some configurations include MTP layers or layer descriptors outside the main decoder.
    if model['attentionLayers'] + model['localLayers'] > layers:
        model['attentionLayers'] = layers
        model['localLayers'] = 0
        model['limited'] = True
        model['limitation'] = 'Couches de prédiction auxiliaires ou structure de cache à vérifier.'
    # These two checkpoints share the already-supported KChat 35B-A3B decoder.
    # A blanket hybrid/multimodal exclusion must not disable its text projection.
    # Keep all checkpoint weights resident, but estimate text decode only; vision
    # prefill, MTP/speculation and kernel-specific GDN costs remain uncalibrated.
    known_qwen = repo in {'Qwen/Qwen3.5-35B-A3B', 'Qwen/Qwen3.6-35B-A3B'}
    shape = (
        layers,
        full,
        local,
        heads,
        kv,
        dim,
        exp,
        selected,
        t.get('linear_num_key_heads'),
        t.get('linear_num_value_heads'),
        t.get('linear_key_head_dim'),
        t.get('linear_value_head_dim'),
        t.get('linear_conv_kernel_dim'),
    )
    if (
        known_qwen
        and kind == 'qwen3_5_moe_text'
        and shape == (40, 10, 0, 16, 2, 256, 256, 8, 16, 32, 128, 128, 4)
        and layerTypes.count('linear_attention') == 30
    ):
        old = {k: model[k] for k in ['state', 'active', 'shared']}
        # GDN FP32 recurrent matrix + BF16 convolution history per linear layer.
        state_bytes = 30 * (32 * 128 * 128 * 4 + (2 * 16 * 128 + 32 * 128) * 4 * 2)
        shared = 2.0  # Same editable shared-weight hypothesis as the legacy preset.
        model.update(
            state=state_bytes / 2**30,
            shared=shared,
            active=round(shared + (params - shared) * selected / exp, 6),
            limited=False,
            profile='qwen35-hybrid-text',
            legacyDefaults=old,
            activeSource='Hypothèse du préréglage Qwen existant ; modifiable.',
            limitation='Qwen hybride : 10 couches à attention globale sur 40. Les 2B partagés et 0,06 Gio d’état par séquence sont des hypothèses modifiables, pas des mesures de KChat. Modèle multimodal : séparation des poids encodeur/décodeur et caches spécifiques à vérifier.',
        )
    # Cache geometry is independent of the operator/runtime coverage warning.
    # These families document a compressed latent cache (not expanded GQA KV).
    latent_types = MLA | {
        'deepseek_v32',
        'glm4_moe_lite',
        'glm_moe_dsa',
        'mistral4',
        'sarvam_mla',
        'mistral_large4_text',
        'ernie5_5_moe',
    }
    legacy = dict(model.get('legacyDefaults', {}))
    if kind in latent_types and t.get('kv_lora_rank') and t.get('qk_rope_head_dim') is not None:
        values = {
            'kvElements': int(t['kv_lora_rank']) + int(t['qk_rope_head_dim']),
            'kvReplicated': 1,
            'headDim': int(t.get('qk_nope_head_dim', 0)) + int(t['qk_rope_head_dim']),
        }
        for key, value in values.items():
            if value and model[key] != value:
                legacy.setdefault(key, model[key])
                model[key] = value
        model['cacheProfile'] = 'compressed-mla-base'
    linear_count = layerTypes.count('linear_attention')
    linear_keys = [
        'linear_num_key_heads',
        'linear_num_value_heads',
        'linear_key_head_dim',
        'linear_value_head_dim',
        'linear_conv_kernel_dim',
    ]
    if (
        kind in {'qwen3_5_text', 'qwen3_5_moe_text'}
        and linear_count
        and linear_count + full + local == layers
        and all(isinstance(t.get(k), int) and t[k] > 0 for k in linear_keys)
    ):
        nk, nv, dk, dv, kernel = (t[k] for k in linear_keys)
        ssm_bytes = 2 if t.get('mamba_ssm_dtype') in {'float16', 'bfloat16'} else 4
        conv_bytes = 4 if t.get('dtype') == 'float32' else 2
        recurrent = linear_count * (nv * dk * dv * ssm_bytes + (2 * nk * dk + nv * dv) * kernel * conv_bytes) / 2**30
        if model['state'] != recurrent:
            legacy.setdefault('state', model['state'])
            model['state'] = recurrent
        model['cacheProfile'] = 'qwen-gdn-fixed-state'
    if legacy:
        model['legacyDefaults'] = legacy
    MODELS[identifier] = model
    audit.append(
        {
            'id': identifier,
            'repo': repo,
            'revision': row.get('sha'),
            'deduplicated_embedding_parameters': row.get('tied_embedding_count', 0),
            'config_available': bool(cfg),
            'limited': model['limited'],
            'reason': model['limitation'],
        }
    )
out = {'version': 6, 'checked': '2026-11-27', 'models': dict(sorted(MODELS.items(), key=lambda kv: kv[1]['params']))}
script = (
    '/* Official-source catalogue snapshot. No weights or private data. */\n(function(r){\n  const data='
    + json.dumps(out, ensure_ascii=False, separators=(',', ':'))
    + ';\n  if(typeof module===\'object\'&&module.exports)module.exports=data;else r.KChatSimulatorCatalog=data;\n})(globalThis);\n'
)
args.output.write_bytes(script.encode('utf-8'))
if args.audit:
    args.audit.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
print(
    json.dumps(
        {
            'models': len(MODELS),
            'generic_projection': sum(not m['limited'] for m in MODELS.values()),
            'specialized': sum(m['limited'] for m in MODELS.values()),
            'families': len(set(m['family'] for m in MODELS.values())),
        }
    )
)
