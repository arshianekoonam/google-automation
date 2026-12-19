$ErrorActionPreference = "Continue"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
Set-Location $ProjectDir

$ExtraPaths = @(
    "C:\Users\Administrator\AppData\Local\Programs\Python\Python314",
    "C:\Users\Administrator\AppData\Local\Programs\Python\Python314\Scripts"
)
foreach ($p in $ExtraPaths) {
    if ((Test-Path $p) -and ($env:PATH -notlike "*$p*")) {
        $env:PATH = "$p;" + $env:PATH
    }
}

$PythonExe = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $PythonExe) {
    $PythonExe = "C:\Users\Administrator\AppData\Local\Programs\Python\Python314\python.exe"
}

$LogDir = Join-Path $ProjectDir "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "supervisor.log"

function Write-SupervisorLog {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] [SUPERVISOR] $Message"
    Write-Host $line
    try {
        [System.IO.File]::AppendAllText($LogFile, "$line`r`n", [System.Text.Encoding]::UTF8)
    } catch {}
}

Write-SupervisorLog "=========================================="
Write-SupervisorLog "  Google Automation Monitor Started"
Write-SupervisorLog "  Project Directory: $ProjectDir"
Write-SupervisorLog "=========================================="

while ($true) {
    if (Test-Path $LogFile) {
        try {
            if ((Get-Item $LogFile).Length -gt 10MB) {
                $OldLog = Join-Path $LogDir "supervisor.old.log"
                Remove-Item $OldLog -Force -ErrorAction SilentlyContinue
                Move-Item $LogFile $OldLog -Force -ErrorAction SilentlyContinue
            }
        } catch {}
    }

    $EnvPath = Join-Path $ProjectDir ".env"
    Write-SupervisorLog "Launching python -u -m src.main --env $EnvPath..."
    try {
        cmd.exe /c "`"$PythonExe`" -u -m src.main --env `"$EnvPath`" >> `"$LogFile`" 2>&1"
        $ExitCode = $LASTEXITCODE
    } catch {
        Write-SupervisorLog "Process launch failed: $_"
        $ExitCode = -1
    }

    Write-SupervisorLog "Monitor exited (code=$ExitCode). Restarting in 5s..."
    Start-Sleep -Seconds 5
}
