$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$PyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($PyLauncher) {
    $PythonInfo = & py -3.11 -c "import platform,sys; print(f'{sys.version_info.major}.{sys.version_info.minor}:{platform.architecture()[0]}')"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.11 x64 is required. Install it from https://www.python.org/downloads/windows/" }
    if ($PythonInfo -ne "3.11:64bit") { throw "Python 3.11 x64 is required; found $PythonInfo." }
    & py -3.11 -m venv .venv
} else {
    $Python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $Python) {
        throw "Python 3.11 x64 is required. Install it from https://www.python.org/downloads/windows/"
    }
    $PythonInfo = & python -c "import platform,sys; print(f'{sys.version_info.major}.{sys.version_info.minor}:{platform.architecture()[0]}')"
    if ($LASTEXITCODE -ne 0) { throw "Could not run Python." }
    if ($PythonInfo -ne "3.11:64bit") { throw "Python 3.11 x64 is required; found $PythonInfo." }
    & python -m venv .venv
}
if ($LASTEXITCODE -ne 0) { throw "Could not create .venv." }

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Could not upgrade pip." }

# Install matching CPU-only wheels before requirements so Whisper/pyannote use
# a consistent torch + torchaudio pair without requiring a CUDA toolkit.
& $VenvPython -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
if ($LASTEXITCODE -ne 0) { throw "Could not install PyTorch CPU wheels." }
& $VenvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Could not install Python requirements." }

Write-Host ""
Write-Host "Python dependencies installed. Install FFmpeg/FFprobe and add them to PATH."
Write-Host "Then configure config/secrets.json and run .\start-windows.ps1."
