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

# Gate the UI on backend readiness: startup builds the engine, ML model, and
# RAG index (~10-40s), and Vite's /api proxy 502s until uvicorn is listening.
$HealthUrl = "http://127.0.0.1:$ApiPort/api/health"
$Deadline = (Get-Date).AddSeconds(120)
$ApiReady = $false
Write-Host "Waiting for API at $HealthUrl (engine + model warm-up)..." -ForegroundColor Cyan
while ((Get-Date) -lt $Deadline) {
    if ($ApiProc.HasExited) {
        Write-Host "Backend exited during startup (code $($ApiProc.ExitCode)); see its output above." -ForegroundColor Red
        exit 1
    }
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri $HealthUrl -TimeoutSec 2
        if ($resp.StatusCode -eq 200) { $ApiReady = $true; break }
    } catch {
        Start-Sleep -Milliseconds 800
    }
}
if (-not $ApiReady) {
    Write-Host "API did not become healthy within 120s; stopping backend." -ForegroundColor Red
    if (-not $ApiProc.HasExited) { Stop-Process -Id $ApiProc.Id -Force -ErrorAction SilentlyContinue }
    exit 1
}
Write-Host "API ready - starting Vite." -ForegroundColor Green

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
