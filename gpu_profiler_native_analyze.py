"""ROCm Compute Profiler 3.4 CLI adapter: correct its BF16 matrix ceiling lookup."""

import runpy, sys

sys.path.insert(0, '/opt/rocm/libexec/rocprofiler-compute')
import rocprof_compute_base
import utils.roofline_calc as roof

original = roof.calc_ceilings


def calc_ceilings(parameters, dtype, benchmark_data, ai_data=None):
    if dtype == 'BF16' and 'MFMABF16Flops' in benchmark_data:
        # Upstream 3.4.0 resolves BF16 to MFMAF16Flops. Keep native formulas, use
        # the independently measured BF16 matrix microbenchmark for that precision.
        benchmark_data = dict(benchmark_data)
        benchmark_data['MFMAF16Flops'] = benchmark_data['MFMABF16Flops']
    return original(parameters, dtype, benchmark_data, ai_data)


roof.calc_ceilings = calc_ceilings
runpy.run_path('/opt/rocm/bin/rocprof-compute', run_name='__main__')
