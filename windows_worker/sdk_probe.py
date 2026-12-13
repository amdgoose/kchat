"""Read-only SDK diagnostics, executed as the isolated compiler, never broker.

No generated code is imported or executed. DLL lookup is restricted to explicit
System32 paths. Rust declarations are read from the resolved dependency cache.
"""

import ctypes
import os
from pathlib import Path
import re
import sys

SYSTEM_DLLS = {
    'user32.dll',
    'kernel32.dll',
    'gdi32.dll',
    'comctl32.dll',
    'advapi32.dll',
    'shell32.dll',
    'ole32.dll',
    'oleaut32.dll',
    'ntdll.dll',
}
IMPORT = re.compile(
    r'\[DllImport\(\s*"([^"]+)"(.*?)\)\]\s*(?:\[[^\]]+\]\s*)*(?:(?:public|private|internal|protected|static|unsafe|new)\s+)*extern\s+[\w.*<>?\[\]]+\s+(@?\w+)\s*\((.*?)\)\s*;',
    re.S,
)


def declarations(source):
    for match in IMPORT.finditer(source):
        dll, options, name, params = match.groups()
        dll = dll.lower()
        if not dll.endswith('.dll'):
            dll += '.dll'
        if dll not in SYSTEM_DLLS:
            continue
        entry = re.search(r'EntryPoint\s*=\s*"([^"]+)"', options)
        symbol = entry[1] if entry else name.lstrip('@')
        exact = bool(re.search(r'ExactSpelling\s*=\s*true', options))
        unicode = 'CharSet.Unicode' in options
        candidates = [symbol] if exact else ([symbol + 'W', symbol] if unicode else [symbol, symbol + 'A'])
        yield {
            'dll': dll,
            'symbol': symbol,
            'candidates': candidates,
            'options': options,
            'params': params,
            'line': source.count('\n', 0, match.start()) + 1,
        }


def csharp(root):
    failures = []
    count = 0
    for path in sorted(root.rglob('*.cs')):
        if any(part.lower() in ('obj', 'bin') for part in path.relative_to(root).parts):
            continue
        for entry in declarations(path.read_text(encoding='utf-8-sig')):
            count += 1
            dll = ctypes.WinDLL(str(Path(os.environ['SystemRoot']) / 'System32' / entry['dll']))
            found = False
            for symbol in entry['candidates']:
                try:
                    getattr(dll, symbol)
                    found = True
                    break
                except AttributeError:
                    pass
            prefix = str(path.relative_to(root)) + ':' + str(entry['line']) + ': '
            if not found:
                hint = ''
                if entry['symbol'].endswith(('W', 'A')):
                    try:
                        getattr(dll, entry['symbol'][:-1])
                        hint = ' Export existant verifie : ' + entry['symbol'][:-1] + ' (aucun suffixe A/W).'
                    except AttributeError:
                        pass
                failures.append(
                    prefix + 'P/Invoke export introuvable ' + entry['dll'] + '!' + entry['symbol'] + '.' + hint
                )
            if (
                entry['symbol'].endswith('W')
                and re.search(r'\b(?:string|StringBuilder)\b', entry['params'])
                and not ('CharSet.Unicode' in entry['options'] or 'UnmanagedType.LPWStr' in entry['params'])
            ):
                failures.append(
                    prefix
                    + 'Marshalling UTF16 absent pour '
                    + entry['symbol']
                    + ' : son suffixe W ne remplace pas CharSet.Unicode.'
                )
    if failures:
        print('NATIVE_STARTUP_ERROR: validation des declarations P/Invoke contre les vrais exports Windows :')
        print('\n'.join(failures)[:12000])
        return 1
    print('SDK P/Invoke: ' + str(count) + ' declarations System32 resolues sans executer leurs fonctions')
    return 0


def rust(root, cargo_home, log):
    diagnostic = log.read_text(encoding='utf-8', errors='replace')[-24000:]
    names = set(re.findall(r'(?:cannot find (?:function|value)|unresolved import) `([^`]+)`', diagnostic))
    names = {n.rsplit('::', 1)[-1] for n in names}
    if not names:
        return 0
    print('SDK_REFERENCE: declarations de la version windows-sys reellement resolue, pas de code applicatif :')
    modules = (
        'Win32/UI/WindowsAndMessaging',
        'Win32/Graphics/Gdi',
        'Win32/Foundation',
        'Win32/System/LibraryLoader',
        'Win32/UI/Controls',
    )
    for crate in sorted((cargo_home / 'registry/src').glob('*/windows-sys-*')):
        for module in modules:
            path = crate / 'src/Windows' / module / 'mod.rs'
            if not path.is_file():
                continue
            for line in path.read_text(encoding='utf-8').splitlines():
                if any(re.search(r'\b(?:fn|const|type|struct) ' + re.escape(n) + r'\b', line) for n in names):
                    print(crate.name + ' windows_sys::' + module.replace('/', '::') + ' : ' + line[:1000])
    if 'zeroed' in diagnostic:
        print(
            'std::mem::zeroed est unsafe : un bloc unsafe est obligatoire, et le type zero-initialise doit accepter une representation nulle.'
        )
    return 0


if __name__ == '__main__':
    mode = sys.argv[1]
    root = Path(sys.argv[2])
    if mode == 'csharp':
        sys.exit(csharp(root))
    if mode == 'rust':
        sys.exit(rust(root, Path(sys.argv[3]), Path(sys.argv[4])))
    raise ValueError('Unknown SDK diagnostic mode')
