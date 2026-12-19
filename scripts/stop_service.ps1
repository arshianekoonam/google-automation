$TaskName = "GoogleAutomationMonitor"
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

$procs = Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -like "*google-automation*"
}
foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Host "Google Automation Monitor stopped." -ForegroundColor Yellow
