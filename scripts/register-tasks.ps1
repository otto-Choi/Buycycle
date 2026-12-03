# Buycycle 작업 명령을 Windows 작업 스케줄러에 등록한다.
# 사용: PowerShell에서 저장소 최상단으로 이동한 뒤 .\scripts\register-tasks.ps1
# 해제: .\scripts\register-tasks.ps1 -Unregister
param(
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$backend = Join-Path (Split-Path -Parent $PSScriptRoot) "backend"
$names = @("Buycycle 계획 알림", "Buycycle 장중 매수")

if ($Unregister) {
    foreach ($name in $names) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    }
    Write-Host "등록을 해제했습니다."
    return
}

$uv = (Get-Command uv -ErrorAction Stop).Source
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew

function New-BuycycleAction([string]$command) {
    New-ScheduledTaskAction -Execute $uv -Argument "run --directory `"$backend`" buycycle $command" -WorkingDirectory $backend
}

$planTrigger = New-ScheduledTaskTrigger -Daily -At "18:00"
Register-ScheduledTask -TaskName $names[0] -Action (New-BuycycleAction "notify-plan") `
    -Trigger $planTrigger -Settings $settings -Force | Out-Null

$morning = New-ScheduledTaskTrigger -Daily -At "09:35"
$afternoon = New-ScheduledTaskTrigger -Daily -At "13:00"
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$logon.Delay = "PT3M"
Register-ScheduledTask -TaskName $names[1] -Action (New-BuycycleAction "run") `
    -Trigger @($morning, $afternoon, $logon) -Settings $settings -Force | Out-Null

Write-Host "등록했습니다: $($names -join ', ')"
Write-Host "작업 스케줄러 라이브러리에서 확인할 수 있습니다. 실행 기록은 output\jobs.log에 남습니다."
