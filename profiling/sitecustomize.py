"""Prepare ROCm attach before vLLM imports its GPU worker modules.
Loaded only by the dedicated engine container. No profiling context is started.
"""
import os
if os.environ.get('KCHAT_PROFILER_PREPARE')=='1':
    # vLLM/PyTorch publishes this process-local SDK choice in the parent.
    # A spawned worker must select its own attach library, not inherit that choice.
    os.environ.pop('ROCPROFILER_REGISTER_LIBRARY',None)
    import ctypes
    _kchat_hsa=ctypes.CDLL('/opt/rocm/lib/libhsa-runtime64.so')
    _kchat_hsa.hsa_init.restype=ctypes.c_int
    if _kchat_hsa.hsa_init()!=0:
        raise RuntimeError('KChat profiler: early HSA initialization failed')
