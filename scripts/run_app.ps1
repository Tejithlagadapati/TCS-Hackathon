<#
.SYNOPSIS
    Launch the FastAPI backend (port 8000) and Vite React frontend (port 5173).
#>

param(
    [int]$ApiPort = 8000,
    [int]$UiPort = 5173
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

$VenvPython = Join-Path $RootDir "venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { "python" }

# Load .env variables into current process if present (never log values)
$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $parts = $line.Split("=", 2)
            $key = $parts[0].Trim()
            $val = $parts[1].Trim().Trim('"').Trim("'")
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

Write-Host "Starting AI Spare Parts & Maintenance Planner..." -ForegroundColor Cyan
Write-Host "  Swagger UI : http://127.0.0.1:$ApiPort/docs" -ForegroundColor Green
Write-Host "  React UI   : http://127.0.0.1:$UiPort" -ForegroundColor Green

$ApiProc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "$ApiPort" `
    -WorkingDirectory $RootDir `
    -PassThru `
    -NoNewWindow

try {
    if (-not (Test-Path (Join-Path $RootDir "frontend\node_modules"))) {
        Write-Host "Installing frontend dependencies..." -ForegroundColor Yellow
        npm --prefix frontend install
    }
    npm --prefix frontend run dev -- --host 127.0.0.1 --port $UiPort
}
finally {
    if ($ApiProc -and -not $ApiProc.HasExited) {
        Write-Host "Stopping FastAPI backend (PID $($ApiProc.Id))..." -ForegroundColor Yellow
        Stop-Process -Id $ApiProc.Id -Force -ErrorAction SilentlyContinue
    }
}
