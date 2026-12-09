@echo off
rem Runs a component's surface cases against both comparison rows and diffs them with the recordings.
rem Rows come from migration\env-matrix.json in order: row 0 = release (DEBUG_MODE=0, bin\CactusViewer.release.exe),
rem row 1 = debug (DEBUG_MODE=1, bin\CactusViewer.debug.exe). Build both first: build.cmd both.
rem Usage: surface.cmd <tools-exe> <component> <out-dir> <cpp|rust> <repeat> <strict|allow-empty>
rem allow-empty (baseline only): until the surface driver records cases, no case means no difference.
setlocal
set "TOOLS=%~1"
set "COMP=%~2"
set "OUT=%~3"
set "IMPL=%~4"
set "REPEAT=%~5"
set "MODE=%~6"
set "CASES=migration\corpus\surface\cases.jsonl"
if not exist "%OUT%" md "%OUT%"
if "%MODE%"=="allow-empty" if not exist "%CASES%" (
    echo {"divergent_cases":0,"cases":0,"note":"no surface cases recorded for %COMP% yet"}> "%OUT%\surface.json"
    exit /b 0
)
set IDX=0
for %%R in (release debug) do (
    call :row %%R
    if errorlevel 1 exit /b 1
    set /a IDX+=1
)
powershell -NoProfile -Command "$r=@('release','debug')|%%{Get-Content -Raw (Join-Path $env:OUT ('surface.'+$_+'.json'))|ConvertFrom-Json}; $o=[ordered]@{cases=($r|Measure-Object cases -Sum).Sum;divergent_cases=($r|Measure-Object divergent_cases -Sum).Sum;rows=@('release','debug')}; $o|ConvertTo-Json|Set-Content -Encoding ascii (Join-Path $env:OUT 'surface.json')"
exit /b %errorlevel%

:row
set "ROW=%1"
set "REC=migration\corpus\surface\cases.%ROW%.trace.jsonl"
powershell -NoProfile -Command "$m=Get-Content -Raw migration/env-matrix.json|ConvertFrom-Json; ConvertTo-Json -InputObject @($m[%IDX%]) -Compress|Set-Content -Encoding ascii (Join-Path $env:OUT 'env.%ROW%.json')"
if errorlevel 1 exit /b 1
"%TOOLS%" run-cases --bin migration/harness/surface/driver.cmd --impl %IMPL% --repeat %REPEAT% --cases "%CASES%" --env-matrix "%OUT%\env.%ROW%.json" --out "%OUT%\surface.%IMPL%.%ROW%.jsonl"
if errorlevel 1 exit /b 1
set "MASKARG="
if exist "migration\masks\%COMP%.json" set "MASKARG=--masks migration/masks/%COMP%.json"
"%TOOLS%" trace-diff diff --a "%REC%" --b "%OUT%\surface.%IMPL%.%ROW%.jsonl" %MASKARG% --out "%OUT%\surface.%ROW%.json"
exit /b %errorlevel%