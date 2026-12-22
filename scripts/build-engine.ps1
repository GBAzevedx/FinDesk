# Empacota o motor Python como executável (PyInstaller, modo pasta) para o Tauri.
# Saída: src-tauri/binaries/findesk-engine/findesk-engine.exe
# Uso: powershell -ExecutionPolicy Bypass -File scripts/build-engine.ps1   (somente para este script)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "engine/.venv/Scripts/python.exe"
if (-not (Test-Path $py)) { throw "Ambiente virtual do motor não encontrado: crie engine/.venv e instale engine/requirements-dev.txt" }
$work = Join-Path $root "engine/build"
$dist = Join-Path $root "src-tauri/binaries"
& $py -m PyInstaller `
  --noconfirm --clean --onedir --console `
  --name findesk-engine `
  --paths (Join-Path $root "engine") `
  --workpath $work --distpath $dist --specpath $work `
  --exclude-module pandas --exclude-module numpy --exclude-module tkinter `
  --exclude-module hypothesis --exclude-module pytest `
  (Join-Path $root "engine/launcher.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou ($LASTEXITCODE)" }
Write-Host "Motor empacotado em $dist/findesk-engine"
