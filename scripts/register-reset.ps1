# 모의 계좌 정리(reset-paper)를 한 번만 실행하도록 Windows 작업 스케줄러에 등록한다.
# 사용: .\scripts\register-reset.ps1 -At "2026-12-04 09:40" -Confirm "278530=177,360750=471"
# -Confirm에는 uv run buycycle sell-all 목록 아래에 나온 확인 문자열을 넣는다.
# 해제: .\scripts\register-reset.ps1 -Unregister
param(
    [string]$At,
    [string]$Confirm,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$name = "Buycycle 모의 계좌 정리"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "등록을 해제했습니다."
    return
}

if (-not $At -or -not $Confirm) {
    throw "-At과 -Confirm을 모두 적어 주세요"
}

$backend = Join-Path (Split-Path -Parent $PSScriptRoot) "backend"
$uv = (Get-Command uv -ErrorAction Stop).Source
$action = New-ScheduledTaskAction -Execute $uv `
    -Argument "run --directory `"$backend`" buycycle reset-paper --confirm $Confirm" `
    -WorkingDirectory $backend
$trigger = New-ScheduledTaskTrigger -Once -At ([datetime]$At)
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "등록했습니다: $name ($At)"
Write-Host "결과는 텔레그램과 backend\output\jobs.log에서 확인할 수 있습니다."
