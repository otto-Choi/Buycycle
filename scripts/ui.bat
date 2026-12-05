@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo Buycycle 화면을 빌드하고 http://127.0.0.1:8501 에서 엽니다. 끄려면 이 창에서 Ctrl+C.
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for ($i = 0; $i -lt 300; $i++) { try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8501 | Out-Null; Start-Process http://127.0.0.1:8501; break } catch { Start-Sleep 1 } }"
uv run poe ui
pause
