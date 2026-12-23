@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo  === TributIA: agente tributario con IA ===
echo.
where python >nul 2>nul || (echo  Falta Python: https://www.python.org/downloads/  ^(marca "Add Python to PATH"^) & pause & exit /b)
where ollama >nul 2>nul || (echo  Falta Ollama: https://ollama.com/download & pause & exit /b)
if not exist ".env" (
  copy ".env.ejemplo" ".env" >nul
  echo  Se creo el archivo .env. Completa los datos de tu empresa y guarda.
  notepad ".env"
)
if not exist ".venv" (
  echo  Primera vez: instalando librerias, espera unos minutos...
  python -m venv .venv
)
call ".venv\Scripts\activate.bat"
pip install -q -r requirements.txt

echo  Preparando el modelo de IA (la primera vez descarga unos 5 GB)...
ollama pull qwen3:8b
ollama create tributia -f modelo\Modelfile

if not exist "datos\indice.json" (
  echo.
  echo  No hay documentos todavia. Ejecuta primero:
  echo     python paso1_recolectar.py
  echo     python paso2_indexar.py
  echo  ^(o usa el menu: recolectar_windows.bat^)
  echo.
)
start "" http://localhost:8000
python backend\main.py
pause
