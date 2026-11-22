"""RAM-only weight retention for the installed LTX block-streaming ABI.

Keep owned pinned blocks between contexts. Each context receives a borrowed
source: GPU hooks/events/pools are still torn down by upstream code as usual.
Only a single immutable pipeline configuration may be resident in this worker.
"""
import logging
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
        super().add(paths, sd_ops, StateDict(cpu, torch.device('cpu'), state_dict.size, state_dict.dtype))
        # Initial load is already on the requested device: avoid a D2H/H2D bounce.
        return state_dict


class ResidentWeights:
    def __init__(self):
        self.sources = {}
        self.hits = self.misses = 0
        self.original = StreamingModelBuilder._build_pinned_source

    def install(self):
        owner = self

        def build(builder, blocks, dtype, cpu_slots_count, block_key_map, loras):
            if builder.loras or loras:
                return owner.original(builder, blocks, dtype, cpu_slots_count, block_key_map, loras)
            key = (builder.model_path, builder.blocks_prefix, str(dtype),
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

    def clear(self):
        for source in self.sources.values():
            source.cleanup()
        self.sources.clear()

    def stats(self):
        size = sum(source.get(idx).numel() for source in self.sources.values() for idx in range(len(source)))
        return {'source_hits':self.hits, 'source_misses':self.misses, 'pinned_bytes':size}
