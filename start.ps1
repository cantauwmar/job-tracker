$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "===============================================" -ForegroundColor Cyan
Write-Host "  Job-Tracker wird vorbereitet & gestartet..." -ForegroundColor Cyan
Write-Host "===============================================" -ForegroundColor Cyan

$portablePy = Join-Path $PSScriptRoot ".python\python.exe"

function Find-Python {
    if (Test-Path $portablePy) { return $portablePy }
    foreach ($cmd in @("py", "python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found) {
            try {
                $ver = & $cmd --version 2>&1
                if ($ver -match "Python 3\.(1[0-9]|[2-9][0-9])") { return $cmd }
            } catch {}
        }
    }
    foreach ($p in @(
        "$env:LocalAppData\Programs\Python\Python312\python.exe",
        "$env:LocalAppData\Programs\Python\Python311\python.exe"
    )) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Install-PortablePython {
    $pyDir = Join-Path $PSScriptRoot ".python"
    $zipPath = Join-Path $PSScriptRoot ".python-embed.zip"
    $getPipPath = Join-Path $pyDir "get-pip.py"
    Write-Host "Lade portables Python 3.12 (ohne Admin-Rechte, ca. 12 MB)..." -ForegroundColor Yellow
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip" -OutFile $zipPath
    if (Test-Path $pyDir) { Remove-Item -Recurse -Force $pyDir }
    Expand-Archive -Path $zipPath -DestinationPath $pyDir -Force
    Remove-Item -Force $zipPath -ErrorAction SilentlyContinue

    # site-packages und Projekt-Root im embeddable Python freischalten
    $pthFile = Get-ChildItem -Path $pyDir -Filter "python*._pth" | Select-Object -First 1
    if ($pthFile) {
        $content = Get-Content $pthFile.FullName
        $content = $content -replace "^#import site", "import site"
        if ($content -notcontains "..") { $content += ".." }
        Set-Content -Path $pthFile.FullName -Value $content -Encoding ASCII
    }

    Write-Host "Richte pip lokal ein..." -ForegroundColor Gray
    Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getPipPath
    & $portablePy $getPipPath --no-warn-script-location | Out-Null
    Remove-Item -Force $getPipPath -ErrorAction SilentlyContinue
    return $portablePy
}

$pyCmd = Find-Python
$usePortable = $false
if (-not $pyCmd) {
    try {
        $pyCmd = Install-PortablePython
        $usePortable = $true
    } catch {
        Write-Host ""
        Write-Host "Automatischer Python-Download fehlgeschlagen: $_" -ForegroundColor Red
        Write-Host "Bitte pruefe deine Internetverbindung oder installiere Python 3.12 manuell." -ForegroundColor Red
        Read-Host "Druecke Enter zum Beenden"
        exit 1
    }
} elseif ($pyCmd -eq $portablePy) {
    $usePortable = $true
}

if ($usePortable) {
    Write-Host "Pruefe Pakete (portabler Modus)..." -ForegroundColor Gray
    & $portablePy -m pip install -q --no-warn-script-location -r requirements.txt
    $runPy = $portablePy
} else {
    if (-not (Test-Path ".venv")) {
        Write-Host "Erstelle lokale Umgebung (einmalig, ca. 20 Sekunden)..." -ForegroundColor Gray
        & $pyCmd -m venv .venv
    }
    Write-Host "Pruefe Pakete..." -ForegroundColor Gray
    & .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt
    $runPy = ".\.venv\Scripts\python.exe"
}

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
}

New-Item -ItemType Directory -Force -Path "output", "uploads" | Out-Null

# Desktop-Verknuepfung anlegen (Ordner bleibt am Entpack-Ort, damit chrome_extension leicht auffindbar bleibt)
try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $lnkPath = Join-Path $desktop "CAAT Job-Tracker.lnk"
    $batPath = Join-Path $PSScriptRoot "Job-Tracker starten.bat"
    $icoPath = Join-Path $PSScriptRoot "static\brand\caat_app_icon.ico"
    if ($desktop -and (Test-Path $batPath) -and -not (Test-Path $lnkPath)) {
        $ws = New-Object -ComObject WScript.Shell
        $sc = $ws.CreateShortcut($lnkPath)
        $sc.TargetPath = $batPath
        $sc.WorkingDirectory = $PSScriptRoot
        $sc.Description = "CAAT Job-Tracker starten"
        if (Test-Path $icoPath) { $sc.IconLocation = $icoPath }
        $sc.Save()
        Write-Host "Desktop-Verknuepfung 'CAAT Job-Tracker' erstellt." -ForegroundColor Gray
    }
} catch {}

Start-Job -ScriptBlock {
    Start-Sleep -Seconds 2
    Start-Process "http://127.0.0.1:8000"
} | Out-Null

Write-Host ""
Write-Host "Job-Tracker laeuft unter http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Der Browser oeffnet sich automatisch." -ForegroundColor Green
Write-Host "Bitte dieses Fenster OFFEN lassen, solange du den Job-Tracker nutzt." -ForegroundColor Yellow
Write-Host ""
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
& $runPy -m uvicorn main:app --host 127.0.0.1 --port 8000
