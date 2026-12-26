@echo off
chcp 65001 >nul
cd /d "C:\Users\ghksq\FGAgent"

echo ========================================
echo   FGAgent Mission Control Launcher
echo ========================================

:: 1. Bridge Server (8765)
powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -WindowStyle Minimized -FilePath 'C:\Users\ghksq\FGAgent\.venv\Scripts\python.exe' -ArgumentList '-m server.bridge_server --host 127.0.0.1 --port 8765 --model models/fgo_sim_ppo_v9_best.onnx --record-dir traces_live' -WorkingDirectory 'C:\Users\ghksq\FGAgent' }"

:: 2. Live Overlay Viewer (8767)
powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 8767 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -WindowStyle Minimized -FilePath 'C:\Users\ghksq\FGAgent\.venv\Scripts\python.exe' -ArgumentList '-m server.live_viewer --dir debug_run2 --port 8767' -WorkingDirectory 'C:\Users\ghksq\FGAgent' }"

:: 3. Mission Control Dashboard (8768)
powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 8768 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -WindowStyle Minimized -FilePath 'C:\Users\ghksq\FGAgent\.venv\Scripts\python.exe' -ArgumentList '-m server.dashboard --host 127.0.0.1 --port 8768 --bridge-url http://127.0.0.1:8765 --watch-dir debug_run2' -WorkingDirectory 'C:\Users\ghksq\FGAgent' }"

timeout /t 2 /nobreak >nul

:: Open as standalone app window if Edge/Chrome exists, else default browser
if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" (
    start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --app=http://127.0.0.1:8768
) else if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
    start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --app=http://127.0.0.1:8768
) else (
    start "" "http://127.0.0.1:8768"
)
