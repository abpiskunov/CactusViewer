@echo off
rem Builds bin\CactusViewer.exe with the MSVC toolchain. Usage: build.cmd <release|debug|both>
rem both builds debug, then release (bin\CactusViewer.exe is the release build); every successful
rem build also leaves bin\CactusViewer.<mode>.exe for the release/debug comparison rows.
rem Switches come from the environment: CPP_RUST_IMPL_<COMPONENT>=cpp|rust (default cpp, see b.bat).
setlocal
set "MODE=%~1"
if "%MODE%"=="" set "MODE=release"
set "VCVARS=%ProgramFiles(x86)%\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%VCVARS%" set "VCVARS=%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%VCVARS%" (
    echo vcvars64.bat not found
    exit /b 9009
)
pushd "%~dp0..\.."
set "REPO=%CD%"
popd
call "%VCVARS%" >nul
if errorlevel 1 exit /b %errorlevel%
cd /d "%REPO%"
if not "%MODE%"=="both" goto single
rem Plain lines (no parenthesised block) so %errorlevel% is read after each build, not at parse time.
call :build debug
if errorlevel 1 exit /b %errorlevel%
call :build release
exit /b %errorlevel%

:single
call :build %MODE%
exit /b %errorlevel%

:build
if exist bin\CactusViewer.exe del bin\CactusViewer.exe
if exist bin\CactusViewer.map del bin\CactusViewer.map
if exist bin\CactusViewer.%1.exe del bin\CactusViewer.%1.exe
call "%REPO%\b.bat" %1
if errorlevel 1 exit /b %errorlevel%
if not exist bin\CactusViewer.exe exit /b 1
copy /y bin\CactusViewer.exe bin\CactusViewer.%1.exe >nul
exit /b %errorlevel%