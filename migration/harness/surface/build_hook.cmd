@echo off
rem Builds the surface driver's helper DLL (cvhook.c) into migration\harness\surface\bin\cvhook.dll.
rem Rebuilds only when the DLL is missing or older than cvhook.c. Needs MSVC (vcvars64, as build.cmd).
setlocal
set "HERE=%~dp0"
set "DLL=%HERE%bin\cvhook.dll"
if exist "%DLL%" (
    powershell -NoProfile -Command "if ((Get-Item '%HERE%cvhook.c').LastWriteTimeUtc -gt (Get-Item '%DLL%').LastWriteTimeUtc) { exit 1 } else { exit 0 }"
    if not errorlevel 1 exit /b 0
)
set "VCVARS=%ProgramFiles(x86)%\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%VCVARS%" set "VCVARS=%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%VCVARS%" (
    echo vcvars64.bat not found
    exit /b 9009
)
call "%VCVARS%" >nul
if errorlevel 1 exit /b %errorlevel%
if not exist "%HERE%bin" md "%HERE%bin"
cl /nologo /O2 /W3 /WX /MT /LD "%HERE%cvhook.c" /Fo"%HERE%bin\\" /Fe"%DLL%" /link /NOLOGO >"%HERE%bin\build.log" 2>&1
if errorlevel 1 (
    type "%HERE%bin\build.log"
    exit /b 1
)
exit /b 0
