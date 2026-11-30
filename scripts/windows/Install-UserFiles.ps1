[CmdletBinding()]
param([string]$Destination = (Join-Path $env:LOCALAPPDATA 'Programs\ScreenBridge\versions'))
$ErrorActionPreference = 'Stop'
# Only the standard-user application is copied. The machine stage installs the
# signed driver packages and service separately.
$entries = @('apps','prototypes','runtime','shared','CursorFreeCapture.dll','Enable-HelperAtLogon.ps1',
    'LICENSE','ScreenBridgeDuplicationReader.dll','ScreenBridgeFrameReader.dll','ScreenBridgeHelper.cmd',
    'ScreenBridgeIddHost.exe','ScreenBridgeLayout.exe')
$paths = foreach ($entry in $entries) {
    $item = Get-Item -LiteralPath (Join-Path $PSScriptRoot $entry)
    if ($item.PSIsContainer) {
        Get-ChildItem -LiteralPath $item.FullName -Recurse -File | Where-Object {
            $_.Extension -ne '.pyc' -and $_.FullName -notmatch '\\__pycache__\\'
        } | ForEach-Object { $_.FullName.Substring($PSScriptRoot.Length+1) }
    } else { $entry }
}
$paths = @($paths | Sort-Object)
function Get-PayloadId([string]$root) {
    $manifest = foreach ($relative in $paths) {
        (Get-FileHash -LiteralPath (Join-Path $root $relative) -Algorithm SHA256).Hash + ' ' + $relative
    }
    $digest = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($manifest -join "`n"))
        [BitConverter]::ToString($digest.ComputeHash($bytes)).Replace('-','').ToLowerInvariant()
    } finally { $digest.Dispose() }
}
$id = Get-PayloadId $PSScriptRoot
[IO.Directory]::CreateDirectory($Destination) | Out-Null
$installed = Join-Path $Destination $id
if (!(Test-Path -LiteralPath $installed)) {
    $stage = Join-Path $Destination ('.install-' + [Guid]::NewGuid())
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    try {
        foreach ($relative in $paths) {
            $target = Join-Path $stage $relative
            [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
            [IO.File]::Copy((Join-Path $PSScriptRoot $relative),$target)
        }
        if ((Get-PayloadId $stage) -ne $id) { throw 'ScreenBridge file copy verification failed.' }
        try { [IO.Directory]::Move($stage,$installed) }
        catch [IO.IOException] { if (!(Test-Path -LiteralPath $installed)) { throw } }
    } finally {
        if (Test-Path -LiteralPath $stage) {
            $stagePath = [IO.Path]::GetFullPath($stage)
            if ([IO.Path]::GetDirectoryName($stagePath) -eq [IO.Path]::GetFullPath($Destination) -and
                [IO.Path]::GetFileName($stagePath) -match '^\.install-[0-9a-f-]{36}$') {
                Remove-Item -LiteralPath $stagePath -Recurse -Force
            }
        }
    }
}
if ((Get-PayloadId $installed) -ne $id) { throw "ScreenBridge installation differs from the package: $installed" }
$installed
