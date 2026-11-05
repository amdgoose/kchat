param([Parameter(Mandatory=$true)][string]$Directory,[Parameter(Mandatory=$true)][string]$Executable,[Parameter(Mandatory=$true)][string]$Output,[string]$ExpectedName='')
$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;using System.Text;using System.Runtime.InteropServices;
public static class NativeStartupWindow {
 public delegate bool Visit(IntPtr h,IntPtr p);
 [DllImport("user32.dll")]static extern bool EnumWindows(Visit v,IntPtr p);
 [DllImport("user32.dll")]static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
 [DllImport("user32.dll",EntryPoint="GetWindowLongPtrW")]static extern IntPtr GetWindowLongPtr(IntPtr h,int index);
 [DllImport("user32.dll",ExactSpelling=true)]public static extern bool PostMessageW(IntPtr h,uint m,UIntPtr w,IntPtr l);
 [StructLayout(LayoutKind.Sequential)]public struct Rect{public int L,T,R,B;}
 [DllImport("user32.dll")]static extern bool GetWindowRect(IntPtr h,out Rect r);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern int GetClassName(IntPtr h,StringBuilder s,int n);
 public static IntPtr Find(int pid,string expected){IntPtr found=IntPtr.Zero;EnumWindows((h,p)=>{uint id;GetWindowThreadProcessId(h,out id);var s=new StringBuilder(512);var cls=new StringBuilder(256);GetWindowText(h,s,512);GetClassName(h,cls,256);Rect r;GetWindowRect(h,out r);string name=cls.ToString();if(id==pid && (GetWindowLongPtr(h,-16).ToInt64()&0x10000000)!=0 && s.Length>0 && !name.Contains("IME") && !name.Contains("Cicero") && name!="MSCTFIME UI" && r.R-r.L>=80 && r.B-r.T>=60 && (expected.Length==0 || s.ToString().IndexOf(expected,StringComparison.OrdinalIgnoreCase)>=0)){found=h;return false;}return true;},IntPtr.Zero);return found;}
 public static string Title(IntPtr h){var s=new StringBuilder(512);GetWindowText(h,s,512);return s.ToString();}
}
'@
$info=New-Object Diagnostics.ProcessStartInfo
$info.FileName=Join-Path $Directory $Executable
$info.WorkingDirectory=$Directory
$info.UseShellExecute=$false
$info.RedirectStandardOutput=$true
$info.RedirectStandardError=$true
$info.CreateNoWindow=$true
$info.WindowStyle=[Diagnostics.ProcessWindowStyle]::Normal
$process=[Diagnostics.Process]::Start($info)
$stdout=$process.StandardOutput.ReadToEndAsync()
$stderr=$process.StandardError.ReadToEndAsync()
try {
 $deadline=(Get-Date).AddSeconds(20);$stable=$null;$title=''
 do {
  Start-Sleep -Milliseconds 150;$process.Refresh()
  if($process.HasExited){throw "Application terminated before a stable native window; exit $($process.ExitCode). Inspect native API return values, Unicode marshalling and the actual GUI entry point."}
  $handle=[NativeStartupWindow]::Find($process.Id,$ExpectedName)
  if($handle -ne [IntPtr]::Zero){
   $title=[NativeStartupWindow]::Title($handle)
   if(-not $stable){$stable=Get-Date}
   if(((Get-Date)-$stable).TotalSeconds -ge 2){break}
  } else {$stable=$null}
 } while((Get-Date) -lt $deadline)
 if(-not $stable -or ((Get-Date)-$stable).TotalSeconds -lt 2){throw 'No stable native GUI window opened within 20 seconds'}
 [NativeStartupWindow]::PostMessageW($handle,0x10,[UIntPtr]::Zero,[IntPtr]::Zero)|Out-Null
 if(-not $process.WaitForExit(3000)){throw 'Window opened, but normal WM_CLOSE did not terminate the application within 3 seconds; inspect WM_DESTROY/PostQuitMessage or framework shutdown handling'}
 if($process.ExitCode -ne 0){throw "Normal window close returned exit code $($process.ExitCode)"}
 $result=@{success=$true;native_window=$true;window_title=$title;application_requested_visible=$true;normal_close=$true;application_exit_code=$process.ExitCode;executable=$Executable;executable_sha256=(Get-FileHash -LiteralPath $info.FileName -Algorithm SHA256).Hash.ToLowerInvariant();method='Win32 window enumeration on isolated desktop; application WS_VISIBLE and stable for 2 seconds, normal close and exit 0; no visual inspection'}
 $managed=[IO.Path]::ChangeExtension($info.FileName,'.dll')
 if(Test-Path -LiteralPath $managed){$result.managed_application_sha256=(Get-FileHash -LiteralPath $managed -Algorithm SHA256).Hash.ToLowerInvariant()}
 $result|ConvertTo-Json -Compress|Set-Content -LiteralPath $Output -Encoding UTF8
 Write-Output ('Native window opened: '+$title)
} catch {
 Write-Output ('NATIVE_STARTUP_ERROR: '+$_.Exception.Message)
 foreach($stream in @($stderr,$stdout)){if($stream.IsCompleted -and -not $stream.IsFaulted){$text=$stream.Result;if($text){Write-Output $text.Substring([Math]::Max(0,$text.Length-4000))}}}
 exit 1
} finally {
 if(-not $process.HasExited){$process.Kill()}
 $process.Dispose()
}
