[CmdletBinding(SupportsShouldProcess)]
param([switch]$Machine,[string]$UserSid)
$ErrorActionPreference = 'Stop'
$base=$PSScriptRoot
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
if ($arch -ne 'AMD64') { throw "此安装包需要x64版Windows，当前系统架构为$arch。" }
$build = [int](Get-ItemPropertyValue -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -Name CurrentBuildNumber)
# ScreenBridgeIdd.inf targets NTamd64.10.0...22000.
if ($build -lt 22000) { throw "屏桥显示驱动要求Windows内部版本22000或更高，当前为$build。" }
$components=@('drivers/bootstrap/ScreenBridgeBootstrap.inf','drivers/accessory/ScreenBridgeUsb.inf','drivers/display/ScreenBridgeIdd.inf')
foreach($relative in $components) {
    $inf=Get-Item -LiteralPath (Join-Path $base $relative)
    $cat=Get-Item -LiteralPath ([IO.Path]::ChangeExtension($inf.FullName,'cat'))
    $sig=Get-AuthenticodeSignature $cat.FullName
    if ($sig.Status -ne 'Valid') {throw "Windows未信任驱动目录签名：$($cat.Name)。请使用与本机签名策略兼容的驱动包。"}
}
if ($Machine) {
    if (!$PSCmdlet.ShouldProcess('ScreenBridge','安装三个驱动包及按需显示服务')) {return}
    $runtime=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if ($runtime.Installed -ne 1 -or [version]($runtime.Version.TrimStart('v')) -lt [version]'14.44.35211.0') {
        $redist=Join-Path $base 'VC_redist.x64.exe'
        if ((Get-FileHash -LiteralPath $redist).Hash -ne 'CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B') {throw 'Visual C++运行库校验失败，请重新解压完整安装包。'}
        $setup=Start-Process $redist -ArgumentList '/install','/quiet','/norestart' -WindowStyle Hidden -Wait -PassThru
        if ($setup.ExitCode -eq 3010) {throw '运行库已安装，请重启后再次运行安装程序。'}
        if ($setup.ExitCode -ne 0) {throw "Visual C++运行库安装失败，退出码为$($setup.ExitCode)。"}
    }
    foreach ($relative in $components) {
        & pnputil.exe /add-driver (Join-Path $base $relative) /install
        if($LASTEXITCODE -eq 3010){throw 'Windows要求重启后继续安装。'}
        if($LASTEXITCODE -notin @(0,259)){throw "驱动安装失败：$relative ($LASTEXITCODE)"}
    }
    & (Join-Path $base 'Install-DisplayService.ps1') -UserSid $UserSid
    return
}
if(!$PSCmdlet.ShouldProcess($base,'安装屏桥；设置当前用户配对、登录自启和显示排列入口')){return}
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$machineArgs=@('-NoProfile','-ExecutionPolicy','RemoteSigned','-File',('"'+$PSCommandPath+'"'),'-Machine','-UserSid',$sid)
$admin=Start-Process powershell.exe -Verb RunAs -ArgumentList $machineArgs -PassThru -Wait
if($admin.ExitCode -ne 0){throw '管理员安装阶段未完成。已有屏桥会话时，请在平板点击停止会话后再安装。'}
$userApp = & (Join-Path $base 'Install-UserFiles.ps1')
& (Join-Path $userApp 'ScreenBridgeHelper.cmd') --pair-if-needed
if($LASTEXITCODE){throw '请接入并解锁平板，然后重新运行安装以完成配对。'}
& (Join-Path $userApp 'Enable-HelperAtLogon.ps1')
$shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) '屏桥显示排列.lnk'))
$shortcut.TargetPath=Join-Path $userApp 'ScreenBridgeLayout.exe'
$shortcut.WorkingDirectory=$userApp
$shortcut.Save()
Start-Process (Join-Path ([Environment]::GetFolderPath('Startup')) 'ScreenBridge Helper.lnk')
Write-Host '屏桥已就绪。位置设置在开始菜单的“屏桥显示排列”。安装完成后可移走解压目录。'

