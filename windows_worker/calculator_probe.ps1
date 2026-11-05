param([Parameter(Mandatory=$true)][string]$Directory,[Parameter(Mandatory=$true)][string]$Executable,[Parameter(Mandatory=$true)][string]$Output)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @'
using System;using System.Text;using System.Runtime.InteropServices;
public static class KCalcQaWindow {
 public delegate bool Visit(IntPtr h,IntPtr p);
 [DllImport("user32.dll")]static extern bool EnumWindows(Visit v,IntPtr p);
 [DllImport("user32.dll")]static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
 [DllImport("user32.dll")]public static extern bool ShowWindow(IntPtr h,int n);
 public static IntPtr Find(int pid,string expected){IntPtr found=IntPtr.Zero;EnumWindows((h,p)=>{uint id;GetWindowThreadProcessId(h,out id);var s=new StringBuilder(256);GetWindowText(h,s,256);if(id==pid && s.ToString().IndexOf(expected,StringComparison.OrdinalIgnoreCase)>=0){found=h;return false;}return true;},IntPtr.Zero);return found;}
}
'@
$job=@{executable=(Join-Path $Directory $Executable);output=$Output}
$info=New-Object Diagnostics.ProcessStartInfo
$info.FileName=$job.executable;$info.WorkingDirectory=Split-Path $job.executable
$info.UseShellExecute=$false;$info.CreateNoWindow=$true
$process=[Diagnostics.Process]::Start($info)
$passed=[Collections.Generic.List[string]]::new();$failures=[Collections.Generic.List[string]]::new()
try {
 $deadline=(Get-Date).AddSeconds(20)
 do {Start-Sleep -Milliseconds 150;$process.Refresh();$handle=[KCalcQaWindow]::Find($process.Id,[IO.Path]::GetFileNameWithoutExtension($Executable))} while(-not $process.HasExited -and $handle -eq [IntPtr]::Zero -and (Get-Date) -lt $deadline)
 if($process.HasExited){throw "Application exited before kcalc window : $($process.ExitCode)"}
 if($handle -eq [IntPtr]::Zero){throw 'Native window named kcalc absent'}
 [KCalcQaWindow]::ShowWindow($handle,5)|Out-Null;Start-Sleep -Milliseconds 250
 $window=[Windows.Automation.AutomationElement]::FromHandle($handle)
 $aliases=@{'/'=@('/','÷');'*'=@('*','×');'-'=@('-','−');'.'=@('.',',');'DEL'=@('DEL','⌫','←','Backspace');'±'=@('±','+/-','+/−');'SQUARE'=@('x²','x^2');'SQRT'=@('√x','√','√(x)');'RECIP'=@('1/x')}
 function Button([string]$text) {
  $names=@($text);if($aliases.ContainsKey($text)){$names=$aliases[$text]}
  foreach($name in $names){
   $n=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::NameProperty,$name)
   $t=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Button)
   $c=New-Object Windows.Automation.AndCondition($n,$t)
   $element=$window.FindFirst([Windows.Automation.TreeScope]::Descendants,$c)
   if($element -and -not $element.Current.IsOffscreen -and $element.Current.IsEnabled){return $element}
  }
  throw "Missing button $text"
 }
 function Press([string]$text) {
  $button=Button $text
  $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
  Start-Sleep -Milliseconds 70
 }
 function ReadDisplay {
  $label=$null
  foreach($id in @('MainDisplay','ResultText','Display','DisplayText','ResultDisplay','Result','txtDisplay','DisplayBox','DisplayTextBox')){
   $c=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::AutomationIdProperty,$id)
   $label=$window.FindFirst([Windows.Automation.TreeScope]::Descendants,$c)
   if($label){break}
  }
  if(-not $label){
   $c=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Edit)
   $elements=$window.FindAll([Windows.Automation.TreeScope]::Descendants,$c)
   if($elements.Count -eq 1){$label=$elements.Item(0)}
  }
  if(-not $label){throw 'Calculator display could not be identified'}
  $pattern=$null
  if($label.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern,[ref]$pattern)){return $pattern.Current.Value}
  return $label.Current.Name
 }
 function Display([double]$expected) {
  $actual=ReadDisplay
  $normal=$actual.Replace([string][char]0xa0,'').Replace([string][char]0x202f,'').Replace(' ','').Replace(',','.')
  $number=[double]::Parse($normal,[Globalization.CultureInfo]::InvariantCulture)
  if([double]::IsNaN($number) -or [Math]::Abs($number-$expected) -gt 0.00000001){throw "Expected $expected, actual $actual"}
 }
 function Scenario([string]$name,[scriptblock]$body) {
  try {& $body;$passed.Add($name)}catch{$failures.Add($name+': '+$_.Exception.Message)}
 }
 Scenario 'initial' {Display 0}
 Scenario 'addition' {Press 'C';Press '2';Press '+';Press '3';Press '=';Display 5}
 Scenario 'subtraction' {Press 'C';Press '9';Press '-';Press '4';Press '=';Display 5}
 Scenario 'multiplication' {Press 'C';Press '6';Press '*';Press '7';Press '=';Display 42}
 Scenario 'division_reuse' {Press 'C';Press '1';Press '/';Press '2';Press '=';Display 0.5;Press '+';Press '1';Press '=';Display 1.5}
 Scenario 'decimal' {Press 'C';Press '1';Press '.';Press '5';Press '+';Press '0';Press '.';Press '5';Press '=';Display 2}
 Scenario 'clear_entry' {Press 'C';Press '5';Press '+';Press '9';Press 'CE';Press '2';Press '=';Display 7}
 Scenario 'backspace' {Press 'C';Press '1';Press '2';Press '3';Press 'DEL';Display 12}
 Scenario 'error_recovery' {Press 'C';Press '1';Press '/';Press '0';Press '=';$text=ReadDisplay;if(-not $text -or $text -match '^[\s0-9.,+-]+$'){throw "Missing division by zero error: $text"};Press 'C';Display 0}
 $buttonCondition=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Button)
 $buttons=$window.FindAll([Windows.Automation.TreeScope]::Descendants,$buttonCondition)
 for($i=0;$i -lt $buttons.Count;$i++){
  $first=$buttons.Item($i);if($first.Current.IsOffscreen){continue};$a=$first.Current.BoundingRectangle
  for($j=$i+1;$j -lt $buttons.Count;$j++){
   $second=$buttons.Item($j);if($second.Current.IsOffscreen){continue};$b=$second.Current.BoundingRectangle
   $area=[Math]::Min($a.Width*$a.Height,$b.Width*$b.Height);if($area -le 0){continue}
   $width=[Math]::Max(0,[Math]::Min($a.Right,$b.Right)-[Math]::Max($a.Left,$b.Left))
   $height=[Math]::Max(0,[Math]::Min($a.Bottom,$b.Bottom)-[Math]::Max($a.Top,$b.Top))
   if(($width*$height/$area) -gt 0.20){$failures.Add('layout: overlapping buttons '+$first.Current.Name+' and '+$second.Current.Name+'; fix grid rows/columns so every key can be clicked')}
  }
 }
 $controls=@();$all=$window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
 for($i=0;$i -lt [Math]::Min(120,$all.Count);$i++){$el=$all.Item($i);$controls+=@{name=$el.Current.Name;id=$el.Current.AutomationId;type=$el.Current.ControlType.ProgrammaticName}}
 $result=@{profile='calculator-basic-v1';success=($failures.Count -eq 0);native_window=$true;button_invoked=$true;checks=@($passed);failures=@($failures);window_title=$window.Current.Name;executable_sha256=(Get-FileHash -LiteralPath $job.executable -Algorithm SHA256).Hash.ToLowerInvariant();managed_application_sha256=(Get-FileHash -LiteralPath ([IO.Path]::ChangeExtension($job.executable,'.dll')) -Algorithm SHA256).Hash.ToLowerInvariant();method='Trusted UIAutomation checks independent from generated project tests; isolated Windows desktop; no visual inspection'}
 $result|ConvertTo-Json -Depth 7|Set-Content -LiteralPath $job.output -Encoding UTF8
 if($failures.Count){Write-Output ('NATIVE_FUNCTIONAL_ERROR: '+($failures -join '; '));exit 1}
 Write-Output 'Independent calculator UIAutomation checks passed: 9/9'
}catch{
 Write-Output ('NATIVE_FUNCTIONAL_ERROR: '+$_.Exception.Message);exit 1
}finally{
 if(-not $process.HasExited){$process.CloseMainWindow()|Out-Null;Start-Sleep -Milliseconds 250;if(-not $process.HasExited){$process.Kill()}}
}
