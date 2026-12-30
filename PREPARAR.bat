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

".venv\Scripts\python" -c "import whisper" 2>nul || ".venv\Scripts\python" -m pip install -q openai-whisper
".venv\Scripts\python" herramientas\preparar.py %*
echo.
echo Verificando la sincronia de las letras oyendo la voz...
".venv\Scripts\python" herramientas\verificar.py
echo.
pause
exit /b

:error
echo.
echo No se pudo instalar. Revisa la conexion a internet y vuelve a intentar.
pause
exit /b 1
