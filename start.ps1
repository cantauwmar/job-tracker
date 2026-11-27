$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "===============================================" -ForegroundColor Cyan
Write-Host "  Job-Tracker wird vorbereitet & gestartet..." -ForegroundColor Cyan
Write-Host "===============================================" -ForegroundColor Cyan

function Find-Python {
    foreach ($cmd in @("py", "python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found) {
            try {
                $ver = & $cmd --version 2>&1
                if ($ver -match "Python 3\.(1[0-9]|[2-9][0-9])") { return $cmd }
            } catch {}
        }
    }
    $localPy = "$env:LocalAppData\Programs\Python\Python312\python.exe"
    if (Test-Path $localPy) { return $localPy }
    return $null
}

$pyCmd = Find-Python
if (-not $pyCmd) {
    Write-Host "Python 3.12 wurde nicht gefunden. Installiere Python automatisch..." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
        $pyCmd = Find-Python
    }
    if (-not $pyCmd) {
        Write-Host ""
        Write-Host "Bitte installiere einmalig Python 3.12 (Haken bei 'Add python.exe to PATH' setzen)" -ForegroundColor Red
        Write-Host "und starte danach 'Job-Tracker starten.bat' erneut." -ForegroundColor Red
        Start-Process "https://www.python.org/downloads/windows/"
        Read-Host "Druecke Enter zum Beenden"
        exit 1
    }
}

if (-not (Test-Path ".venv")) {
    Write-Host "Erstelle lokale Umgebung (einmalig, ca. 20 Sekunden)..." -ForegroundColor Gray
    & $pyCmd -m venv .venv
}

Write-Host "Pruefe Pakete..." -ForegroundColor Gray
& .\.venv\Scripts\python.exe -m pip install -q --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
}

New-Item -ItemType Directory -Force -Path "output", "uploads" | Out-Null

Start-Job -ScriptBlock {
    Start-Sleep -Seconds 2
    Start-Process "http://127.0.0.1:8000"
} | Out-Null

Write-Host ""
Write-Host "Job-Tracker laeuft unter http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Der Browser oeffnet sich automatisch." -ForegroundColor Green
Write-Host "Bitte dieses Fenster OFFEN lassen, solange du den Job-Tracker nutzt." -ForegroundColor Yellow
Write-Host ""
& .\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000
