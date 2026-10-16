//! Native Windows controls, independent of the application model.
pub trait Application {
    fn title(&self)->&str;
    fn status(&self)->String;
    fn labels(&self)->Vec<String>;
    fn columns(&self)->usize;
    fn click(&mut self,index:usize);
}

#[cfg(not(windows))]
pub fn run(_:Box<dyn Application>)->Result<(),String>{
    Err("This is a native Windows desktop application. Build with --platform windows --desktop; no browser fallback.".into())
}

#[cfg(windows)]
mod windows {
    use super::Application;
    use std::{cell::RefCell,ffi::c_void,ptr::null_mut};
    type Handle=*mut c_void;
    #[repr(C)] struct Point{x:i32,y:i32}
    #[repr(C)] struct Msg{hwnd:Handle,message:u32,wparam:usize,lparam:isize,time:u32,pt:Point,private:u32}
    #[repr(C)] struct Class{style:u32,proc:Option<unsafe extern "system" fn(Handle,u32,usize,isize)->isize>,class_extra:i32,window_extra:i32,instance:Handle,icon:Handle,cursor:Handle,background:Handle,menu:*const u16,name:*const u16}
    #[link(name="user32")] extern "system" {
        fn RegisterClassW(class:*const Class)->u16;
        fn CreateWindowExW(ex:u32,class:*const u16,title:*const u16,style:u32,x:i32,y:i32,w:i32,h:i32,parent:Handle,menu:Handle,instance:Handle,param:Handle)->Handle;
        fn DefWindowProcW(hwnd:Handle,msg:u32,wp:usize,lp:isize)->isize;
        fn GetMessageW(msg:*mut Msg,hwnd:Handle,min:u32,max:u32)->i32;
        fn TranslateMessage(msg:*const Msg)->i32;
        fn DispatchMessageW(msg:*const Msg)->isize;
        fn SetWindowTextW(hwnd:Handle,text:*const u16)->i32;
        fn ShowWindow(hwnd:Handle,show:i32)->i32;
        fn UpdateWindow(hwnd:Handle)->i32;
        fn LoadCursorW(instance:Handle,name:*const u16)->Handle;
        fn SendMessageW(hwnd:Handle,msg:u32,wp:usize,lp:isize)->isize;
        fn DestroyWindow(hwnd:Handle)->i32;
        fn PostQuitMessage(code:i32);
    }
    #[link(name="kernel32")] extern "system" {fn GetModuleHandleW(name:*const u16)->Handle;}
    #[link(name="gdi32")] extern "system" {fn GetStockObject(index:i32)->Handle;}
    struct Ui{model:Box<dyn Application>,status:Handle,buttons:Vec<Handle>}
    thread_local!{static UI:RefCell<Option<Ui>>=const{RefCell::new(None)};}
    fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain(Some(0)).collect()}
    unsafe fn refresh(ui:&Ui){
        SetWindowTextW(ui.status,wide(&ui.model.status()).as_ptr());
        for (button,label) in ui.buttons.iter().zip(ui.model.labels()) {if !button.is_null(){SetWindowTextW(*button,wide(&label).as_ptr());}}
    }
    unsafe extern "system" fn procedure(hwnd:Handle,msg:u32,wp:usize,lp:isize)->isize{
        // Contain Rust panics at the FFI boundary. On an unexpected error close
        // this app; never unwind through the Windows message dispatcher.
        let result=std::panic::catch_unwind(||match msg{
            0x0111 if lp!=0 && wp>>16==0=>{ // WM_COMMAND / BN_CLICKED
                let id=wp&0xffff;
                UI.with(|cell|{let mut state=cell.borrow_mut();if let Some(ui)=state.as_mut(){if id>=100 && id<100+ui.buttons.len(){ui.model.click(id-100);refresh(ui);}}});0
            },
            0x0010=>{DestroyWindow(hwnd);0},
            0x0002=>{PostQuitMessage(0);0},
            _=>DefWindowProcW(hwnd,msg,wp,lp),
        });
        result.unwrap_or_else(|_|{PostQuitMessage(1);0})
    }
    pub fn run(model:Box<dyn Application>)->Result<(),String>{unsafe{
        let instance=GetModuleHandleW(std::ptr::null());let classname=wide("KChatNativeDesktopRust");
        let class=Class{style:3,proc:Some(procedure),class_extra:0,window_extra:0,instance,icon:null_mut(),cursor:LoadCursorW(null_mut(),32512usize as *const u16),background:16usize as Handle,menu:std::ptr::null(),name:classname.as_ptr()};
        if RegisterClassW(&class)==0{return Err(std::io::Error::last_os_error().to_string());}
        let labels=model.labels();let cols=model.columns().clamp(1,16);let rows=labels.len().div_ceil(cols);
        let width=(cols as i32*46+40).max(420);let height=rows as i32*40+140;
        // Caption, system menu and minimise button, fixed-size native window.
        let hwnd=CreateWindowExW(0,classname.as_ptr(),wide(model.title()).as_ptr(),0x00ca0000,i32::MIN,i32::MIN,width,height,null_mut(),null_mut(),instance,null_mut());
        if hwnd.is_null(){return Err(std::io::Error::last_os_error().to_string());}
        let font=GetStockObject(17); // DEFAULT_GUI_FONT, owned by Windows.
        let status=CreateWindowExW(0,wide("STATIC").as_ptr(),wide(&model.status()).as_ptr(),0x50000000,14,14,width-50,45,hwnd,null_mut(),instance,null_mut());
        if status.is_null(){DestroyWindow(hwnd);return Err("Cannot create status control".into());}
        SendMessageW(status,0x0030,font as usize,1);
        let mut buttons=Vec::new();
        for (i,label) in labels.iter().enumerate(){
            if label.is_empty(){buttons.push(null_mut());continue;}
            let button=CreateWindowExW(0,wide("BUTTON").as_ptr(),wide(label).as_ptr(),0x50010000,14+(i%cols) as i32*46,65+(i/cols) as i32*40,44,38,hwnd,(100+i) as Handle,instance,null_mut());
            if button.is_null(){DestroyWindow(hwnd);return Err("Cannot create button".into());}
            SendMessageW(button,0x0030,font as usize,1);buttons.push(button);
        }
        UI.with(|state|*state.borrow_mut()=Some(Ui{model,status,buttons}));
        ShowWindow(hwnd,5);UpdateWindow(hwnd);
        let mut msg:Msg=std::mem::zeroed();
        loop{let result=GetMessageW(&mut msg,null_mut(),0,0);if result==0{break;}if result<0{return Err(std::io::Error::last_os_error().to_string());}TranslateMessage(&msg);DispatchMessageW(&msg);}
        UI.with(|state|*state.borrow_mut()=None);
        if msg.wparam!=0{return Err("Window callback failed".into());}Ok(())
    }}
}
#[cfg(windows)] pub use windows::run;
