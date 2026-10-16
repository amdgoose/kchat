#![cfg_attr(windows,windows_subsystem="windows")]
mod engine;
mod native_canvas;
use engine::{Game,ROWS,COLS};
use native_canvas::{Canvas,CanvasApplication};
struct Tetris{game:Game,elapsed:u32,paused:bool}
impl Tetris{fn new()->Self{Self{game:Game::new(),elapsed:0,paused:false}}}
const PALETTE:[(u8,u8,u8);8]=[(30,37,52),(60,205,220),(80,120,235),(240,155,65),(235,205,65),(90,195,115),(175,100,220),(230,85,100)];
impl CanvasApplication for Tetris{
 fn title(&self)->String{format!("KChat - Tetris natif | Score {} | Lignes {} | Niveau {}{}",self.game.score,self.game.lines,self.game.level,if self.game.game_over{" | FIN"}else if self.paused{" | PAUSE"}else{""})}
 fn key(&mut self,key:u32){
  if key==82{self.game.reset();self.elapsed=0;self.paused=false;return;}
  if key==80{self.paused=!self.paused;return;}
  if self.paused||self.game.game_over{return;}
  match key{37=>self.game.move_left(),39=>self.game.move_right(),40=>self.game.soft_drop(),38|88|33=>self.game.rotate_cw(),32|34=>{self.game.hard_drop();self.elapsed=0;},_=>()}
 }
 fn tick(&mut self){if self.paused||self.game.game_over{return;}self.elapsed+=40;if self.elapsed>=self.game.drop_interval{self.elapsed-=self.game.drop_interval;self.game.tick();}}
 fn draw(&self,c:&Canvas){
  let (x,y,size)=(24,34,26);
  c.text(24,10,"TETRIS - DESKTOP NATIF",(230,238,255));
  for row in 0..ROWS{for col in 0..COLS{let color=self.game.board[row][col].map(|v|PALETTE[(v as usize).min(7)]).unwrap_or(PALETTE[0]);c.rect(x+col as i32*size,y+row as i32*size,size-1,size-1,color);}}
  if !self.game.game_over{
   let shape=self.game.current_cells();let ghost=self.game.ghost_row();
   for (row,col) in shape{let gy=ghost+row;let gx=self.game.current.col+col;if gy>=0&&gy<20&&gx>=0&&gx<10{c.rect(x+gx*size+7,y+gy*size+7,size-15,size-15,(90,100,120));}}
   for (row,col) in self.game.current_cells(){let yy=self.game.current.row+row;let xx=self.game.current.col+col;if yy>=0&&yy<20&&xx>=0&&xx<10{c.rect(x+xx*size,y+yy*size,size-1,size-1,PALETTE[self.game.current.ptype.as_usize()+1]);}}
  }
  let white=(220,230,245);let blue=(140,180,225);
  for (i,text) in [format!("Score : {}",self.game.score),format!("Lignes : {}",self.game.lines),format!("Niveau : {}",self.game.level),format!("Meilleur : {}",self.game.high_score)].iter().enumerate(){c.text(320,45+i as i32*32,text,white);}
  c.text(320,195,"Prochaine piece",blue);
  let next=self.game.next_piece_type();
  // Preview uses the same shapes as the engine, never a generic square.
  for (row,col) in engine::preview(next){c.rect(330+col*22,225+row*22,21,21,PALETTE[next.as_usize()+1]);}
  for (i,text) in ["Fleches : deplacer","Haut / X : tourner","Espace : chute","P : pause","R : nouvelle partie"].iter().enumerate(){c.text(320,340+i as i32*28,text,blue);}
  c.text(24,570,if self.game.game_over{"PARTIE TERMINEE - R pour recommencer"}else if self.paused{"PAUSE - P pour continuer"}else{"Jeu natif Windows - grille 10 x 20"},white);
 }
}
fn main(){if let Err(error)=native_canvas::run(Box::new(Tetris::new())){eprintln!("{error}");std::process::exit(1);}}
#[cfg(test)]mod tests{use super::*;#[test]fn pause_blocks_time_and_input(){let mut t=Tetris::new();t.key(80);let row=t.game.current.row;let col=t.game.current.col;for _ in 0..100{t.tick();}t.key(37);assert_eq!((t.game.current.row,t.game.current.col),(row,col));t.key(82);assert!(!t.paused);assert_eq!(t.game.score,0);}#[test]fn clock_drives_gravity(){let mut t=Tetris::new();let row=t.game.current.row;for _ in 0..15{t.tick();}assert_eq!(t.game.current.row,row+1);}}
