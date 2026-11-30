[CmdletBinding()]
param([switch]$Disable)
$ErrorActionPreference = 'Stop'
$startup = [Environment]::GetFolderPath('Startup')
$linkPath = Join-Path $startup 'ScreenBridge Helper.lnk'
if ($Disable) {
    if (Test-Path -LiteralPath $linkPath) { Remove-Item -LiteralPath $linkPath }
    return
}
$exe = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'runtime/pythonw.exe')).Path
$main = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'apps/windows/helper/main.py')).Path
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($linkPath)
$shortcut.TargetPath = $exe
$shortcut.Arguments = '-B "' + $main + '" --components-dir "' + $PSScriptRoot + '"'
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Description = 'ScreenBridge USB display helper'
$shortcut.Save()
