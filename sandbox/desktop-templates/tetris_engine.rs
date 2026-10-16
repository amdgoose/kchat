

// ============================================================
// Constantes
// ============================================================

pub const ROWS: usize = 20;
pub const COLS: usize = 10;
pub const BOARD_W: usize = 10;
pub const BOARD_H: usize = 20;
pub const START_ROW: i32 = 0;
pub const START_COL: i32 = 3;
pub const LEVEL_LINES: u32 = 10;
pub const CELL_S: i32 = 26;

// Couleurs RGB pour chaque type de pièce (indices 1..=7)
pub const COLORS: [(u8,u8,u8); 8] = [
    (40, 40, 40),   // 0 = fond grille
    (0, 0, 255),    // 1 = I
    (0, 100, 255),  // 2 = J
    (255, 165, 0),  // 3 = L
    (255, 255, 0),  // 4 = O
    (0, 200, 0),    // 5 = S
    (150, 0, 150),  // 6 = T
    (255, 0, 0),    // 7 = Z
];
pub const MAX_COLOR_IDX: usize = 7;

// ============================================================
// Types du jeu
// ============================================================

#[derive(Clone, Copy, PartialEq)]
pub enum PieceType {
    I = 0, J = 1, L = 2, O = 3, S = 4, T = 5, Z = 6,
}

impl PieceType {
    pub fn from_idx(i: usize) -> Self {
        match i {
            0 => PieceType::I, 1 => PieceType::J, 2 => PieceType::L,
            3 => PieceType::O, 4 => PieceType::S, 5 => PieceType::T,
            _ => PieceType::Z,
        }
    }

    pub fn as_usize(self) -> usize {
        self as usize
    }
}

#[derive(Clone, Copy)]
pub struct ActivePiece {
    pub ptype: PieceType,
    pub rotation: usize,
    pub row: i32,
    pub col: i32,
}

fn piece_shape(ptype: PieceType, rot: usize) -> [(i32,i32); 4] {
    let mut cells=match ptype {
        PieceType::I=>[(1,0),(1,1),(1,2),(1,3)],
        PieceType::J=>[(0,0),(1,0),(1,1),(1,2)],
        PieceType::L=>[(0,2),(1,0),(1,1),(1,2)],
        PieceType::O=>[(0,1),(0,2),(1,1),(1,2)],
        PieceType::S=>[(0,1),(0,2),(1,0),(1,1)],
        PieceType::T=>[(0,1),(1,0),(1,1),(1,2)],
        PieceType::Z=>[(0,0),(0,1),(1,1),(1,2)],
    };
    if ptype==PieceType::O{return cells;}
    let side=if ptype==PieceType::I{3}else{2};
    for _ in 0..rot%4{for cell in &mut cells{*cell=(cell.1,side-cell.0);}}
    cells
}

// ============================================================
// État principal du jeu
// ============================================================

pub struct Game {
    pub board: Vec<Vec<Option<u32>>>,
    pub current: ActivePiece,
    pub next_type: PieceType,
    pub score: u32,
    pub level: u32,
    pub lines: u32,
    pub high_score: u32,
    pub game_over: bool,
    pub drop_interval: u32,
    rng:u64,
}

