import json,shutil,subprocess,unittest
from pathlib import Path
from desktop_scaffold import scaffold
from application_build import build
class CanvasTests(unittest.TestCase):
 def test_generic_canvas(self):
  scaffold('/workspace/animated-canvas','canvas')
  report=build('/workspace/animated-canvas',platform='windows',desktop=True)
  self.assertTrue(report['success']);self.assertIn('passed',report['interface']['pe_native_window_checks'])
 def test_packaged_tetris_template(self):
  scaffold('/workspace/template-tetris','tetris')
  report=build('/workspace/template-tetris',platform='windows',desktop=True)
  self.assertTrue(report['success']);self.assertIn('14 passed',str(report['tests']))
  readme=Path('/workspace/template-tetris/README.md').read_text()
  self.assertIn('Tetris complet',readme);self.assertNotIn('modèle Démineur',readme)
 def test_missing_cargo_binary_source(self):
  scaffold('/workspace/missing-source','counter')
  manifest=Path('/workspace/missing-source/Cargo.toml');manifest.write_text(manifest.read_text()+'\n[[bin]]\nname="missing-bin"\npath="src/bin/deleted.rs"\n')
  with self.assertRaisesRegex(ValueError,'points to missing source'):build('/workspace/missing-source',platform='windows',desktop=True)
 def test_tetris_repair(self):
  scaffold('/workspace/tetris-repaired','tetris')
  r=build('/workspace/tetris-repaired',platform='windows',desktop=True)
  self.assertTrue(r['success']);self.assertIn('14 passed',str(r['tests']))
  shutil.copyfile(r['archive'],'/results/tetris-native-windows-x86_64.zip')
  shutil.copyfile('/workspace/tetris-repaired/dist/windows-x86_64/'+r['binaries'][0]['name'],'/results/tetris-native.exe')
  for p in Path('/workspace/.build/cargo/x86_64-pc-windows-gnu/debug/deps').glob('tetris_repaired-*.exe'):shutil.copyfile(p,'/results/tetris-native-unit-tests.exe')
  Path('/results/tetris-build.json').write_text(json.dumps(r,indent=2))
if __name__=='__main__':unittest.main(verbosity=2)
