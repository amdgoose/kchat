#![cfg_attr(windows,windows_subsystem="windows")]
mod native_canvas;
use native_canvas::{Canvas,CanvasApplication};
struct Demo{x:i32,y:i32,paused:bool,frames:u64}
impl Demo{fn new()->Self{Self{x:100,y:100,paused:false,frames:0}}}
impl CanvasApplication for Demo{
    fn title(&self)->String{format!("KChat - Canvas natif | x={} y={} | {}",self.x,self.y,if self.paused{"Pause"}else{"Animation"})}
    fn key(&mut self,key:u32){match key{37=>self.x=(self.x-10).max(0),39=>self.x=(self.x+10).min(560),38=>self.y=(self.y-10).max(0),40=>self.y=(self.y+10).min(500),80=>self.paused=!self.paused,82=>*self=Self::new(),_=>()}}
    fn tick(&mut self){if !self.paused{self.frames+=1;}}
    fn draw(&self,c:&Canvas){c.text(16,16,"Base native : fleches = deplacer, P = pause, R = reset",(235,240,255));c.rect(self.x,self.y,40,40,(70,170,240));c.text(16,550,&format!("Images : {}",self.frames),(180,200,220));}
}
fn main(){if let Err(e)=native_canvas::run(Box::new(Demo::new())){eprintln!("{e}");std::process::exit(1);}}
#[cfg(test)]mod tests{use super::*;#[test]fn input_and_pause(){let mut d=Demo::new();d.key(37);assert_eq!(d.x,90);d.tick();assert_eq!(d.frames,1);d.key(80);d.tick();assert_eq!(d.frames,1);d.key(82);assert_eq!(d.x,100);assert!(!d.paused);}}