impl Game {
    pub fn new() -> Self {
        let seed=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|v|v.as_nanos() as u64).unwrap_or(1);
        Self::with_seed(seed)
    }
    pub fn with_seed(seed:u64)->Self{
        let mut g=Game{board:vec![vec![None;COLS];ROWS],current:ActivePiece{ptype:PieceType::I,rotation:0,row:START_ROW,col:START_COL},next_type:PieceType::I,score:0,level:1,lines:0,high_score:0,game_over:false,drop_interval:600,rng:seed.max(1)};
        g.next_type=g.random_piece();g.spawn_next();g
    }
    fn random_piece(&mut self)->PieceType{
        self.rng^=self.rng<<13;self.rng^=self.rng>>7;self.rng^=self.rng<<17;
        PieceType::from_idx((self.rng%7) as usize)
    }

    fn can_place_locked(&self, cells: &[(i32,i32);4], row: i32, col: i32) -> bool {
        for &(dr, dc) in cells.iter() {
            let r = (row + dr) as usize;
            let c = (col + dc) as usize;
            if r >= ROWS || c >= COLS { return false; }
            if self.board[r][c].is_some() { return false; }
        }
        true
    }

    pub fn move_left(&mut self) {
        if self.game_over{return;}
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        if self.can_place_locked(&cells, self.current.row, self.current.col - 1) {
            self.current.col -= 1;
        }
    }

    pub fn move_right(&mut self) {
        if self.game_over{return;}
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        if self.can_place_locked(&cells, self.current.row, self.current.col + 1) {
            self.current.col += 1;
        }
    }

    pub fn soft_drop(&mut self) {
        if self.game_over{return;}
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        if self.can_place_locked(&cells, self.current.row + 1, self.current.col) {
            self.current.row += 1;
            self.score += 1;
        }
    }

    pub fn hard_drop(&mut self) {
        if self.game_over{return;}
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        let mut r = self.current.row;
        while self.can_place_locked(&cells, r + 1, self.current.col) { r += 1; }
        let dropped = (r - self.current.row) as u32 * 2;
        self.current.row = r;
        self.score += dropped;
        self.finish_piece();
    }

    pub fn rotate_cw(&mut self) {
        if self.game_over{return;}
        let next_rot = (self.current.rotation + 1) % 4;
        let cells = piece_shape(self.current.ptype, next_rot);
        if self.can_place_locked(&cells, self.current.row, self.current.col) {
            self.current.rotation = next_rot;
        }
    }

    pub fn tick(&mut self) {
        if self.game_over { return; }
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        if !self.can_place_locked(&cells, self.current.row + 1, self.current.col) {
            self.finish_piece();
        } else {
            self.current.row += 1;
        }
    }

    pub fn lock_piece(&mut self) {
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        let cidx = (self.current.ptype as u32) + 1;
        for &(dr, dc) in cells.iter() {
            let r = (self.current.row + dr) as usize;
            let c = (self.current.col + dc) as usize;
            if r < ROWS && c < COLS {
                self.board[r][c] = Some(cidx);
            }
        }
    }

    fn finish_piece(&mut self){
        self.lock_piece();self.clear_lines();self.high_score=self.high_score.max(self.score);self.spawn_next();
    }
    pub fn clear_lines(&mut self) {
        let before=self.board.len();
        self.board.retain(|row|row.iter().any(|cell|cell.is_none()));
        let count=before-self.board.len();
        for _ in 0..count{self.board.insert(0,vec![None;COLS]);}
        self.score+=[0,100,300,500,800][count.min(4)]*self.level;
        self.lines+=count as u32;self.level=self.lines/LEVEL_LINES+1;
        self.drop_interval=600u32.saturating_sub((self.level-1)*45).max(80);
        self.high_score=self.high_score.max(self.score);
    }

    pub fn spawn_next(&mut self) {

        self.current = ActivePiece {
            ptype: self.next_type,
            rotation: 0,
            row: START_ROW,
            col: START_COL,
        };
        self.next_type = self.random_piece();
        let cells = piece_shape(self.current.ptype, self.current.rotation);
        if !self.can_place_locked(&cells, self.current.row, self.current.col) {
            self.game_over = true;
        }
    }

    pub fn reset(&mut self) {
        self.board = vec![vec![None; COLS]; ROWS];
        self.high_score=self.high_score.max(self.score);
        self.score = 0; self.level = 1; self.lines = 0;
        self.high_score = self.high_score.max(self.score); self.game_over = false;
        self.drop_interval = 600;
        self.spawn_next();
    }

    pub fn current_cells(&self) -> [(i32,i32); 4] {
        piece_shape(self.current.ptype, self.current.rotation)
    }

    pub fn current_pos(&self) -> (i32, i32) {
        (self.current.row, self.current.col)
    }

    pub fn next_piece_type(&self) -> PieceType {
        self.next_type
    }

    pub fn ghost_row(&self) -> i32 {
        let cells = self.current_cells();
        let mut r = self.current.row;
        while self.can_place_locked(&cells, r + 1, self.current.col) { r += 1; }
        r
    }
}

