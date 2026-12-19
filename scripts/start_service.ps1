$TaskName = "GoogleAutomationMonitor"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$LogFile = Join-Path $ProjectDir "logs\monitor.log"

Start-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 3

$task = Get-ScheduledTask -TaskName $TaskName
$proc = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like "python*" -and $_.CommandLine -like "*google-automation*"
}

Write-Host "Task State: $($task.State)" -ForegroundColor Cyan
if ($proc) {
    Write-Host "Google Automation Monitor RUNNING (PID: $($proc.ProcessId))." -ForegroundColor Green
} else {
    Write-Host "Process not detected yet. Check $LogFile" -ForegroundColor Yellow
}

if (Test-Path $LogFile) {
    Get-Content $LogFile -Tail 10
}
