#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$UserSid,
    [string]$Source
)
$ErrorActionPreference = 'Stop'
if (!$Source) { $Source = Join-Path $PSScriptRoot 'ScreenBridgeIddHost.exe' }
$sid = [System.Security.Principal.SecurityIdentifier]::new($UserSid)
if (!$sid.IsAccountSid()) { throw 'Specify the SID of the interactive user.' }
$serviceName = 'ScreenBridgeDisplay'
$folder = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'ScreenBridge Display Service'
$exe = Join-Path $folder 'ScreenBridgeIddHost.exe'
$command = '"' + $exe + '" --service'
$existing = Get-CimInstance Win32_Service -Filter "Name='ScreenBridgeDisplay'"
if ($existing -and ($existing.PathName -ne $command -or $existing.State -ne 'Stopped')) {
    throw 'Existing display service is running or has a different executable.'
}
if (!(Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }
foreach ($item in @($folder,$exe)) {
    if ((Test-Path -LiteralPath $item) -and ((Get-Item -LiteralPath $item).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Display service installation requires a regular Program Files path.'
    }
}
Copy-Item -LiteralPath $Source -Destination $exe -Force
if (!$existing) { New-Service -Name $serviceName -BinaryPathName $command -StartupType Manual -DisplayName 'ScreenBridge Display' | Out-Null }
$sddl = (& sc.exe sdshow $serviceName | Where-Object { $_.TrimStart().StartsWith('D:') }).Trim()
if (!$sddl) { throw 'Could not read display service permissions.' }
$sd = [System.Security.AccessControl.CommonSecurityDescriptor]::new($false,$false,$sddl)
$sd.DiscretionaryAcl.AddAccess([System.Security.AccessControl.AccessControlType]::Allow,$sid,0x10,
    [System.Security.AccessControl.InheritanceFlags]::None,[System.Security.AccessControl.PropagationFlags]::None)
& sc.exe sdset $serviceName ($sd.GetSddlForm([System.Security.AccessControl.AccessControlSections]::All))
if ($LASTEXITCODE) { throw 'Could not grant SERVICE_START to the interactive user.' }
