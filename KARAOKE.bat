@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Abre el karaoke leyendo las canciones de esta carpeta. No necesita internet.
set PY=python
if exist ".venv\Scripts\python.exe" set PY=".venv\Scripts\python.exe"
echo Karaoke Familiar abierto. NO cierres esta ventana mientras cantan.
echo Si el navegador no se abre solo, entra a  http://127.0.0.1:8765
start "" "http://127.0.0.1:8765/"
%PY% -m http.server 8765 --bind 127.0.0.1 >nul 2>&1
echo.
echo No se pudo abrir (falta Python o el puerto esta ocupado). Usa la pagina publicada y "Cargar canciones".
pause
