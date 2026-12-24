# Gera o instalador do AMS2 Engenheiro. Rode nesta pasta:
#   powershell -ExecutionPolicy Bypass -File build_instalador.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$nome = "AMS2 Engenheiro"

# 1) Python 3.11-3.13 (3.15 nao tem as bibliotecas de audio prontas)
$py = $null
foreach ($v in "3.13","3.12","3.11") { try { & py "-$v" -c "1" 2>$null; if ($LASTEXITCODE -eq 0) { $py = $v; break } } catch {} }
if (-not $py) { throw "Instale o Python 3.11, 3.12 ou 3.13." }
if (-not (Test-Path .venv-build\Scripts\python.exe)) { & py "-$py" -m venv .venv-build }
$vpy = ".\.venv-build\Scripts\python.exe"
& $vpy -m pip install -q --disable-pip-version-check -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar bibliotecas." }

# 2) Empacota com PyInstaller (pasta com o .exe, sem precisar de Python)
& $vpy -m PyInstaller --noconfirm --clean --onedir --windowed --name $nome `
    --add-data "config.json;." `
    --collect-all sounddevice --collect-all google.genai `
    --hidden-import pydirectinput --hidden-import keyboard --hidden-import pygame --hidden-import PIL.ImageGrab --hidden-import tela_acerto --collect-all rapidocr_onnxruntime `
    engenheiro.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou." }

# 3) Inno Setup (instala via winget se faltar)
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    winget install --id JRSoftware.InnoSetup -e --scope user --accept-package-agreements --accept-source-agreements
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Nao achei o Inno Setup (ISCC.exe)." }
$versao = (Select-String -Path engenheiro.py -Pattern '^VERSAO = "(.+)"').Matches[0].Groups[1].Value
& $iscc "/DAppVersion=$versao" instalador.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup falhou." }
Write-Host "Pronto: dist\AMS2-Engenheiro-Instalador.exe"
