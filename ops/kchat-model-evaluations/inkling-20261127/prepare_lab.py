import json, os, subprocess
from pathlib import Path
import httpx

r = Path(__file__).parent
source = r / 'llama.cpp'
with httpx.Client(follow_redirects=True, timeout=60) as c:
    files = c.get('https://huggingface.co/api/models/ggml-org/Inkling-2-Mini-GGUF/tree/main').json()
(r / 'gguf-files.json').write_text(json.dumps(files, indent=2))
print('GGUF', [(x.get('path'), x.get('size')) for x in files], flush=True)
if not source.exists():
    subprocess.run(
        ['git', 'clone', '--depth', '1', 'https://github.com/ggml-org/llama.cpp.git', str(source)], check=True
    )
instructions = list(source.glob('AGENTS.md'))
print('REPO_INSTRUCTIONS', [(str(p), p.read_text()) for p in instructions], flush=True)
env = {
    **os.environ,
    'PATH': '/opt/rocm/llvm/bin:/opt/rocm/bin:' + os.environ['PATH'],
    'HIPCXX': '/opt/rocm/llvm/bin/clang++',
    'HIP_PATH': '/opt/rocm',
    'ROCM_PATH': '/opt/rocm',
}
commands = [
    [
        'cmake',
        '-S',
        str(source),
        '-B',
        str(r / 'llama-build'),
        '-DGGML_HIP=ON',
        '-DAMDGPU_TARGETS=gfx90a',
        '-DCMAKE_HIP_ARCHITECTURES=gfx90a',
        '-DCMAKE_BUILD_TYPE=Release',
        '-DLLAMA_CURL=OFF',
        '-DGGML_NATIVE=OFF',
    ],
    ['cmake', '--build', str(r / 'llama-build'), '-j', '12', '--target', 'llama-server', 'llama-cli', 'llama-bench'],
]
with (r / 'build.log').open('w') as log:
    for cmd in commands:
        result = subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=1200)
        if result.returncode:
            print((r / 'build.log').read_text()[-4000:])
            raise SystemExit(result.returncode)
print('BUILD_READY', flush=True)
