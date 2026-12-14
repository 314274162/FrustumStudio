@echo off
setlocal
set NODE_PATH=
set NODE_OPTIONS=
"%~dp0runtime\node.exe" "%~dp0Bridge\studio.cjs" %*
exit /b %ERRORLEVEL%
