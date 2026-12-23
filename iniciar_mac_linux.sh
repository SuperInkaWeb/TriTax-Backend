#!/usr/bin/env bash
# Uso:  bash iniciar_mac_linux.sh            -> inicia el agente
#       bash iniciar_mac_linux.sh recolectar -> lee SUNAT y crea el índice
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Falta Python: https://www.python.org/downloads/"; exit 1; }
command -v ollama  >/dev/null || { echo "Falta Ollama: https://ollama.com/download"; exit 1; }
if [ ! -f .env ]; then
  cp .env.ejemplo .env
  echo "Se creó .env: complétalo con los datos de tu empresa y vuelve a ejecutar."
  exit 0
fi
[ -d .venv ] || { echo "Primera vez: instalando librerías..."; python3 -m venv .venv; }
source .venv/bin/activate
pip install -q -r requirements.txt

if [ "$1" = "recolectar" ]; then
  python paso1_recolectar.py && python paso2_indexar.py
  exit 0
fi

echo "Preparando el modelo (la primera vez descarga unos 5 GB)..."
ollama pull qwen3:8b
ollama create tributia -f modelo/Modelfile
[ -f datos/indice.json ] || echo "AVISO: aún no hay documentos. Ejecuta: bash iniciar_mac_linux.sh recolectar"
python backend/main.py
