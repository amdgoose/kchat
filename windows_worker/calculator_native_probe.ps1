param([Parameter(Mandatory=$true)][string]$InputFile)
$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;using System.Text;using System.Runtime.InteropServices;
public static class SurfaceNativeQa {
 public static string Title;
 static IntPtr LaunchedProcess;
 [DllImport("kernel32.dll")]static extern uint WaitForSingleObject(IntPtr h,uint milliseconds);
 [DllImport("kernel32.dll")]static extern bool GetExitCodeProcess(IntPtr h,out uint code);
 public static bool WaitExit(int milliseconds){return WaitForSingleObject(LaunchedProcess,(uint)milliseconds)==0;}
 public static uint ExitCode(){uint code;if(!GetExitCodeProcess(LaunchedProcess,out code))throw new Exception("GetExitCodeProcess failed");return code;}
 public static void Release(){if(LaunchedProcess!=IntPtr.Zero){CloseHandle(LaunchedProcess);LaunchedProcess=IntPtr.Zero;}}
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]struct StartInfo {
  public int cb;public string reserved,desktop,title;public uint x,y,xsize,ysize,xchars,ychars,fill,flags;
  public ushort show,reservedSize;public IntPtr reservedPtr,stdin,stdout,stderr;
 }
 [StructLayout(LayoutKind.Sequential)]struct ProcessInfo {public IntPtr process,thread;public int pid,tid;}
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]static extern bool CreateProcess(string exe,StringBuilder args,IntPtr p,IntPtr t,bool inherit,uint flags,IntPtr env,string cwd,ref StartInfo si,out ProcessInfo pi);
 [DllImport("kernel32.dll")]static extern bool CloseHandle(IntPtr h);
 public static System.Diagnostics.Process Launch(string exe){
  var si=new StartInfo();si.cb=Marshal.SizeOf(typeof(StartInfo));si.flags=1;si.show=1;
  ProcessInfo pi;if(!CreateProcess(exe,new StringBuilder("\""+exe+"\""),IntPtr.Zero,IntPtr.Zero,false,0,IntPtr.Zero,System.IO.Path.GetDirectoryName(exe),ref si,out pi))throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
  LaunchedProcess=pi.process;CloseHandle(pi.thread);return System.Diagnostics.Process.GetProcessById(pi.pid);
 }
 public delegate bool Visit(IntPtr h,IntPtr p);
 [DllImport("user32.dll")]static extern bool EnumWindows(Visit v,IntPtr p);
 [DllImport("user32.dll")]static extern bool EnumChildWindows(IntPtr parent,Visit v,IntPtr p);
 [DllImport("user32.dll")]static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern int GetClassName(IntPtr h,StringBuilder s,int n);
 [DllImport("user32.dll")]public static extern IntPtr GetDlgItem(IntPtr h,int id);
 [DllImport("user32.dll",EntryPoint="GetWindowLongW")]public static extern int Style(IntPtr h,int index);
 [DllImport("user32.dll")]public static extern bool IsWindowVisible(IntPtr h);
 public static bool RequestedVisible(IntPtr h){return (Style(h,-16)&0x10000000)!=0;}
 [DllImport("user32.dll")]public static extern bool IsWindowEnabled(IntPtr h);
 [DllImport("user32.dll",EntryPoint="SendMessageW",CharSet=CharSet.Unicode)]static extern IntPtr SendText(IntPtr h,uint m,IntPtr w,string s);
 [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",CharSet=CharSet.Unicode,SetLastError=true)]static extern IntPtr ReadText(IntPtr h,uint m,IntPtr w,StringBuilder s,uint flags,uint timeout,out IntPtr result);
 [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",SetLastError=true)]static extern IntPtr Send(IntPtr h,uint m,IntPtr w,IntPtr l,uint flags,uint timeout,out IntPtr result);
 public static IntPtr Find(int pid){IntPtr found=IntPtr.Zero;EnumWindows((h,p)=>{uint id;GetWindowThreadProcessId(h,out id);var s=new StringBuilder(256);GetWindowText(h,s,256);if(id==pid && s.ToString().IndexOf(Title,StringComparison.OrdinalIgnoreCase)>=0 && RequestedVisible(h)){found=h;return false;}return true;},IntPtr.Zero);return found;}
 public static IntPtr FindAny(int pid){IntPtr found=IntPtr.Zero;EnumWindows((h,p)=>{uint id;GetWindowThreadProcessId(h,out id);var s=new StringBuilder(256);GetWindowText(h,s,256);if(id==pid && s.ToString().IndexOf(Title,StringComparison.OrdinalIgnoreCase)>=0){found=h;return false;}return true;},IntPtr.Zero);return found;}
 [DllImport("user32.dll")]public static extern bool ShowWindow(IntPtr h,int show);
 public static string Text(IntPtr h){var s=new StringBuilder(1024);IntPtr reply;if(ReadText(h,13,new IntPtr(s.Capacity),s,3,2000,out reply)==IntPtr.Zero)throw new Exception("Native control read failed or timed out: "+Marshal.GetLastWin32Error());return s.ToString();}
 public static string Class(IntPtr h){var s=new StringBuilder(256);GetClassName(h,s,256);return s.ToString();}
 public static IntPtr NamedButton(IntPtr parent,string label){IntPtr found=IntPtr.Zero;int count=0;EnumChildWindows(parent,(h,p)=>{if(Class(h)=="Button" && Text(h).Replace("&","")==label){found=h;count++;}return true;},IntPtr.Zero);return count>0?found:IntPtr.Zero;}
 static bool IsZero(string text){double n;return double.TryParse(text.Trim().Replace(',','.'),System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture,out n) && n==0.0;}
 public static IntPtr Display(IntPtr parent){foreach(string cls in new[]{"Edit","Static"}){IntPtr found=IntPtr.Zero;int count=0;EnumChildWindows(parent,(h,p)=>{if(Class(h)==cls && IsZero(Text(h)) && RequestedVisible(h)){found=h;count++;}return true;},IntPtr.Zero);if(count==1)return found;}return IntPtr.Zero;}
 [StructLayout(LayoutKind.Sequential)]struct Rect {public int left,top,right,bottom;}
 [StructLayout(LayoutKind.Sequential)]struct GuiThreadInfo {public int cbSize;public uint flags;public IntPtr active,focus,capture,menuOwner,moveSize,caret;public Rect caretRect;}
 [DllImport("user32.dll")]static extern bool GetGUIThreadInfo(uint tid,ref GuiThreadInfo info);
 [DllImport("user32.dll")]public static extern bool PrintWindow(IntPtr h,IntPtr dc,uint flags);
 [DllImport("user32.dll")]static extern bool GetWindowRect(IntPtr h,out Rect r);
 public static int[] Dimensions(IntPtr h){Rect r;if(!GetWindowRect(h,out r))throw new Exception("GetWindowRect failed");return new[]{r.right-r.left,r.bottom-r.top};}
 [DllImport("user32.dll")]static extern bool IsChild(IntPtr parent,IntPtr child);
 public static IntPtr KeyboardTarget(IntPtr root){uint pid;uint tid=GetWindowThreadProcessId(root,out pid);var g=new GuiThreadInfo();g.cbSize=Marshal.SizeOf(typeof(GuiThreadInfo));if(GetGUIThreadInfo(tid,ref g) && g.focus!=IntPtr.Zero && (g.focus==root || IsChild(root,g.focus)))return g.focus;return root;}
 public static void Char(IntPtr h,char c){PostMessageW(KeyboardTarget(h),258,new IntPtr((int)c),new IntPtr(1));}
 [DllImport("user32.dll")]static extern uint MapVirtualKeyW(uint code,uint mapType);
 public static void Key(IntPtr h,int code){h=KeyboardTarget(h);uint scan=MapVirtualKeyW((uint)code,0)<<16;PostMessageW(h,256,new IntPtr(code),new IntPtr((int)(scan|1)));PostMessageW(h,257,new IntPtr(code),new IntPtr(unchecked((int)(scan|0xC0000001))));}
 public static string Controls(IntPtr parent){var output=new StringBuilder();EnumChildWindows(parent,(h,p)=>{output.AppendLine(Class(h)+"|"+Text(h)+"|"+RequestedVisible(h));return output.Length<12000;},IntPtr.Zero);return output.ToString();}
 public static void SetText(IntPtr h,string text){if(SendText(h,12,IntPtr.Zero,text)==IntPtr.Zero)throw new Exception("WM_SETTEXT failed");}
 public static void Click(IntPtr h){IntPtr reply;if(Send(h,245,IntPtr.Zero,IntPtr.Zero,3,2000,out reply)==IntPtr.Zero)throw new Exception("Native BM_CLICK failed or timed out: "+Marshal.GetLastWin32Error());}
 [DllImport("user32.dll")]static extern bool PostMessageW(IntPtr h,uint m,IntPtr w,IntPtr l);
 public static bool Close(IntPtr h){return PostMessageW(h,16,IntPtr.Zero,IntPtr.Zero);}
}
'@
$job=Get-Content -LiteralPath $InputFile -Raw|ConvertFrom-Json
[SurfaceNativeQa]::Title=$job.name
$passed=[Collections.Generic.List[string]]::new();$failures=[Collections.Generic.List[string]]::new()
$process=$null
$result=@{success=$false;project=$job.project;build=$job.build;method='Protected worker validator on compiled publish output; native Win32 controls on isolated Windows desktop; BM_CLICK, WM_GETTEXT, keyboard messages routed to current native focus via GetGUIThreadInfo; no visual inspection'}
$result.profile='calculator-native-v2'
$result.proof_nonce=$job.proof_nonce
$result.started_utc=[DateTime]::UtcNow.ToString('o');$result.probe_revision='kcalc-native-v2-keyboard-queue';$result.control_discovery=$job.control_discovery
$result.executable_sha256=(Get-FileHash -LiteralPath $job.executable -Algorithm SHA256).Hash.ToLowerInvariant()
$dll=[IO.Path]::ChangeExtension($job.executable,'.dll')
if(Test-Path -LiteralPath $dll){$result.managed_application_sha256=(Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash.ToLowerInvariant()}
$result.noninteractive_desktop=$true;$result.visibility_basis='WS_VISIBLE styles on the application and each child; desktop ancestor intentionally noninteractive; no visual inspection'
try {
 $info=New-Object Diagnostics.ProcessStartInfo
 $info.FileName=$job.executable;$info.WorkingDirectory=Split-Path $job.executable
 $info.UseShellExecute=$false;$info.CreateNoWindow=$false
 $info.WindowStyle=[Diagnostics.ProcessWindowStyle]::Normal
 # The surrounding compiler launcher hides command windows. Explicitly use a
 # normal GUI startup request, rather than inherit that hidden launch state.
 $process=[SurfaceNativeQa]::Launch($job.executable)
 $deadline=(Get-Date).AddSeconds(20)
 do {Start-Sleep -Milliseconds 150;$process.Refresh();$handle=[SurfaceNativeQa]::Find($process.Id)} while(-not $process.HasExited -and $handle -eq [IntPtr]::Zero -and (Get-Date) -lt $deadline)
 if($process.HasExited){throw "Application exited before surface window: $($process.ExitCode)"}
 if($handle -eq [IntPtr]::Zero){
  $any=[SurfaceNativeQa]::FindAny($process.Id)
  $result.window_diagnostic=@{handle=$any.ToInt64();class=[SurfaceNativeQa]::Class($any);style=[SurfaceNativeQa]::Style($any,-16);visible=[SurfaceNativeQa]::IsWindowVisible($any);children=@()}
  foreach($id in 101,102,103,104){$child=[SurfaceNativeQa]::GetDlgItem($any,$id);$result.window_diagnostic.children+=@{id=$id;handle=$child.ToInt64();class=[SurfaceNativeQa]::Class($child);style=[SurfaceNativeQa]::Style($child,-16);visible=[SurfaceNativeQa]::IsWindowVisible($child)}}
  [SurfaceNativeQa]::ShowWindow($any,5)|Out-Null
  $result.window_diagnostic.visible_after_diagnostic_show=[SurfaceNativeQa]::IsWindowVisible($any)
  throw 'Native window did not become visible without external ShowWindow; diagnostic recorded'
 }
 Start-Sleep -Milliseconds 250

 $initialTitle=[SurfaceNativeQa]::Text($handle)
 $display=[SurfaceNativeQa]::Display($handle)
 if($display -eq [IntPtr]::Zero){throw 'Expected one visible native display initially showing0; controls: '+[SurfaceNativeQa]::Controls($handle)}
 $result.controls=[SurfaceNativeQa]::Controls($handle)
 $aliases=@{'/'=@('/','÷');'*'=@('*','×');'-'=@('-','−');'.'=@('.',',');'DEL'=@('DEL','Del','⌫','←','Backspace','Retour');'SIGN'=@('±','+/-','+/−');'SQUARE'=@('x²','x^2');'SQRT'=@('√x','√','√(x)','sqrt');'RECIP'=@('1/x')}
 function Button([string]$label){
  $labels=@($label);if($aliases.ContainsKey($label)){$labels=$aliases[$label]}
  foreach($name in $labels){$h=[SurfaceNativeQa]::NamedButton($handle,$name);if($h -ne [IntPtr]::Zero){
   if(-not [SurfaceNativeQa]::RequestedVisible($h) -or -not [SurfaceNativeQa]::IsWindowEnabled($h)){throw "Button $name disabled or hidden"};return $h}}
  throw "Missing button $label"
 }
 function Press([string]$label){[SurfaceNativeQa]::Click((Button $label));Start-Sleep -Milliseconds 25}
 function TypeKeys([string]$keys){foreach($c in $keys.ToCharArray()){$vk=[int]$c;if($c -eq '+'){$vk=107};[SurfaceNativeQa]::Key($handle,$vk);Start-Sleep -Milliseconds 70}}
 function TypeDigits([string]$number){foreach($c in $number.ToCharArray()){Press ([string]$c)}}
 function ReadDisplay {return [SurfaceNativeQa]::Text($display)}
 function Display([double]$expected){
  $actual=ReadDisplay;$text=$actual.Replace([string][char]0xa0,'').Replace([string][char]0x202f,'').Replace(' ','').Replace(',','.')
  $v=0.0;if(-not [double]::TryParse($text,[Globalization.NumberStyles]::Float,[Globalization.CultureInfo]::InvariantCulture,[ref]$v)){throw "Expected $expected, actual '$actual'"}
  if([double]::IsNaN($v) -or [double]::IsInfinity($v) -or [Math]::Abs($v-$expected) -gt 0.00000001*[Math]::Max(1,[Math]::Abs($expected))){throw "Expected $expected, actual '$actual'"}
 }
 function ErrorDisplay { $actual=ReadDisplay;$v=0.0;if(-not $actual -or [double]::TryParse($actual,[Globalization.NumberStyles]::Float,[Globalization.CultureInfo]::InvariantCulture,[ref]$v)){throw "Expected readable calculation error, actual '$actual'"}}
 function Scenario([string]$label,[scriptblock]$body){try{& $body;$passed.Add($label)}catch{$failures.Add($label+': '+$_.Exception.Message)}}
 Scenario 'Initial display 0' {Display 0}
 Scenario 'Fresh initial0*2=0 without prior clear' {Press '*';Press '2';Press '=';Display 0;Press 'C'}
 Scenario 'All standard buttons visible and enabled' {foreach($name in @('0','1','2','3','4','5','6','7','8','9','+','-','*','/','=','C','CE','.','DEL','SIGN','%','SQUARE','SQRT','RECIP')){$null=Button $name}}
 Scenario '2+3=5' {Press 'C';TypeDigits '2';Press '+';TypeDigits '3';Press '=';Display 5}
 Scenario '9-4=5' {Press 'C';TypeDigits '9';Press '-';TypeDigits '4';Press '=';Display 5}
 Scenario '6*7=42' {Press 'C';TypeDigits '6';Press '*';TypeDigits '7';Press '=';Display 42}
 Scenario '1/2=0.5 then +1=1.5' {Press 'C';Press '1';Press '/';Press '2';Press '=';Display 0.5;Press '+';Press '1';Press '=';Display 1.5}
 Scenario '1.5+0.5=2' {Press 'C';TypeDigits '1.5';Press '+';TypeDigits '0.5';Press '=';Display 2}
 Scenario 'C clears pending operator' {Press 'C';Press '9';Press '+';Press 'C';Press '2';Press '=';Display 2}
 Scenario 'CE preserves pending addition' {Press 'C';Press '5';Press '+';Press '9';Press 'CE';Press '2';Press '=';Display 7}
 Scenario 'Backspace 123 to12' {Press 'C';TypeDigits '123';Press 'DEL';Display 12}
 Scenario 'Backspace single digit to0' {Press 'C';Press '5';Press 'DEL';Display 0}
 Scenario 'Sign of5 becomes-5' {Press 'C';Press '5';Press 'SIGN';Display -5}
 Scenario 'Adding a negative operand' {Press 'C';Press '5';Press '+';Press '2';Press 'SIGN';Press '=';Display 3}
 Scenario '50%=0.5' {Press 'C';TypeDigits '50';Press '%';Display 0.5}
 Scenario '200+10%=220' {Press 'C';TypeDigits '200';Press '+';TypeDigits '10';Press '%';Press '=';Display 220}
 Scenario '200*10%=20' {Press 'C';TypeDigits '200';Press '*';TypeDigits '10';Press '%';Press '=';Display 20}
 Scenario '5 squared=25' {Press 'C';Press '5';Press 'SQUARE';Display 25}
 Scenario 'sqrt9=3' {Press 'C';Press '9';Press 'SQRT';Display 3}
 Scenario 'Inverse4=0.25' {Press 'C';Press '4';Press 'RECIP';Display 0.25}
 Scenario 'Immediate chained arithmetic (2+3)*4=20' {Press 'C';Press '2';Press '+';Press '3';Press '*';Press '4';Press '=';Display 20}
 Scenario 'Repeated equals2+3==8' {Press 'C';Press '2';Press '+';Press '3';Press '=';Press '=';Display 8}
 Scenario 'New digit after equals starts fresh' {Press 'C';Press '2';Press '+';Press '3';Press '=';Press '7';Display 7;Press '=';Display 7}
 Scenario 'Repeated decimal separator ignored' {Press 'C';TypeDigits '1..5';Display 1.5}
 Scenario 'Division byzero reports error and C recovers' {Press 'C';Press '1';Press '/';Press '0';Press '=';ErrorDisplay;Press 'C';Display 0;Press '2';Press '+';Press '3';Press '=';Display 5}
 Scenario 'Negative square root reports error and C recovers' {Press 'C';Press '9';Press 'SIGN';Press 'SQRT';ErrorDisplay;Press 'C';Display 0}
 Scenario 'Inversezero reports error and C recovers' {Press 'C';Press '0';Press 'RECIP';ErrorDisplay;Press 'C';Display 0}
 $result.keyboard_target_class=[SurfaceNativeQa]::Class([SurfaceNativeQa]::KeyboardTarget($handle))
 # Synthetic keyboard messages exercise the application's actual native message handling.
 Scenario 'Keyboard queued keys12+3 and Enter give15' {Press 'C';TypeKeys '12+3';[SurfaceNativeQa]::Key($handle,13);Start-Sleep -Milliseconds 100;Display 15}
 Scenario 'Keyboard Escape clears' {[SurfaceNativeQa]::Key($handle,27);Start-Sleep -Milliseconds 100;Display 0}
 Scenario 'Keyboard Backspace123 becomes12' {Press 'C';TypeKeys '123';[SurfaceNativeQa]::Key($handle,8);Start-Sleep -Milliseconds 100;Display 12}
 $result.controls=[SurfaceNativeQa]::Controls($handle)
 $result.native_window=$true;$result.window_title=[SurfaceNativeQa]::Text($handle)
 $result.application_requested_visible=$true;$result.desktop_visibility=[SurfaceNativeQa]::IsWindowVisible($handle)
 $result.executable_sha256=(Get-FileHash -LiteralPath $job.executable -Algorithm SHA256).Hash.ToLowerInvariant()
 $dll=[IO.Path]::ChangeExtension($job.executable,'.dll')
 if(Test-Path -LiteralPath $dll){$result.managed_application_sha256=(Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash.ToLowerInvariant()}
 if($result.window_title -ne $initialTitle){$failures.Add('Main window title changed during interaction; preserve application name')}
 if(-not [SurfaceNativeQa]::Close($handle)){$failures.Add('Normal window close was rejected')}
 elseif(-not [SurfaceNativeQa]::WaitExit(2000)){$failures.Add('Application did not exit normally after WM_CLOSE; ensure WM_DESTROY posts WM_QUIT')}
 elseif([SurfaceNativeQa]::ExitCode() -ne 0){$failures.Add('Application exited with nonzero code '+[SurfaceNativeQa]::ExitCode())}
 else{$result.normal_close=$true;$result.application_exit_code=[SurfaceNativeQa]::ExitCode()}
 $result.success=($failures.Count -eq 0)
}catch{$failures.Add($_.Exception.Message)}
finally {
 $result.scenarios=@($passed);$result.checks=@($passed);$result.failures=@($failures)
 $result|ConvertTo-Json -Depth 7|Set-Content -LiteralPath $job.output -Encoding UTF8
 if($process -and -not $process.HasExited){$process.CloseMainWindow()|Out-Null;if(-not [SurfaceNativeQa]::WaitExit(2000)){$process.Kill()}}
}
[SurfaceNativeQa]::Release()
if(-not $result.success){exit 1}
