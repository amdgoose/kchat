"""Run inside the same unprivileged, networkless image as KChat accounts."""
import base64,io,json,os,subprocess,tarfile,unittest
from pathlib import Path
import worker,worker_parity

class ApplicationRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Path('/workspace/.tmp').mkdir(parents=True,exist_ok=True,mode=0o700)
    def test_application_package_contains_sources_and_executable_without_private_files(self):
        import application_build,zipfile
        project=Path('/workspace/package-check');(project/'src').mkdir(parents=True)
        (project/'Cargo.toml').write_text('[package]\nname="package-check"\nversion="0.1.0"\nedition="2021"\n')
        (project/'src/main.rs').write_text('fn main(){println!("PACKAGE_OK");}\n#[test] fn arithmetic(){assert_eq!(2+2,4);}\n')
        (project/'README.md').write_text('Run chmod +x dist/package-check then ./dist/package-check.')
        (project/'.env').write_text('PRIVATE_TEST_FIXTURE')
        result=application_build.build(project,static=True)
        self.assertTrue(result['success']);self.assertTrue(result['tests']['summary'])
        with zipfile.ZipFile(result['archive']) as archive:
            names=archive.namelist()
            self.assertIn('package-check/Cargo.lock',names)
            self.assertIn('package-check/README.md',names)
            self.assertIn('package-check/src/main.rs',names)
            self.assertNotIn('package-check/.env',names)
            self.assertTrue(archive.getinfo('package-check/dist/package-check').external_attr >> 16 & 0o111)
        self.assertEqual(subprocess.check_output([str(project/'dist/package-check')],text=True).strip(),'PACKAGE_OK')
        with self.assertRaises(ValueError):application_build.build('/tmp/outside-project')
    def test_playwright_default_chromium_launch(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            page=browser.new_page();page.set_content('<button onclick="this.textContent=\'CLICK_OK\'">Click</button>')
            page.locator('button').click()
            self.assertEqual(page.locator('button').inner_text(),'CLICK_OK')
            browser.close()
    def test_windows_executable_and_separate_archive(self):
        import application_build,zipfile
        project=Path('/workspace/windows-check');(project/'src').mkdir(parents=True)
        (project/'Cargo.toml').write_text('[package]\nname="windows-check"\nversion="0.1.0"\nedition="2021"\n')
        (project/'src/main.rs').write_text('fn main(){println!("WINDOWS_BINARY_OK");}\n#[test] fn arithmetic(){assert_eq!(2+2,4);}\n')
        (project/'README.md').write_text('Run the executable for your operating system.')
        linux=application_build.build(project,static=True)
        windows=application_build.build(project,platform='windows')
        self.assertNotEqual(linux['archive'],windows['archive'])
        self.assertTrue(Path(linux['archive']).exists())
        self.assertEqual(windows['tests']['windows_test_compilation'],'passed')
        self.assertIn('not performed',windows['tests']['windows_execution'])
        with zipfile.ZipFile(windows['archive']) as archive:
            names=archive.namelist();exe='windows-check/dist/windows-x86_64/windows-check.exe'
            self.assertIn(exe,names);self.assertEqual(archive.read(exe)[:2],b'MZ')
            self.assertNotIn('windows-check/dist/windows-check',names)
            self.assertIn('windows-check/README-WINDOWS.txt',names)
            self.assertEqual(json.loads(archive.read('windows-check/BUILD-INFO.json'))['platform'],'windows')
    def test_rust_compile_run_and_static_link(self):
        result=worker.execute({'language':'shell','timeout':90,'code':'''set -eu
mkdir -p /workspace/rust-check/src /workspace/.tmp
cd /workspace/rust-check
printf '[package]\nname="runtime-check"\nversion="0.1.0"\nedition="2021"\n' > Cargo.toml
printf 'fn main(){println!("RUST_RUNTIME_OK");}\n#[test] fn arithmetic(){assert_eq!(2+2,4);}\n' > src/main.rs
cargo test --offline
RUSTFLAGS='-C target-feature=+crt-static' cargo build --release --offline
mkdir -p dist
cp /workspace/.build/cargo/release/runtime-check dist/runtime-check
./dist/runtime-check
'''});
        self.assertEqual(result['exit_code'],0,result)
        self.assertIn('RUST_RUNTIME_OK',result['output'])
        self.assertIn('1 passed',result['output'])
        linked=subprocess.run(['ldd','/workspace/rust-check/dist/runtime-check'],capture_output=True,text=True)
        self.assertIn('statically linked',linked.stdout+linked.stderr)
    def test_saved_sources_preserve_executable_and_skip_build_caches(self):
        project=Path('/workspace/restore-check');project.mkdir(exist_ok=True)
        script=project/'launch.sh';script.write_text('#!/bin/sh\necho RESTORED_EXEC_OK\n');script.chmod(0o700)
        for dirname in ('.build','.tmp','target','node_modules','.cargo/registry'):
            p=Path('/workspace')/dirname;p.mkdir(parents=True,exist_ok=True);(p/'cache-only').write_text('CACHE')
        exported=worker_parity.state_export()
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(exported['data'])),mode='r:gz') as archive:
            names=archive.getnames()
            self.assertIn('workspace/restore-check/launch.sh',names)
            self.assertFalse(any(name.endswith('cache-only') for name in names))
        script.unlink();worker_parity.ready=False
        worker_parity.state_import(exported['data'])
        self.assertEqual(subprocess.check_output([str(script)],text=True).strip(),'RESTORED_EXEC_OK')

if __name__=='__main__':unittest.main()
