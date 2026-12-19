@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Criando ambiente Python...
  rem Python 3.15 e novo demais para algumas bibliotecas: prefere 3.13 a 3.11
  py -3.13 -m venv .venv 2>nul || py -3.12 -m venv .venv 2>nul || py -3.11 -m venv .venv 2>nul || py -3 -m venv .venv
)
echo Conferindo bibliotecas...
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo.
  echo ERRO ao instalar as bibliotecas. Mande um print desta janela.
  pause
  exit /b 1
)
.venv\Scripts\python engenheiro.py %*
pause
