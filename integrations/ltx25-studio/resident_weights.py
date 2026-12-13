"""RAM-only weight retention for the installed LTX block-streaming ABI.

Keep owned pinned blocks between contexts. Each context receives a borrowed
source: GPU hooks/events/pools are still torn down by upstream code as usual.
Immutable weights are shared by generation and retake pipelines and are never
evicted while the worker is healthy. GPU stage buffers may still be recycled.
"""
import logging
import hashlib
import json
from pathlib import Path
import torch
from ltx_core.block_streaming.builder import StreamingModelBuilder
from ltx_core.loader.primitives import StateDict
from ltx_core.loader.registry import ModelRegistry


class BorrowedSource:
    def __init__(self, owner):
        self.owner = owner

    def __getattr__(self, name):
        return getattr(self.owner, name)

    def __len__(self):
        return len(self.owner)

    def cleanup(self):
        # Upstream provider synchronizes copies before invoking this method.
        # The persistent cache, rather than this temporary provider, owns RAM.
        pass


class CPUWeightRegistry(ModelRegistry):
    def __init__(self):
        super().__init__(cache_weights=True, cache_models=True)
        self.weight_hits = 0
        self.weight_misses = 0

    def clear(self):
        raise RuntimeError('Resident CPU weights may only be released by stopping the worker')

    def get(self, paths, sd_ops):
        if sd_ops is not None and sd_ops.name.endswith('__blocks'):
            # Upstream pinned-source construction consumes this state dict.
            return None
        value = super().get(paths, sd_ops)
        if value is None:
            self.weight_misses += 1
        else:
            self.weight_hits += 1
            if sd_ops is not None and sd_ops.name.endswith('__non_block'):
                # Streaming builder assigns these tensors without a .to(device).
                # Retain only the CPU copy, return temporary GPU tensors.
                return StateDict({k:v.to('cuda') for k,v in value.sd.items()}, torch.device('cuda'), value.size, value.dtype)
        return value

    def add(self, paths, sd_ops, state_dict):
        if sd_ops is not None and sd_ops.name.endswith('__blocks'):
            return state_dict
        cpu = {key:value.detach().to('cpu', copy=True) for key,value in state_dict.sd.items()}
        if torch.cuda.is_available():
            cpu = {key:value.pin_memory() for key,value in cpu.items()}
        super().add(paths, sd_ops, StateDict(cpu, torch.device('cpu'), state_dict.size, state_dict.dtype))
        # Initial load is already on the requested device: avoid a D2H/H2D bounce.
        return state_dict

    def stats(self):
        tensors=[v for state in self._state_dicts.values() for v in state.sd.values() if v is not None]
        return {'state_dicts':len(self._state_dicts),'bytes':sum(t.numel()*t.element_size() for t in tensors),'pinned_bytes':sum(t.numel()*t.element_size() for t in tensors if t.is_pinned()),'weight_hits':self.weight_hits,'weight_misses':self.weight_misses}


class ResidentWeights:
    def __init__(self):
        self.sources = {}
        self.hits = self.misses = 0
        self.original = StreamingModelBuilder._build_pinned_source
        self.original_build = StreamingModelBuilder.build
        self.cancel_check = lambda: None

    def install(self):
        owner = self

        def build(builder, blocks, dtype, cpu_slots_count, block_key_map, loras):
            if builder.loras or loras:
                return owner.original(builder, blocks, dtype, cpu_slots_count, block_key_map, loras)
            paths=builder.model_path if isinstance(builder.model_path,(tuple,list)) else (builder.model_path,)
            revisions=tuple((str(Path(p).resolve()),Path(p).stat().st_size,Path(p).stat().st_mtime_ns) for p in paths)
            key = (revisions, builder.blocks_prefix, str(dtype),
                   builder.model_sd_ops.name if builder.model_sd_ops else None,
                   tuple(op.name for op in builder.module_ops), builder.fuse_rule)
            if key not in owner.sources:
                source, adapters = owner.original(builder, blocks, dtype, cpu_slots_count, block_key_map, loras)
                if adapters:
                    raise RuntimeError('Unexpected LoRA sources in resident base-weight cache')
                owner.sources[key] = source
                owner.misses += 1
                logging.info('Resident RAM cache: loaded %s (%s)', builder.blocks_prefix, dtype)
            else:
                owner.hits += 1
                logging.info('Resident RAM cache: reused %s (%s)', builder.blocks_prefix, dtype)
            return BorrowedSource(owner.sources[key]), []

        StreamingModelBuilder._build_pinned_source = build
        def build_model(builder,*args,**kwargs):
            wrapped=owner.original_build(builder,*args,**kwargs)
            wrapped.register_forward_pre_hook(lambda module,inputs:owner.cancel_check())
            return wrapped
        StreamingModelBuilder.build=build_model

    def clear(self):
        raise RuntimeError('Resident pinned weights may only be released by stopping the worker')

    def stats(self):
        tensors=[source.get(idx) for source in self.sources.values() for idx in range(len(source))]
        size=sum(t.numel()*t.element_size() for t in tensors)
        identities=[hashlib.sha256(json.dumps([source.get(idx).data_ptr() for idx in range(len(source))]).encode()).hexdigest() for source in self.sources.values()]
        return {'source_hits':self.hits,'source_misses':self.misses,'sources':len(self.sources),'pinned_bytes':size,'all_sources_pinned':all(t.is_pinned() for t in tensors),'source_identities':identities}
