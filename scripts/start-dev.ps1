$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (!(Test-Path 'backend/.venv/Scripts/python.exe')) { python -m venv backend/.venv }
& backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$root = (Get-Location).Path
$backend = Start-Process -FilePath "$root/backend/.venv/Scripts/python.exe" -ArgumentList '-m','novela' -WorkingDirectory "$root/backend" -PassThru
try {
    Set-Location frontend
    npm ci
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm run dev
} finally { if (!$backend.HasExited) { Stop-Process -Id $backend.Id } }
