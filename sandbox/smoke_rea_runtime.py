"""Real Ghidra, JS and Cargo checks inside a disposable account-like container."""
import json
from pathlib import Path
import subprocess
import re
import rea_runtime as rea

root=Path('/workspace')
for unsafe in ('/etc/passwd','../../etc/passwd','/workspace'):
    try:rea.target_path(unsafe)
    except ValueError:pass
    else:raise AssertionError('Forbidden target admitted: '+unsafe)
(root/'escape').symlink_to('/etc/passwd')
try:rea.target_path('escape')
except ValueError:pass
else:raise AssertionError('Escaping symlink admitted')
(root/'sample.c').write_text('#include <stdio.h>\n#include <stdlib.h>\n__attribute__((noinline)) int score(int x){return x*3+7;}\nint main(int n,char**v){printf("%d\\n",score(n>1?atoi(v[1]):0));return 0;}\n')
subprocess.run(['gcc','-g','-O0','-o',str(root/'sample.elf'),str(root/'sample.c')],check=True)
catalog=rea.dispatch({'action':'catalog'})
assert catalog['success'] and 'analyze_function' in {t['name'] for t in catalog['tools']}
print('MCP catalog:',len(catalog['tools']),'static tools',flush=True)
for tool,params in [('binary_overview',{}),('analyze_function',{'procedure':'score'})]:
    result=rea.dispatch({'action':'call','tool':tool,'target':'sample.elf','parameters':params})
    (root/(tool+'.json')).write_text(json.dumps(result))
    assert result['success'],json.dumps(result)[:3500]
    if tool=='analyze_function':
        text=json.dumps(result)
        assert 'score' in text and ('pseudocode' in text.lower() or 'pseudo_code' in text.lower()),text[:4000]
        full=json.loads(Path(result['report_path']).read_text())['result']
        evidence=json.loads(full['content'][0]['text'])
        pseudo=evidence['normalized_result']['pseudocode']
        assert re.search(r'(?:x\s*\*\s*3|3\s*\*\s*x)\s*\+\s*7',pseudo),pseudo
    print('Ghidra',tool,'OK; report',result['report_path'],flush=True)
app=root/'javascript-app';app.mkdir()
(app/'package.json').write_text('{"name":"rea-fixture","version":"1.0.0","main":"index.js"}')
(app/'index.js').write_text('exports.score = x => x * 3 + 7;\n')
result=rea.dispatch({'action':'call','tool':'analyze_javascript_application','target':str(app),'parameters':{'detail':'summary'}})
assert result['success'],json.dumps(result)[:3500]
print('Static JavaScript OK',flush=True)
rust=root/'rust-reconstruction';(rust/'src').mkdir(parents=True)
(rust/'Cargo.toml').write_text('[package]\nname="rea-reconstruction-smoke"\nversion="0.1.0"\nedition="2021"\n')
(rust/'src/main.rs').write_text('fn score(x:i32)->i32{x*3+7}\nfn main(){let x:i32=std::env::args().nth(1).unwrap().parse().unwrap();println!("{}",score(x));}\n#[test]fn signed_and_zero(){assert_eq!(score(-5),-8);assert_eq!(score(0),7);assert_eq!(score(12),43);}\n')
subprocess.run(['cargo','test','--offline','--manifest-path',str(rust/'Cargo.toml')],check=True)
subprocess.run(['cargo','build','--offline','--manifest-path',str(rust/'Cargo.toml')],check=True)
binary=root/'.build/cargo/debug/rea-reconstruction-smoke'
for x in (-100,-5,0,1,12,100):
    original=subprocess.check_output([str(root/'sample.elf'),str(x)])
    reconstructed=subprocess.check_output([str(binary),str(x)])
    assert original==reconstructed,(x,original,reconstructed)
print('Rust: tests + local build + 6 comparisons with original C executable OK',flush=True)
rea.dispatch({'action':'close'})
