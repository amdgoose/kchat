import json,os,shutil,subprocess,unittest,zipfile
from pathlib import Path
from desktop_scaffold import scaffold
from application_build import build

class DesktopTests(unittest.TestCase):
    def test_paths_and_existing_projects(self):
        for path in ('/tmp/no','/workspace','/workspace/../tmp/no'):
            with self.assertRaises(ValueError):scaffold(path)
        scaffold('/workspace/do-not-overwrite')
        with self.assertRaises(ValueError):scaffold('/workspace/do-not-overwrite')
        self.assertTrue(Path('/workspace/do-not-overwrite/src/main.rs').is_file())

    def test_build_real_native_gui(self):
        for template in ('counter','minesweeper'):
            project='/workspace/native-'+template
            scaffold(project,template)
            report=build(project,platform='windows',desktop=True)
            self.assertIn('passed',report['interface']['pe_native_window_checks'])
            self.assertTrue(report['tests']['summary'])
            with zipfile.ZipFile(report['archive']) as z:
                info=json.loads(z.read('native-'+template+'/BUILD-INFO.json'))
                self.assertEqual(info['interface']['kind'],'native-desktop')
                self.assertEqual(info['ui_validation'],'not performed by this command')
            shutil.copyfile(report['archive'],'/results/native-'+template+'-windows-x86_64.zip')
            for p in Path('/workspace/.build/cargo/x86_64-pc-windows-gnu/debug/deps').glob('native_'+template+'-*.exe'):
                shutil.copyfile(p,'/results/'+template+'-unit-tests.exe')

    def test_web_console_cannot_pass_as_desktop(self):
        project=Path('/workspace/fake-desktop');scaffold(project)
        (project/'src/main.rs').write_text('fn main(){println!("HTTP server pretending to be desktop");}\n')
        with self.assertRaisesRegex(ValueError,'Windows GUI subsystem'):build(project,platform='windows',desktop=True)

if __name__=='__main__':unittest.main(verbosity=2)
