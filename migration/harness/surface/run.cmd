@echo off
rem Surface check over the shared corpus migration\corpus\surface, both comparison rows (release, debug),
rem through the scripted driver. Rejects a recording or a run that holds driver failures.
rem Usage: run.cmd <tools-exe> <component> <out-dir> <cpp|rust> <repeat>
setlocal
set "TOOLS=%~1"
set "COMP=%~2"
set "OUT=%~3"
set "IMPL=%~4"
set "REPEAT=%~5"
set "CASES=migration\corpus\surface\cases.jsonl"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%OUT%" md "%OUT%"
call migration\harness\surface\build_hook.cmd
if errorlevel 1 exit /b 1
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
python -B migration\harness\surface\check_trace.py "%REC%" 1
if errorlevel 1 exit /b 1
powershell -NoProfile -Command "$m=Get-Content -Raw migration/env-matrix.json|ConvertFrom-Json; ConvertTo-Json -InputObject @($m[%IDX%]) -Compress|Set-Content -Encoding ascii (Join-Path $env:OUT 'env.%ROW%.json')"
if errorlevel 1 exit /b 1
"%TOOLS%" run-cases --bin migration/harness/surface/driver.cmd --impl %IMPL% --repeat %REPEAT% --cases "%CASES%" --env-matrix "%OUT%\env.%ROW%.json" --out "%OUT%\surface.%IMPL%.%ROW%.jsonl"
if errorlevel 1 exit /b 1
python -B migration\harness\surface\check_trace.py "%OUT%\surface.%IMPL%.%ROW%.jsonl" 1
if errorlevel 1 exit /b 1
set "MASKARG="
if exist "migration\masks\%COMP%.json" set "MASKARG=--masks migration/masks/%COMP%.json"
"%TOOLS%" trace-diff diff --a "%REC%" --b "%OUT%\surface.%IMPL%.%ROW%.jsonl" %MASKARG% --out "%OUT%\surface.%ROW%.json"
exit /b %errorlevel%
