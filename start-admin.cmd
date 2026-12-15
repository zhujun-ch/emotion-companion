@echo off
setlocal
cd /d "%~dp0frontend\admin" || exit /b 1
if not exist "node_modules\.bin\vite.cmd" (
    echo Admin dependencies are missing. Run npm.cmd ci in "%CD%".
    pause
    exit /b 1
)
call "node_modules\.bin\vite.cmd" --host 127.0.0.1 --port 5174 --strictPort --open
exit /b %ERRORLEVEL%
