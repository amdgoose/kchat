//! Reusable Windows native canvas: keyboard, 40 ms timer, buffered GDI drawing.
//! All Windows declarations are isolated here; model tests run on Linux.
pub trait CanvasApplication {
    fn title(&self)->String;
    fn key(&mut self,key:u32);
    fn tick(&mut self);
    fn draw(&self,canvas:&Canvas);
    fn pointer(&mut self,_x:i32,_y:i32,_button:u8,_down:bool){}
    fn motion(&mut self,_x:i32,_y:i32){}
    fn wheel(&mut self,_x:i32,_y:i32,_delta:i32){}
    fn character(&mut self,_text:char){}
}
pub struct Canvas{#[cfg(windows)] dc:*mut std::ffi::c_void,#[cfg(not(windows))] trace:std::cell::RefCell<Vec<String>>,width:i32,height:i32}
#[cfg(not(windows))]fn quoted(s:&str)->String{let mut out=String::from("\"");for ch in s.chars(){match ch{'"'=>out.push_str("\\\""),'\\'=>out.push_str("\\\\"),'\n'=>out.push_str("\\n"),'\r'=>out.push_str("\\r"),'\t'=>out.push_str("\\t"),c if c.is_control()=>out.push_str(&format!("\\u{:04x}",c as u32)),c=>out.push(c)}}out.push('"');out}
impl Canvas {
    pub fn text_width(&self,text:&str)->i32{
        #[cfg(windows)]unsafe{return windows::text_width(self.dc,text);}
        #[cfg(not(windows))]return text.chars().count() as i32*8;
    }
    /// Outline only. rect() below FILLS its whole rectangle.
    pub fn frame(&self,x:i32,y:i32,w:i32,h:i32,rgb:(u8,u8,u8)){
        if w<=0||h<=0{return;}
        self.rect(x,y,w,1,rgb);self.rect(x,y+h-1,w,1,rgb);
        self.rect(x,y,1,h,rgb);self.rect(x+w-1,y,1,h,rgb);
    }
    pub fn size(&self)->(i32,i32){(self.width,self.height)}
    /// Pixels are packed 0x00RRGGBB, row-major, top to bottom. Cache computed
    /// images in the model; drawing only copies the pixels, no per-pixel GDI.
    pub fn blit(&self,x:i32,y:i32,w:i32,h:i32,pixels:&[u32]){
        if w<=0||h<=0||w>4096||h>4096||pixels.len()!=(w as usize)*(h as usize){return;}
        #[cfg(windows)]unsafe{windows::bitmap(self.dc,x,y,w,h,pixels);}
        #[cfg(not(windows))]{let hex:String=pixels.iter().map(|v|format!("{:06x}",v&0xffffff)).collect();self.trace.borrow_mut().push(format!("[\"blit\",{x},{y},{w},{h},\"{hex}\"]"));}
    }
    pub fn rect(&self,x:i32,y:i32,w:i32,h:i32,rgb:(u8,u8,u8)){
        #[cfg(windows)] unsafe{windows::rectangle(self.dc,x,y,w,h,rgb);}
        #[cfg(not(windows))]self.trace.borrow_mut().push(format!("[\"rect\",{x},{y},{w},{h},{},{},{}]",rgb.0,rgb.1,rgb.2));
    }
    pub fn text(&self,x:i32,y:i32,text:&str,rgb:(u8,u8,u8)){
        #[cfg(windows)] unsafe{windows::text(self.dc,x,y,text,rgb);}
        #[cfg(not(windows))]self.trace.borrow_mut().push(format!("[\"text\",{x},{y},{},{},{},{}]",quoted(text),rgb.0,rgb.1,rgb.2));
    }
}
#[cfg(not(windows))]
pub fn run(mut app:Box<dyn CanvasApplication>)->Result<(),String>{
    let args:Vec<String>=std::env::args().collect();
    if let Some(i)=args.iter().position(|s|s=="--kchat-smoke"){
        let input=args.get(i+1).ok_or("Missing smoke event file")?;
        let output=args.get(i+2).ok_or("Missing smoke output")?;
        let script=std::fs::read_to_string(input).map_err(|e|e.to_string())?;
        if script.len()>20000{return Err("Smoke script too long".into());}
        let c=Canvas{trace:std::cell::RefCell::new(Vec::new()),width:624,height:601};let mut frames=Vec::new();
        for line in script.lines(){
            let mut parts=line.split_whitespace();let cmd=parts.next().unwrap_or("");let values:Vec<i32>=parts.map(|v|v.parse().unwrap_or(0)).collect();
            match (cmd,values.as_slice()){
                ("K",[key])=>app.key(*key as u32),
                ("C",[ch])=>{if let Some(ch)=char::from_u32(*ch as u32){app.character(ch);}},
                ("W",[x,y,d])=>app.wheel(*x,*y,*d),
                ("D",[x,y,b])=>app.pointer(*x,*y,*b as u8,true),
                ("U",[x,y,b])=>app.pointer(*x,*y,*b as u8,false),
                ("M",[x,y])=>app.motion(*x,*y),
                ("T",[count])=>{for _ in 0..(*count).clamp(0,100){app.tick();}},
                ("S",[])=>{c.trace.borrow_mut().clear();app.draw(&c);frames.push(format!("{{\"title\":{},\"commands\":[{}]}}",quoted(&app.title()),c.trace.borrow().join(",")));},
                ("",_)=>(),_=>return Err("Invalid smoke event".into()),
            }
        }
        std::fs::write(output,format!("[{}]",frames.join(","))).map_err(|e|e.to_string())?;return Ok(());
    }
    Err("Native Windows application: compile --platform windows --desktop. Linux supports model tests and portable UI-event smoke tests only.".into())
}
#[cfg(windows)]
mod windows{
    use super::{Canvas,CanvasApplication};
    use std::{cell::RefCell,ffi::c_void,ptr::{null,null_mut}};
    type H=*mut c_void;
    #[repr(C)]struct Rect{left:i32,top:i32,right:i32,bottom:i32}
    #[repr(C)]struct Point{x:i32,y:i32}
    #[repr(C)]struct Size{cx:i32,cy:i32}
    #[repr(C)]struct Msg{hwnd:H,message:u32,wp:usize,lp:isize,time:u32,point:Point,private:u32}
    #[repr(C)]struct Paint{dc:H,erase:i32,rect:Rect,restore:i32,update:i32,reserved:[u8;32]}
    #[repr(C)]struct BitmapHeader{size:u32,width:i32,height:i32,planes:u16,bits:u16,compression:u32,image_size:u32,xppm:i32,yppm:i32,used:u32,important:u32}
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
        fn ScreenToClient(hwnd:H,point:*mut Point)->i32;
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
        fn GetTextExtentPoint32W(dc:H,text:*const u16,len:i32,size:*mut Size)->i32;
        fn CreateCompatibleDC(dc:H)->H;
        fn CreateCompatibleBitmap(dc:H,w:i32,h:i32)->H;
        fn DeleteDC(dc:H)->i32;
        fn BitBlt(dest:H,x:i32,y:i32,w:i32,h:i32,src:H,sx:i32,sy:i32,rop:u32)->i32;
        fn StretchDIBits(dc:H,x:i32,y:i32,dw:i32,dh:i32,sx:i32,sy:i32,sw:i32,sh:i32,bits:*const c_void,info:*const BitmapHeader,usage:u32,rop:u32)->i32;
    }
    thread_local!{static APP:RefCell<Option<Box<dyn CanvasApplication>>>=const{RefCell::new(None)};}
    fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain(Some(0)).collect()}
    fn color(c:(u8,u8,u8))->u32{u32::from(c.0)|(u32::from(c.1)<<8)|(u32::from(c.2)<<16)}
    pub unsafe fn text_width(dc:H,text:&str)->i32{let value=wide(text);let mut size=Size{cx:0,cy:0};GetTextExtentPoint32W(dc,value.as_ptr(),(value.len()-1) as i32,&mut size);size.cx}
    pub unsafe fn bitmap(dc:H,x:i32,y:i32,w:i32,h:i32,pixels:&[u32]){
        let info=BitmapHeader{size:40,width:w,height:-h,planes:1,bits:32,compression:0,image_size:(w*h*4) as u32,xppm:0,yppm:0,used:0,important:0};
        StretchDIBits(dc,x,y,w,h,0,0,w,h,pixels.as_ptr() as *const c_void,&info,0,0x00cc0020);
    }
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
        APP.with(|cell|if let Some(app)=cell.borrow().as_ref(){app.draw(&Canvas{dc:mem,width:w,height:h});});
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
            0x0200|0x0201|0x0202|0x0204|0x0205|0x020a=>{
                let mut p=Point{x:(lp as u16 as i16) as i32,y:((lp as usize>>16) as u16 as i16) as i32};
                if msg==0x020a{ScreenToClient(hwnd,&mut p);}
                APP.with(|cell|if let Some(app)=cell.borrow_mut().as_mut(){match msg{
                    0x0200=>app.motion(p.x,p.y),
                    0x020a=>app.wheel(p.x,p.y,((wp>>16) as u16 as i16) as i32),
                    _=>app.pointer(p.x,p.y,if msg==0x0204||msg==0x0205{2}else{1},msg==0x0201||msg==0x0204),
                }});InvalidateRect(hwnd,null(),0);0
            },
            0x0102=>{if let Some(ch)=char::from_u32(wp as u32){APP.with(|c|if let Some(app)=c.borrow_mut().as_mut(){app.character(ch);});InvalidateRect(hwnd,null(),0);}0},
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
