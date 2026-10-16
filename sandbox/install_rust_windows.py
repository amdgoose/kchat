"""Install matching official, pinned Rust host and Windows standard libraries."""
import hashlib,subprocess,tarfile,tempfile,urllib.request
from pathlib import Path

VERSION='1.85.1'
PACKAGES=[f'rustc-{VERSION}-x86_64-unknown-linux-gnu',
          f'cargo-{VERSION}-x86_64-unknown-linux-gnu',
          f'rust-std-{VERSION}-x86_64-unknown-linux-gnu',
          f'rust-std-{VERSION}-x86_64-pc-windows-gnu']
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
with tempfile.TemporaryDirectory(prefix='rust-cross-install-') as temporary:
    root=Path(temporary)
    for package in PACKAGES:
        filename=package+'.tar.xz';url='https://static.rust-lang.org/dist/'+filename
        expected=opener.open(url+'.sha256',timeout=60).read().decode().split()[0]
        path=root/filename;digest=hashlib.sha256()
        with opener.open(url,timeout=120) as response,path.open('wb') as out:
            while chunk:=response.read(1024*1024):out.write(chunk);digest.update(chunk)
        if digest.hexdigest()!=expected:raise RuntimeError('Rust distribution checksum mismatch: '+filename)
        with tarfile.open(path) as archive:archive.extractall(root,filter='data')
        subprocess.run(['sh',str(root/package/'install.sh'),'--prefix=/opt/kchat-rust','--disable-ldconfig'],check=True)
        print('Installed and verified',package,flush=True)
for name in ('rustc','cargo','rustdoc'):
    target=Path('/opt/kchat-rust/bin')/name
    if target.exists():Path('/usr/local/bin',name).symlink_to(target)
