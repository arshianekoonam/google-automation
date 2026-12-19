$TaskName = "GoogleAutomationMonitor"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$LogFile = Join-Path $ProjectDir "logs\monitor.log"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Write-Host "Task '$TaskName' not installed. Run .\scripts\install_service.ps1 first." -ForegroundColor Red
    exit 1
}

$proc = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like "python*" -and $_.CommandLine -like "*google-automation*"
}
Write-Host "Task State: $($task.State)" -ForegroundColor Cyan
if ($proc) {
    Write-Host "Bot Process: RUNNING (PID: $($proc.ProcessId))" -ForegroundColor Green
} else {
    Write-Host "Bot Process: NOT RUNNING" -ForegroundColor Red
}

if (Test-Path $LogFile) {
    Write-Host "`n--- Recent Logs ---" -ForegroundColor Cyan
    Get-Content $LogFile -Tail 15
}
