import os
if os.environ.get('KCHAT_PROFILER_PREPARE')=='1':
    os.environ.pop('ROCPROFILER_REGISTER_LIBRARY',None)
    import ctypes
    from pathlib import Path
    path=Path(os.environ.get('ROCM_PATH','/opt/rocm'))/'lib/libhsa-runtime64.so'
    if not path.exists():path=path.with_name('libhsa-runtime64.so.1')
    _kchat_hsa=ctypes.CDLL(str(path));_kchat_hsa.hsa_init.restype=ctypes.c_int
    if _kchat_hsa.hsa_init()!=0:raise RuntimeError('KChat profiler: early HSA initialization failed')
