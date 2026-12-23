@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv" (
  echo  Primero ejecuta iniciar_windows.bat una vez.
  pause
  exit /b
)
call ".venv\Scripts\activate.bat"
echo  === Paso 1: leyendo paginas publicas de SUNAT (puede tardar) ===
python paso1_recolectar.py
echo  === Paso 2: creando el indice de busqueda ===
python paso2_indexar.py
echo.
echo  Listo. Si el agente ya estaba abierto, cierralo y vuelve a abrir iniciar_windows.bat
pause