// ============================================================
// Tests unitaires
// ============================================================

#[cfg(test)]
mod tests{
 use super::*;
 #[test]fn new_game(){let g=Game::with_seed(1);assert_eq!((g.score,g.lines,g.level),(0,0,1));assert!(!g.game_over);assert!(g.can_place_locked(&g.current_cells(),g.current.row,g.current.col));}
 #[test]fn movement(){let mut g=Game::with_seed(1);let x=g.current.col;g.move_left();assert_eq!(g.current.col,x-1);g.move_right();assert_eq!(g.current.col,x);}
 #[test]fn walls(){let mut g=Game::with_seed(2);for _ in 0..30{g.move_left();}let x=g.current.col;g.move_left();assert_eq!(g.current.col,x);assert!(g.can_place_locked(&g.current_cells(),g.current.row,x));}
 #[test]fn soft_drop_scores(){let mut g=Game::with_seed(3);let y=g.current.row;g.soft_drop();assert_eq!(g.current.row,y+1);assert_eq!(g.score,1);}
 #[test]fn hard_drop_locks_and_spawns(){let mut g=Game::with_seed(4);g.hard_drop();assert_eq!(g.board.iter().flatten().filter(|c|c.is_some()).count(),4);assert_eq!(g.current.row,START_ROW);assert!(g.score>0);assert!(!g.game_over);}
 #[test]fn adjacent_rows_clear_without_displacing_survivors(){let mut g=Game::with_seed(5);g.board[19]=vec![Some(1);10];g.board[18]=vec![Some(2);10];g.board[17][3]=Some(7);g.clear_lines();assert_eq!(g.lines,2);assert_eq!(g.score,300);assert_eq!(g.board[19][3],Some(7));assert_eq!(g.board.iter().flatten().filter(|c|c.is_some()).count(),1);}
 #[test]fn no_line_for_lock(){let mut g=Game::with_seed(6);g.hard_drop();assert_eq!(g.lines,0);}
 #[test]fn hard_drop_clears_and_scores(){let mut g=Game::with_seed(7);g.board[19]=vec![Some(2);10];for x in 3..7{g.board[19][x]=None;}g.current=ActivePiece{ptype:PieceType::I,rotation:0,row:0,col:3};g.hard_drop();assert_eq!(g.lines,1);assert!(g.score>=100);assert!(g.board.iter().flatten().all(|c|c.is_none()));}
 #[test]fn rotates_four_times(){for i in 0..7{let p=PieceType::from_idx(i);assert_eq!(piece_shape(p,0),piece_shape(p,4));for r in 0..4{let shape=piece_shape(p,r);let set:std::collections::HashSet<_>=shape.into_iter().collect();assert_eq!(set.len(),4);}}assert_ne!(piece_shape(PieceType::T,0),piece_shape(PieceType::T,2));}
 #[test]fn game_over_stops_updates(){let mut g=Game::with_seed(8);g.board[0]=vec![Some(1);10];g.board[1]=vec![Some(1);10];g.spawn_next();assert!(g.game_over);let board=g.board.clone();g.tick();g.hard_drop();g.move_left();assert_eq!(g.board,board);}
 #[test]fn restart_keeps_high_score(){let mut g=Game::with_seed(9);g.score=1234;g.game_over=true;g.reset();assert_eq!(g.high_score,1234);assert_eq!(g.score,0);assert!(!g.game_over);}
 #[test]fn level_and_speed_follow_cleared_lines(){let mut g=Game::with_seed(10);for _ in 0..10{g.board[19]=vec![Some(1);10];g.clear_lines();}assert_eq!(g.lines,10);assert_eq!(g.level,2);assert!(g.drop_interval<600);}
}

pub fn preview(piece:PieceType)->[(i32,i32);4]{piece_shape(piece,0)}
