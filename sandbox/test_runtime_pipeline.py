import json,subprocess,unittest,zipfile
from pathlib import Path
from desktop_scaffold import scaffold
from application_project import apply
from application_smoke import run as smoke,expand_events,scoped_text,matches_expected_text
from application_build import command

class RuntimePipelineTests(unittest.TestCase):
 def test_numeric_expectations_cannot_match_part_of_a_wrong_value(self):
  self.assertFalse(matches_expected_text('46','146'))
  self.assertFalse(matches_expected_text('46','-46'))
  self.assertFalse(matches_expected_text('46','46.1'))
  self.assertTrue(matches_expected_text('46','Résultat : 46'))
  self.assertTrue(matches_expected_text('-46','Résultat : -46'))
 def test_numeric_button_label_cannot_pass_a_result_display_assertion(self):
  records=[(10,10,'2'),(100,100,'3')]
  result=scoped_text(records,[0,0,100,50])
  self.assertEqual(result,'2');self.assertNotIn('3',result)
 def test_semantic_actions_use_actual_layout_and_windows_input_pairs(self):
  commands=[['rect',0,0,624,601,0,0,0],['text',10,10,'0',255,255,255],['rect',200,300,100,40,0,0,0],['text',230,310,'0',255,255,255]]
  events=expand_events('B 0\nTYPE 12+3\nKEY ENTER',commands)
  self.assertTrue(events.startswith('D 250 320 1\nU 250 320 1\n'))
  self.assertIn('K 49\nC 49',events);self.assertIn('K 107\nC 43',events);self.assertTrue(events.endswith('K 13\nC 13'))
  with self.assertRaisesRegex(ValueError,'no actual visible control'):expand_events('B absent',commands)
  with self.assertRaisesRegex(ValueError,'Malformed review event'):expand_events('K 49 C 49',commands)
 def test_diagnostic_keeps_assertions_when_stderr_is_full_of_warnings(self):
  with self.assertRaisesRegex(ValueError,'EXPECTED ARITHMETIC FAILURE'):
   command(['python','-c','import sys;print("EXPECTED ARITHMETIC FAILURE");sys.stderr.write("warning: noise\\n"*4000);sys.exit(1)'],'/workspace',dict(__import__('os').environ))
 def test_generated_code_is_compiled_repaired_and_packaged_with_generic_backend(self):
  project='/workspace/applications/application-abc123';scaffold(project,'canvas')
  Path(project+'/.application-job.json').write_text('{"job":"abc123"}')
  main='''#![cfg_attr(windows,windows_subsystem="windows")]
use crate::native_canvas::{Canvas,CanvasApplication};
struct Model{value:i32}
impl CanvasApplication for Model{
 fn title(&self)->String{format!("Generic test {}",self.value)}
 fn key(&mut self,k:u32){if k==82{self.value=0;}}
 fn tick(&mut self){}
 fn draw(&self,c:&Canvas){c.blit(0,0,2,2,&[0x00ff0000,0x0000ff00,0x000000ff,0x00ffffff]);c.text(2,40,&self.title(),(255,255,255));c.rect(10,80,100,40,(60,60,60));c.text(20,90,"Bump",(255,255,255));let _=c.size();}
 fn wheel(&mut self,_x:i32,_y:i32,d:i32){self.value+=d/120;}
 fn pointer(&mut self,_x:i32,_y:i32,b:u8,down:bool){if b==1&&down{self.value+=1;}}
}
pub fn create()->Box<dyn CanvasApplication>{Box::new(Model{value:0})}
#[cfg(test)]mod tests{use super::*;#[test]fn navigation(){let mut m=Model{value:0};m.wheel(10,10,240);assert_eq!(m.value,2);m.pointer(10,10,1,true);assert_eq!(m.value,3);m.key(82);assert_eq!(m.value,0);}}
'''
  bad={'title':'Test','summary':'test','dependencies':[],'files':[{'path':'src/app.rs','content':main+'\ninvalid syntax'},{'path':'README.md','content':'Launch dist/windows-x86_64/application-abc123.exe'}]}
  self.assertFalse(apply(project,'abc123',bad)['success'])
  bad['files'][0]['content']=main
  report=apply(project,'abc123',bad)
  self.assertTrue(report['success'],report);self.assertEqual(report['model_tests_passed'],1)
  review={'scenarios':[{'name':'wheel changes visible value','events':'W 10 10 240','region':[0,35,400,40],'min_initial_colors':1,'must_change':True,'expected_text':'Generic test 2'}]}
  self.assertTrue(smoke(project,'abc123',review)['passed'])
  button_review={'scenarios':[{**review['scenarios'][0],'events':'B Bump','expected_text':'Generic test 1'}]}
  self.assertTrue(smoke(project,'button-abc123',button_review)['passed'])
  self.assertIn('D 60 100 1',Path('/workspace/.build/smoke/button-abc123/0.events').read_text())
  # Compilation and pure model tests still pass when drawing the wrong content.
  # The independent replay must reject this regression before delivery.
  bad['files'][0]['content']=main.replace('&self.title(),(255,255,255)','"Title only",(255,255,255)')
  self.assertTrue(apply(project,'abc123',bad)['success'])
  with self.assertRaises(ValueError):smoke(project,'abc123',review)
  bad['files'][0]['content']=main.replace('c.blit(0,0,2,2,&[0x00ff0000,0x0000ff00,0x000000ff,0x00ffffff]);','c.blit(0,0,2,2,&[0x00ff0000,0x0000ff00,0x000000ff,0x00ffffff]);c.rect(0,0,2,2,(0,0,0));')
  self.assertTrue(apply(project,'abc123',bad)['success'])
  bitmap_review={'scenarios':[{'name':'visible bitmap','events':'','region':[0,0,2,2],'min_initial_colors':4,'must_change':False,'expected_text':''}]}
  with self.assertRaisesRegex(ValueError,'FILLED rect'):smoke(project,'abc123',bitmap_review)
  with zipfile.ZipFile(report['archive']) as z:
   self.assertTrue(any(n.endswith('.exe') for n in z.namelist()));self.assertFalse(any('.application-job.json' in n for n in z.namelist()))
  Path('/results/runtime-pipeline.json').write_text(json.dumps(report))

if __name__=='__main__':unittest.main(verbosity=2)
