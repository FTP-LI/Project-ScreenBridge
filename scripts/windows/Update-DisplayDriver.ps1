[CmdletBinding(SupportsShouldProcess)]
param([string]$PackageRoot = $PSScriptRoot)

$ErrorActionPreference = 'Stop'
$inf = (Resolve-Path -LiteralPath (Join-Path $PackageRoot 'drivers/display/ScreenBridgeIdd.inf')).Path
$driverVer = Select-String -LiteralPath $inf -Pattern '^\s*DriverVer\s*=\s*[^,]+,\s*([0-9.]+)\s*$'
if (@($driverVer).Count -ne 1) { throw 'Cannot determine the display package version.' }
$targetVersion = [version]$driverVer.Matches[0].Groups[1].Value

function Get-ScreenBridgeBinding {
    foreach ($device in Get-PnpDevice -PresentOnly -Class Display) {
        $ids = (Get-PnpDeviceProperty -InstanceId $device.InstanceId -KeyName DEVPKEY_Device_HardwareIds).Data
        if ('ScreenBridgeIdd' -notin $ids -and 'Root\ScreenBridgeIdd' -notin $ids) { continue }
        $version = (Get-PnpDeviceProperty -InstanceId $device.InstanceId -KeyName DEVPKEY_Device_DriverVersion).Data
        [pscustomobject]@{ Name = $device.FriendlyName; Version = [version]$version; Status = $device.Status }
    }
}

$binding = @(Get-ScreenBridgeBinding)
if ($binding.Count -ne 1) { throw 'Connect the tablet and start one ScreenBridge display session before updating.' }
if ($binding[0].Version -gt $targetVersion) { throw 'The connected display already uses a newer driver.' }
if ($binding[0].Version -eq $targetVersion -and $binding[0].Status -eq 'OK') {
    $binding[0]
    return
}
if (!$PSCmdlet.ShouldProcess($binding[0].Name, "Install display driver $targetVersion (currently $($binding[0].Version))")) { return }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (!([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this display-driver update in an administrator PowerShell session.'
}
& pnputil.exe /add-driver $inf /install
$installResult = $LASTEXITCODE
if ($installResult -eq 3010) { throw 'Windows requires a restart to finish the driver update. Verify the binding after restarting.' }
if ($installResult -ne 0) { throw "PnPUtil returned $installResult. The driver binding has not been verified." }
$deadline = [DateTime]::UtcNow.AddSeconds(15)
do {
    $current = @(Get-ScreenBridgeBinding)
    if ($current.Count -eq 1 -and $current[0].Version -eq $targetVersion -and $current[0].Status -eq 'OK') {
        $current[0]
        return
    }
    Start-Sleep -Milliseconds 500
} while ([DateTime]::UtcNow -lt $deadline)
throw "Package submitted. Could not confirm an active ScreenBridge display using $targetVersion."
