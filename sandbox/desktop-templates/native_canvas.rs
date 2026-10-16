//! Reusable Windows native canvas: keyboard, 40 ms timer, buffered GDI drawing.
//! All Windows declarations are isolated here; model tests run on Linux.
pub trait CanvasApplication {
    fn title(&self)->String;
    fn key(&mut self,key:u32);
    fn tick(&mut self);
    fn draw(&self,canvas:&Canvas);
}
pub struct Canvas{#[cfg(windows)] dc:*mut std::ffi::c_void}
impl Canvas {
    pub fn rect(&self,x:i32,y:i32,w:i32,h:i32,rgb:(u8,u8,u8)){
        #[cfg(windows)] unsafe{windows::rectangle(self.dc,x,y,w,h,rgb);}
        #[cfg(not(windows))] let _=(x,y,w,h,rgb);
    }
    pub fn text(&self,x:i32,y:i32,text:&str,rgb:(u8,u8,u8)){
        #[cfg(windows)] unsafe{windows::text(self.dc,x,y,text,rgb);}
        #[cfg(not(windows))] let _=(x,y,text,rgb);
    }
}
#[cfg(not(windows))]
pub fn run(_:Box<dyn CanvasApplication>)->Result<(),String>{Err("Native Windows application: compile --platform windows --desktop. Linux supports model tests only.".into())}
#[cfg(windows)]
mod windows{
    use super::{Canvas,CanvasApplication};
    use std::{cell::RefCell,ffi::c_void,ptr::{null,null_mut}};
    type H=*mut c_void;
    #[repr(C)]struct Rect{left:i32,top:i32,right:i32,bottom:i32}
    #[repr(C)]struct Point{x:i32,y:i32}
    #[repr(C)]struct Msg{hwnd:H,message:u32,wp:usize,lp:isize,time:u32,point:Point,private:u32}
    #[repr(C)]struct Paint{dc:H,erase:i32,rect:Rect,restore:i32,update:i32,reserved:[u8;32]}
    #[repr(C)]struct Class{style:u32,proc:Option<unsafe extern "system" fn(H,u32,usize,isize)->isize>,class_extra:i32,window_extra:i32,instance:H,icon:H,cursor:H,background:H,menu:*const u16,name:*const u16}
    #[link(name="user32")]extern "system"{
        fn RegisterClassW(class:*const Class)->u16;
        fn CreateWindowExW(ex:u32,class:*const u16,title:*const u16,style:u32,x:i32,y:i32,w:i32,h:i32,parent:H,menu:H,instance:H,param:H)->H;
        fn DefWindowProcW(hwnd:H,msg:u32,wp:usize,lp:isize)->isize;
        fn GetMessageW(msg:*mut Msg,hwnd:H,min:u32,max:u32)->i32;
        fn TranslateMessage(msg:*const Msg)->i32;
        fn DispatchMessageW(msg:*const Msg)->isize;
        fn BeginPaint(hwnd:H,paint:*mut Paint)->H;
        fn EndPaint(hwnd:H,paint:*const Paint)->i32;
        fn FillRect(dc:H,rect:*const Rect,brush:H)->i32;
        fn GetClientRect(hwnd:H,rect:*mut Rect)->i32;
        fn InvalidateRect(hwnd:H,rect:*const Rect,erase:i32)->i32;
        fn SetWindowTextW(hwnd:H,text:*const u16)->i32;
        fn ShowWindow(hwnd:H,show:i32)->i32;
        fn UpdateWindow(hwnd:H)->i32;
        fn LoadCursorW(instance:H,name:*const u16)->H;
        fn SetTimer(hwnd:H,id:usize,ms:u32,callback:Option<unsafe extern "system" fn(H,u32,usize,u32)>)->usize;
        fn KillTimer(hwnd:H,id:usize)->i32;
        fn DestroyWindow(hwnd:H)->i32;
        fn PostQuitMessage(code:i32);
    }
    #[link(name="kernel32")]extern "system"{fn GetModuleHandleW(name:*const u16)->H;}
    #[link(name="gdi32")]extern "system"{
        fn CreateSolidBrush(color:u32)->H;
        fn DeleteObject(object:H)->i32;
        fn SelectObject(dc:H,object:H)->H;
        fn GetStockObject(index:i32)->H;
        fn SetBkMode(dc:H,mode:i32)->i32;
        fn SetTextColor(dc:H,color:u32)->u32;
        fn TextOutW(dc:H,x:i32,y:i32,text:*const u16,len:i32)->i32;
        fn CreateCompatibleDC(dc:H)->H;
        fn CreateCompatibleBitmap(dc:H,w:i32,h:i32)->H;
        fn DeleteDC(dc:H)->i32;
        fn BitBlt(dest:H,x:i32,y:i32,w:i32,h:i32,src:H,sx:i32,sy:i32,rop:u32)->i32;
    }
    thread_local!{static APP:RefCell<Option<Box<dyn CanvasApplication>>>=const{RefCell::new(None)};}
    fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain(Some(0)).collect()}
    fn color(c:(u8,u8,u8))->u32{u32::from(c.0)|(u32::from(c.1)<<8)|(u32::from(c.2)<<16)}
    pub unsafe fn rectangle(dc:H,x:i32,y:i32,w:i32,h:i32,rgb:(u8,u8,u8)){
        let brush=CreateSolidBrush(color(rgb));if !brush.is_null(){FillRect(dc,&Rect{left:x,top:y,right:x+w,bottom:y+h},brush);DeleteObject(brush);}
    }
    pub unsafe fn text(dc:H,x:i32,y:i32,s:&str,rgb:(u8,u8,u8)){
        SetBkMode(dc,1);SetTextColor(dc,color(rgb));let text=wide(s);TextOutW(dc,x,y,text.as_ptr(),(text.len()-1) as i32);
    }
    unsafe fn paint(hwnd:H){
        let mut p:Paint=std::mem::zeroed();let dc=BeginPaint(hwnd,&mut p);
        if dc.is_null(){return;}
        let mut rect:Rect=std::mem::zeroed();GetClientRect(hwnd,&mut rect);
        let w=rect.right.max(1);let h=rect.bottom.max(1);
        let mem=CreateCompatibleDC(dc);let bitmap=CreateCompatibleBitmap(dc,w,h);
        if mem.is_null()||bitmap.is_null(){if !mem.is_null(){DeleteDC(mem);}if !bitmap.is_null(){DeleteObject(bitmap);}EndPaint(hwnd,&p);return;}
        let old=SelectObject(mem,bitmap);let old_font=SelectObject(mem,GetStockObject(17));
        rectangle(mem,0,0,w,h,(18,22,34));
        APP.with(|cell|if let Some(app)=cell.borrow().as_ref(){app.draw(&Canvas{dc:mem});});
        BitBlt(dc,0,0,w,h,mem,0,0,0x00cc0020);
        SelectObject(mem,old_font);SelectObject(mem,old);DeleteObject(bitmap);DeleteDC(mem);EndPaint(hwnd,&p);
    }
    unsafe extern "system" fn proc(hwnd:H,msg:u32,wp:usize,lp:isize)->isize{
        let result=std::panic::catch_unwind(||match msg{
            0x0100|0x0113=>{ // WM_KEYDOWN / WM_TIMER
                APP.with(|cell|{if let Some(app)=cell.borrow_mut().as_mut(){if msg==0x0100{app.key(wp as u32);}else{app.tick();}SetWindowTextW(hwnd,wide(&app.title()).as_ptr());}});
                InvalidateRect(hwnd,null(),0);0
            },
            0x000f=>{paint(hwnd);0},
            0x0014=>1, // Background drawn into the buffered frame.
            0x0010=>{DestroyWindow(hwnd);0},
            0x0002=>{KillTimer(hwnd,1);PostQuitMessage(0);0},
            _=>DefWindowProcW(hwnd,msg,wp,lp),
        });result.unwrap_or_else(|_|{PostQuitMessage(1);0})
    }
    pub fn run(app:Box<dyn CanvasApplication>)->Result<(),String>{unsafe{
        let instance=GetModuleHandleW(null());let name=wide("KChatNativeCanvasRust");
        let wc=Class{style:3,proc:Some(proc),class_extra:0,window_extra:0,instance,icon:null_mut(),cursor:LoadCursorW(null_mut(),32512usize as *const u16),background:null_mut(),menu:null(),name:name.as_ptr()};
        if RegisterClassW(&wc)==0{return Err(std::io::Error::last_os_error().to_string());}
        let title=wide(&app.title());
        let hwnd=CreateWindowExW(0,name.as_ptr(),title.as_ptr(),0x00ca0000,i32::MIN,i32::MIN,640,640,null_mut(),null_mut(),instance,null_mut());
        if hwnd.is_null(){return Err(std::io::Error::last_os_error().to_string());}
        APP.with(|cell|*cell.borrow_mut()=Some(app));
        if SetTimer(hwnd,1,40,None)==0{DestroyWindow(hwnd);APP.with(|c|*c.borrow_mut()=None);return Err("Cannot start native game timer".into());}
        ShowWindow(hwnd,5);UpdateWindow(hwnd);
        let mut msg:Msg=std::mem::zeroed();loop{let value=GetMessageW(&mut msg,null_mut(),0,0);if value==0{break;}if value<0{return Err(std::io::Error::last_os_error().to_string());}TranslateMessage(&msg);DispatchMessageW(&msg);}
        APP.with(|cell|*cell.borrow_mut()=None);
        if msg.wp!=0{return Err("Native canvas callback failed".into());}Ok(())
    }}
}
#[cfg(windows)]pub use windows::run;
