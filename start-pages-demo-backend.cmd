@echo off
setlocal
cd /d "%~dp0"
set "ENABLE_DEMO_PAGES=1"
if /i "%~1"=="lan" (
    set "APP_HOST=0.0.0.0"
    if not defined APP_EXTRA_TRUSTED_HOSTS call :detectLanHosts
    if defined APP_EXTRA_TRUSTED_HOSTS echo LAN trusted hosts: %APP_EXTRA_TRUSTED_HOSTS%
)
if not defined APP_HOST set "APP_HOST=127.0.0.1"
set "DB_BACKEND=sqlite"
call start-backend.cmd
exit /b %ERRORLEVEL%

:detectLanHosts
for /f "delims=" %%I in ('powershell.exe -NoProfile -Command "$seen = @{}; foreach ($a in Get-NetIPConfiguration) { if ($a.NetAdapter.HardwareInterface -and $a.IPv4DefaultGateway) { foreach ($ip in $a.IPv4Address) { $seen[$ip.IPAddress] = $true } } }; if ($seen.Count -gt 0) { ($seen.Keys) -join ',' }"') do set "APP_EXTRA_TRUSTED_HOSTS=%%I"
exit /b 0
