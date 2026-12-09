@echo off
rem Builds bin\CactusViewer.exe with the MSVC toolchain. Usage: build.cmd <release|debug>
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
cd /d "%REPO%"
if exist bin\CactusViewer.exe del bin\CactusViewer.exe
call "%REPO%\b.bat" %MODE%
if not exist bin\CactusViewer.exe exit /b 1
exit /b 0
