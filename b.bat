@echo off
set Mode=%1
if [%1]==[] (
    set Mode=debug
)
RC /nologo src/res.rc
if not exist bin md bin

rem Per-component implementation switch: cpp (default) or rust. Override from the environment,
rem e.g. set CPP_RUST_IMPL_WEB_ANIM=rust. No runtime switching: one implementation per build.
if not defined CPP_RUST_IMPL_WEB_ANIM set CPP_RUST_IMPL_WEB_ANIM=cpp
if not defined CPP_RUST_IMPL_BASE set CPP_RUST_IMPL_BASE=cpp
if not defined CPP_RUST_IMPL_STATE set CPP_RUST_IMPL_STATE=cpp
if not defined CPP_RUST_IMPL_UI_CORE set CPP_RUST_IMPL_UI_CORE=cpp
if not defined CPP_RUST_IMPL_INPUT set CPP_RUST_IMPL_INPUT=cpp
if not defined CPP_RUST_IMPL_FILE_SORT set CPP_RUST_IMPL_FILE_SORT=cpp
if not defined CPP_RUST_IMPL_D3D_CORE set CPP_RUST_IMPL_D3D_CORE=cpp
if not defined CPP_RUST_IMPL_WINDOW_SETTINGS set CPP_RUST_IMPL_WINDOW_SETTINGS=cpp
if not defined CPP_RUST_IMPL_SAVE_EXPORT set CPP_RUST_IMPL_SAVE_EXPORT=cpp
if not defined CPP_RUST_IMPL_IMAGE_LOAD set CPP_RUST_IMPL_IMAGE_LOAD=cpp
if not defined CPP_RUST_IMPL_FOLDER set CPP_RUST_IMPL_FOLDER=cpp
if not defined CPP_RUST_IMPL_APP_LOGIC set CPP_RUST_IMPL_APP_LOGIC=cpp
if not defined CPP_RUST_IMPL_WIDGETS set CPP_RUST_IMPL_WIDGETS=cpp
if not defined CPP_RUST_IMPL_UPDATE_GUI set CPP_RUST_IMPL_UPDATE_GUI=cpp
if not defined CPP_RUST_IMPL_SHELL set CPP_RUST_IMPL_SHELL=cpp

set AnyRust=0
set RustDefines=
for %%C in (WEB_ANIM BASE STATE UI_CORE INPUT FILE_SORT D3D_CORE WINDOW_SETTINGS SAVE_EXPORT IMAGE_LOAD FOLDER APP_LOGIC WIDGETS UPDATE_GUI SHELL) do (
    call :check_impl %%C
    if errorlevel 1 exit /b 2
)

set RustLib=
set MapFlag=
set CargoProfile=
if "%Mode%"=="release" set CargoProfile=--release
if %AnyRust%==1 (
    rem Rust staticlib built with crt-static so it matches cl's default /MT CRT. cargo reports the archive
    rem path (JSON message) and the native libraries to link (--print native-static-libs).
    set RUSTFLAGS=-C target-feature=+crt-static
    set CARGO_TARGET_DIR=%~dp0rust\target
    powershell -NoProfile -Command "$j=& cargo rustc %CargoProfile% --locked -p migrated --manifest-path '%~dp0Cargo.toml' --crate-type staticlib --message-format=json -- --print=native-static-libs 2>&1; $a=$j|?{$_ -is [string] -and $_.StartsWith('{')}|%%{$_|ConvertFrom-Json}|?{$_.reason -eq 'compiler-artifact' -and $_.target.name -eq 'migrated'}|select -Last 1; $n=$j|?{$_ -is [string] -and $_.StartsWith('{')}|%%{$_|ConvertFrom-Json}|?{$_.reason -eq 'compiler-message' -and $_.message.message -like 'native-static-libs:*'}|select -Last 1; if(-not $a -or $LASTEXITCODE -ne 0){$j|%%{$_.ToString()}|%%{if($_.StartsWith('{')){$m=$_|ConvertFrom-Json; if($m.reason -eq 'compiler-message'){$m.message.rendered}}else{$_}}|Write-Host; exit 1}; $l=if($n){$n.message.message.Substring(19).Trim()}else{''}; Set-Content -Encoding ascii '%~dp0rust\target\rust-link.cmd' ('set RustLib='+($a.filenames|?{$_ -like '*.lib'}|select -First 1)),('set RustNative='+$l)"
    if errorlevel 1 exit /b 1
    call "%~dp0rust\target\rust-link.cmd"
)

pushd bin

set Libs= /LIBPATH:..\lib shell32.lib d3d11.lib d3dcompiler.lib shell32.lib Ole32.lib User32.lib Gdi32.lib Gdiplus.lib freetype.lib libwebp.lib libwebpdecoder.lib windowscodecs.lib dwmapi.lib Advapi32.lib /LIBPATH:..\src res.res
if %AnyRust%==1 set Libs=%Libs% "%RustLib%" %RustNative%
if %AnyRust%==1 set MapFlag=/MAP:CactusViewer.map
set CompileFlags=/nologo /utf-8 /I ..\include /I ..\include\ui /I ..\include\webp /I ..\include\easyexif%RustDefines%
set LinkFlags=/OUT:CactusViewer.exe /IGNORE:4099 /debug /subsystem:Windows %MapFlag% %Libs%

if %Mode%==release (
    set CompileFlags=/EHsc /O2 /D DEBUG_MODE=0 %CompileFlags%
) else if %Mode%==debug (
    set CompileFlags=/EHsc /Zi /Od /D DEBUG_MODE=1 %CompileFlags%
    set LinkFlags=/debug %LinkFlags%
) else (
    echo Unknown build mode %Mode%, expecting "release" or "debug" or no param.
	popd
    exit /b 2
)

cl ..\src\main.cpp %CompileFlags% /link %LinkFlags%
set BuildResult=%errorlevel%
popd
exit /b %BuildResult%

:check_impl
call set Impl=%%CPP_RUST_IMPL_%1%%
if "%Impl%"=="rust" (
    set AnyRust=1
    set RustDefines=%RustDefines% /D CPP_RUST_IMPL_%1=1
    exit /b 0
)
if "%Impl%"=="cpp" exit /b 0
echo CPP_RUST_IMPL_%1 must be cpp or rust, got %Impl%
exit /b 1
