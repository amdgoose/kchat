#![cfg_attr(windows,windows_subsystem="windows")]
mod native;
use native::Application;
#[derive(Default)] struct Counter{i:i64}
impl Application for Counter{
    fn title(&self)->&str{"KChat - Compteur natif"}
    fn status(&self)->String{format!("Compteur : {}\nFenêtre Windows native, sans navigateur",self.i)}
    fn labels(&self)->Vec<String>{vec!["+1".into(),"-1".into(),"Zéro".into()]}
    fn columns(&self)->usize{3}
    fn click(&mut self,index:usize){match index{0=>self.i+=1,1=>self.i-=1,2=>self.i=0,_=>()}}
}
fn main(){if let Err(e)=native::run(Box::new(Counter::default())){eprintln!("{e}");std::process::exit(1);}}
#[cfg(test)] mod tests{use super::*;#[test] fn actions(){let mut c=Counter::default();c.click(0);assert_eq!(c.i,1);c.click(1);assert_eq!(c.i,0);c.click(1);assert_eq!(c.i,-1);c.click(2);assert_eq!(c.i,0);}}
