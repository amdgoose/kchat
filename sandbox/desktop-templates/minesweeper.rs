#![cfg_attr(windows,windows_subsystem="windows")]
mod native;
use native::Application;
const N:usize=9;const MINES:usize=10;
struct Game{mine:[bool;N*N],open:[bool;N*N],flag:[bool;N*N],seed:u64,started:bool,lost:bool,flag_mode:bool}
impl Game{
    fn new(seed:u64)->Self{Self{mine:[false;N*N],open:[false;N*N],flag:[false;N*N],seed:seed.max(1),started:false,lost:false,flag_mode:false}}
    fn neighbors(i:usize)->Vec<usize>{let (x,y)=(i%N,i/N);let mut out=vec![];for yy in y.saturating_sub(1)..=(y+1).min(N-1){for xx in x.saturating_sub(1)..=(x+1).min(N-1){if yy*N+xx!=i{out.push(yy*N+xx);}}}out}
    fn count(&self,i:usize)->usize{Self::neighbors(i).iter().filter(|&&j|self.mine[j]).count()}
    fn won(&self)->bool{self.started&&!self.lost&&(0..N*N).all(|i|self.mine[i]||self.open[i])}
    fn place(&mut self,safe:usize){let mut candidates:Vec<_>=(0..N*N).filter(|&i|i!=safe&&!Self::neighbors(safe).contains(&i)).collect();for i in (1..candidates.len()).rev(){self.seed^=self.seed<<13;self.seed^=self.seed>>7;self.seed^=self.seed<<17;let j=(self.seed as usize)%(i+1);candidates.swap(i,j);}for &i in &candidates[..MINES]{self.mine[i]=true;}self.started=true;}
    fn reveal(&mut self,i:usize){if i>=N*N||self.open[i]||self.flag[i]||self.lost||self.won(){return;}if !self.started{self.place(i);}if self.mine[i]{self.lost=true;self.open[i]=true;return;}let mut stack=vec![i];while let Some(j)=stack.pop(){if self.open[j]||self.flag[j]||self.mine[j]{continue;}self.open[j]=true;if self.count(j)==0{stack.extend(Self::neighbors(j));}}}
    fn toggle(&mut self,i:usize){if i<N*N&&!self.open[i]&&!self.lost&&!self.won(){self.flag[i]=!self.flag[i];}}
}
impl Application for Game{
    fn title(&self)->&str{"KChat - Démineur desktop natif"}
    fn status(&self)->String{format!("{} | Drapeaux : {} / 10\nNouv = nouvelle partie ; Mode = découvrir / drapeau",if self.lost{"Perdu"}else if self.won(){"Gagné !"}else if self.flag_mode{"Mode drapeau"}else{"Mode découvrir"},self.flag.iter().filter(|&&b|b).count())}
    fn labels(&self)->Vec<String>{let mut labels=vec!["Nouv".into(),"Mode".into()];labels.extend((0..7).map(|_|"".into()));labels.extend((0..N*N).map(|i|if self.lost&&self.mine[i]{"*".into()}else if self.flag[i]{"F".into()}else if !self.open[i]{"·".into()}else if self.count(i)==0{" ".into()}else{self.count(i).to_string()}));labels}
    fn columns(&self)->usize{N}
    fn click(&mut self,index:usize){match index{0=>*self=Game::new(self.seed.wrapping_add(1)),1=>self.flag_mode=!self.flag_mode,9..=89=>{if self.flag_mode{self.toggle(index-9);}else{self.reveal(index-9);}},_=>()}}
}
fn main(){let seed=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|v|v.as_nanos() as u64).unwrap_or(1);if let Err(e)=native::run(Box::new(Game::new(seed))){eprintln!("{e}");std::process::exit(1);}}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn first_click_safe_all_cells(){for seed in 1..8{for i in 0..81{let mut g=Game::new(seed);g.reveal(i);assert!(!g.lost);assert_eq!(g.count(i),0);assert_eq!(g.mine.iter().filter(|&&b|b).count(),10);assert!(g.open[i]);}}}
    #[test]fn flags_block_reveal(){let mut g=Game::new(1);g.toggle(40);g.reveal(40);assert!(!g.started);g.toggle(40);g.reveal(40);assert!(g.started);}
    #[test]fn neighbors_edges(){assert_eq!(Game::neighbors(0).len(),3);assert_eq!(Game::neighbors(4).len(),5);assert_eq!(Game::neighbors(40).len(),8);}
    #[test]fn flood_opens_zero_area(){let mut g=Game::new(3);g.reveal(40);assert!(g.open.iter().filter(|&&b|b).count()>1);}
    #[test]fn mine_ends_game(){let mut g=Game::new(4);g.reveal(0);let mine=g.mine.iter().position(|&b|b).unwrap();g.reveal(mine);assert!(g.lost);let old=g.open;g.reveal(80);assert_eq!(g.open,old);}
    #[test]fn all_safe_wins(){let mut g=Game::new(5);g.reveal(0);for i in 0..81{if !g.mine[i]{g.reveal(i);}}assert!(g.won());}
    #[test]fn ui_modes_and_restart(){let mut g=Game::new(6);g.click(1);g.click(49);assert!(g.flag[40]);assert!(g.status().contains("1 / 10"));g.click(0);assert!(!g.flag_mode);assert!(!g.started);assert!(!g.flag[40]);assert_eq!(g.labels().len(),90);}
    #[test]fn invalid_cells_ignored(){let mut g=Game::new(7);g.reveal(999);g.toggle(999);g.click(1000);assert!(!g.started);}
}
