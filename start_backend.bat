@echo off
REM Minimal Whimbox RPC backend (handle.* RPC + instance watcher).
REM ASCII-only on purpose: cmd.exe reads .bat files in the ANSI codepage,
REM so Chinese comments saved as UTF-8 show up as mojibake.
REM Close this window to stop the backend.
cd /d "%~dp0"
"C:\Users\Administrator\.workbuddy\binaries\python\envs\default\Scripts\python.exe" run_rpc_min.py
echo.
echo Backend exited. Read the error above if any.
pause
