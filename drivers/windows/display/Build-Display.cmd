@echo on
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
set "IDD_COMPILE_SYMBOLS="
set "IDD_LINK_SYMBOLS="
if "%SCREENBRIDGE_DRIVER_SYMBOLS%"=="1" (
    set "IDD_COMPILE_SYMBOLS=/Z7"
    set "IDD_LINK_SYMBOLS=/DEBUG:FULL /INCREMENTAL:NO /OPT:REF /OPT:ICF /PDB:ScreenBridgeIdd.pdb /PDBALTPATH:ScreenBridgeIdd.pdb"
)
set MSVC=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC\14.44.35207
set KIT=C:\Program Files (x86)\Windows Kits\10
cl /nologo %IDD_COMPILE_SYMBOLS% /c /O2 /std:c++17 /EHsc /MD /W3 /DUNICODE /D_UNICODE /D_WIN64 /D_AMD64_ /DAMD64 /DUMDF_DRIVER /DUMDF_VERSION_MAJOR=2 /DUMDF_VERSION_MINOR=25 /DIDDCX_VERSION_MAJOR=1 /DIDDCX_VERSION_MINOR=6 /DIDDCX_MINIMUM_VERSION_REQUIRED=4 /I"%MSVC%\include" /I"%KIT%\Include\10.0.26100.0\um" /I"%KIT%\Include\10.0.26100.0\shared" /I"%KIT%\Include\10.0.26100.0\ucrt" /I"%KIT%\Include\wdf\umdf\2.25" /I"%KIT%\Include\10.0.26100.0\um\iddcx\1.6" /I"%~dp0..\..\..\apps\windows\streaming" /FoDriver.obj "%~dp0Driver.cpp"
if errorlevel 1 exit /b 1
cl /nologo %IDD_COMPILE_SYMBOLS% /c /O2 /std:c++17 /EHsc /MD /W3 /DUNICODE /D_UNICODE /D_WIN64 /D_AMD64_ /DAMD64 /DUMDF_DRIVER /DUMDF_VERSION_MAJOR=2 /DUMDF_VERSION_MINOR=25 /DIDDCX_VERSION_MAJOR=1 /DIDDCX_VERSION_MINOR=6 /DIDDCX_MINIMUM_VERSION_REQUIRED=4 /I"%MSVC%\include" /I"%KIT%\Include\10.0.26100.0\um" /I"%KIT%\Include\10.0.26100.0\shared" /I"%KIT%\Include\10.0.26100.0\ucrt" /I"%KIT%\Include\wdf\umdf\2.25" /I"%KIT%\Include\10.0.26100.0\um\iddcx\1.6" /I"%~dp0..\..\..\apps\windows\streaming" /FoFrameBridge.obj "%~dp0..\..\..\apps\windows\streaming\frame_bridge.cpp"
if errorlevel 1 exit /b 1
link /nologo %IDD_LINK_SYMBOLS% /DLL /MAP:ScreenBridgeIdd.map /SUBSYSTEM:WINDOWS /OUT:ScreenBridgeIdd.dll /MERGE:.kmdfclassbind=.data /INCLUDE:?__KMDF_CLASS_BIND_START@@3U_MARKER_TYPE@@A /INCLUDE:?__KMDF_CLASS_BIND_END@@3PEAXEA /LIBPATH:"%MSVC%\lib\x64" /LIBPATH:"%KIT%\Lib\10.0.26100.0\um\x64" /LIBPATH:"%KIT%\Lib\10.0.26100.0\ucrt\x64" /LIBPATH:"%KIT%\Lib\wdf\umdf\x64\2.25" /LIBPATH:"%KIT%\Lib\10.0.26100.0\um\x64\iddcx\1.6" Driver.obj FrameBridge.obj WdfDriverStubUm.lib iddcxstub.lib OneCoreUAP.lib advapi32.lib avrt.lib ntdll.lib wpprecorderum.lib
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /EHsc /W3 /DUNICODE /D_UNICODE /Fe:ScreenBridgeIddHost.exe "%~dp0ScreenBridgeIddHost.cpp" swdevice.lib advapi32.lib
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /EHsc /MD /O2 /LD /Fe:ScreenBridgeFrameReader.dll "%~dp0..\..\..\apps\windows\streaming\frame_reader.cpp" "%~dp0..\..\..\apps\windows\streaming\frame_bridge.cpp" advapi32.lib
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /EHsc /MD /O2 /LD /Fe:ScreenBridgeDuplicationReader.dll "%~dp0..\..\..\apps\windows\streaming\duplication_reader.cpp" d3d11.lib dxgi.lib user32.lib
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /await /EHsc /MD /O2 /LD /I"%KIT%\Include\10.0.26100.0\cppwinrt" /Fe:CursorFreeCapture.dll "%~dp0..\..\..\apps\windows\streaming\cursor_free_reader.cpp" windowsapp.lib d3d11.lib user32.lib gdi32.lib
exit /b %ERRORLEVEL%
