param(
    [string]$Config = (Join-Path $PSScriptRoot 'config.json')
)
$ErrorActionPreference = 'Stop'
$vswherePath = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswherePath)) {
    throw 'Installer Visual Studio Build Tools avec la charge C++ Desktop (voir WINDOWS_NATIVE.md).'
}
$vsInstallPath = & $vswherePath -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vsInstallPath) { throw 'Outils MSVC x64 introuvables.' }
Import-Module (Join-Path $vsInstallPath 'Common7\Tools\Microsoft.VisualStudio.DevShell.dll')
Enter-VsDevShell -VsInstallPath $vsInstallPath -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64'
$env:PATH = "$env:USERPROFILE\.cargo\bin;C:\Strawberry\perl\bin;C:\Program Files\CMake\bin;$env:PATH"
if (-not (Test-Path -LiteralPath $Config)) { throw "Copier config.example.json vers $Config et renseigner le jeton." }
& py -3 (Join-Path $PSScriptRoot 'worker.py') --config $Config
exit $LASTEXITCODE
