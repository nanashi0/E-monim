@echo off
rem EMONIM skill server restart. Keep this file ASCII-only (cmd misreads UTF-8 text).
title EMONIM skill server
cd /d "%~dp0"

echo [1/3] Stopping old skill server on port 8765...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($p.ProcessName -like 'python*') { Stop-Process -Id $p.Id -Force; Write-Host ('  stopped python pid ' + $p.Id) } }"

echo [2/3] Checking Tailscale Funnel...
tailscale serve status --json | findstr /c:"AllowFunnel" >nul
if errorlevel 1 (
    echo   Funnel is off. Opening it in a new window - closing that window turns Funnel off.
    start "EMONIM Funnel" cmd /k tailscale funnel 8765
) else (
    echo   Funnel already on.
)

echo [3/3] Starting skill server. Enter your OpenAI key when asked. Ctrl+C to stop.
python skill_server.py
pause
