@echo off
setlocal
set "PSModulePath="
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Install-ScreenBridge.ps1"
if errorlevel 1 (echo Setup did not complete. & pause & exit /b 1)
pause
