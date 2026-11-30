[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutputFile,
    [string]$ComponentsDir = (Join-Path $env:LOCALAPPDATA 'Programs/ScreenBridge')
)
$ErrorActionPreference = 'Stop'
$python = (Resolve-Path (Join-Path $ComponentsDir 'runtime/pythonw.exe')).Path
$helpers = @(Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object Path -eq $python)
if ($helpers.Count -ne 1) { throw 'Stop the active display session before starting the standby sample.' }
$helper = $helpers[0]
$samples = @()
$timer = [Diagnostics.Stopwatch]::StartNew()
for ($i = 0; $i -le 20; ++$i) {
    if ($i) {
        $remaining = 30000 * $i - $timer.Elapsed.TotalMilliseconds
        if ($remaining -gt 0) { Start-Sleep -Milliseconds ([int][Math]::Ceiling($remaining)) }
    }
    $helper.Refresh()
    if ($helper.HasExited) { throw 'The measured helper exited during the sample.' }
    $display = Get-Service ScreenBridgeDisplay
    $screenHosts = @(Get-Process ScreenBridgeIddHost -ErrorAction SilentlyContinue)
    $workers = @(Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object Path -eq $python)
    if ($display.Status -ne 'Stopped' -or $screenHosts.Count -or $workers.Count -ne 1) {
        throw 'Display activity interrupted the standby sample.'
    }
    $driverHosts = @(Get-Process WUDFHost -ErrorAction SilentlyContinue)
    $samples += [pscustomobject]@{
        elapsed_s = [Math]::Round($timer.Elapsed.TotalSeconds, 3)
        cpu_s = $helper.TotalProcessorTime.TotalSeconds
        private_bytes = $helper.PrivateMemorySize64
        working_set_bytes = $helper.WorkingSet64
        display_service = $display.Status.ToString()
        display_host_count = $screenHosts.Count
        helper_process_count = $workers.Count
        wudfhost_count = $driverHosts.Count
        # WUDF hosts may serve other devices. Keep the system aggregate separate.
        all_wudfhost_private_bytes = ($driverHosts | Measure-Object PrivateMemorySize64 -Sum).Sum
        all_wudfhost_working_set_bytes = ($driverHosts | Measure-Object WorkingSet64 -Sum).Sum
    }
}
$samples | ConvertTo-Json | Set-Content -Encoding utf8 -LiteralPath $OutputFile
