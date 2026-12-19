$TaskName = "GoogleAutomationMonitor"
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

$procs = Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and (
        $_.CommandLine -like "*run_monitor.ps1*" -or
        ($_.Name -like "python*" -and $_.CommandLine -like "*google-automation*")
    )
}
foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Host "Google Automation Monitor stopped." -ForegroundColor Yellow
