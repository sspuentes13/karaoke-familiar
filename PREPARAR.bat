@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Primera vez: instalando el separador de voz. Son unos 3 GB, toma varios minutos...
  python -m venv .venv || goto :error
  ".venv\Scripts\python" -m pip install -q --upgrade pip || goto :error
  ".venv\Scripts\python" -m pip install -q torch==2.5.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cu121 || goto :error
  ".venv\Scripts\python" -m pip install -q -r herramientas\requisitos.txt || goto :error
)

".venv\Scripts\python" herramientas\preparar.py %*
echo.
pause
exit /b

:error
echo.
echo No se pudo instalar. Revisa la conexion a internet y vuelve a intentar.
pause
exit /b 1
