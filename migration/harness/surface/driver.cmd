@echo off
rem Entry point for `cpp2rust-tools run-cases --bin`: see driver.py.
python "%~dp0driver.py" %*
exit /b %errorlevel%
