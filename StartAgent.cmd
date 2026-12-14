@echo off
setlocal
set NODE_OPTIONS=
set NODE_PATH=
"%~dp0runtime\node.exe" "%~dp0project_hub.cjs" --open --agent
if errorlevel 1 pause
endlocal
