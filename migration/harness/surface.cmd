@echo off
rem Runs a component's surface cases against bin\CactusViewer.exe and diffs them with the recording.
rem Usage: surface.cmd <tools-exe> <component> <out-dir> <cpp|rust> <repeat> <strict|allow-empty>
rem allow-empty (baseline only): until the surface driver records cases, no case means no difference.
setlocal
set "TOOLS=%~1"
set "COMP=%~2"
set "OUT=%~3"
set "IMPL=%~4"
set "REPEAT=%~5"
set "MODE=%~6"
set "CASES=migration\corpus\%COMP%\cases.jsonl"
set "REC=migration\corpus\%COMP%\surface\cases.trace.jsonl"
if not exist "%OUT%" md "%OUT%"
if "%MODE%"=="allow-empty" if not exist "%CASES%" (
    echo {"divergent_cases":0,"cases":0,"note":"no surface cases recorded for %COMP% yet"}> "%OUT%\surface.json"
    exit /b 0
)
"%TOOLS%" run-cases --bin bin/CactusViewer.exe --impl %IMPL% --repeat %REPEAT% --cases "%CASES%" --env-matrix migration/env-matrix.json --out "%OUT%\surface.%IMPL%.jsonl"
if errorlevel 1 exit /b 1
"%TOOLS%" trace-diff diff --a "%REC%" --b "%OUT%\surface.%IMPL%.jsonl" --masks migration/masks/%COMP%.json --out "%OUT%\surface.json"
exit /b %errorlevel%
