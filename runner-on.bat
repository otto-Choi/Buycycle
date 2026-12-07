@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 예약 실행기를 켭니다. 이 모드(config/.env의 TRADING_MODE)의 정기 매수와 예약을 OS 스케줄러 실행 때 진행합니다.
uv run buycycle runner on
pause
