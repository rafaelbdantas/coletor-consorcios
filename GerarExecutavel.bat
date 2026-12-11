@echo off
cd /d "%~dp0"
py -3.12 -m venv .venv || goto erro
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller || goto erro
.venv\Scripts\python.exe -m pytest -q || goto erro
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --name ColetorConsorcios-Piloto --collect-all playwright --add-data "portals.json;." --add-data "approved_sources.json;." app.py || goto erro
echo Executavel em dist\ColetorConsorcios-Piloto.exe
pause
exit /b 0
:erro
echo Falha na compilacao. Consulte as mensagens acima.
pause
exit /b 1
