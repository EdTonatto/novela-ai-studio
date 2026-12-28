$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
python -m pip install -r backend/requirements.txt "pyinstaller>=6.12,<7"
if ($LASTEXITCODE -ne 0) { throw "Python dependencies failed" }
python scripts/build-backend.py
if ($LASTEXITCODE -ne 0) { throw "Backend bundle failed" }
python scripts/smoke-backend.py
if ($LASTEXITCODE -ne 0) { throw "Backend smoke failed" }
Push-Location frontend
try {
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
    npm run tauri -- build --target x86_64-pc-windows-msvc --config src-tauri/tauri.release.conf.json
    if ($LASTEXITCODE -ne 0) { throw "Tauri build failed" }
} finally { Pop-Location }
