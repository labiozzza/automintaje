$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Environment not found. Run .\install-windows.ps1 first."
}

foreach ($Tool in @("ffmpeg", "ffprobe")) {
    if (-not (Get-Command $Tool -ErrorAction SilentlyContinue)) {
        Write-Warning "$Tool is not on PATH. Video render/import features will fail until FFmpeg is installed."
    }
}

$Port = if ($env:PORT) { $env:PORT } else { "8000" }
& $Python -m uvicorn app:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE
