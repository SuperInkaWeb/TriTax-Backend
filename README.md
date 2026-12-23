# TriTax-Backend · TributIA Perú

API del agente tributario: búsqueda en fuentes oficiales (SUNAT, El Peruano, Congreso, Tribunal Fiscal, SBS), respuestas con citas, cuentas con roles (administrador, especialista, usuario), fuentes subidas por especialistas y comparación a ciegas entre **Claude** y el modelo propio **tributia**.

El frontend está en el repositorio **TriTax-Frontend**.

## Partes
| Carpeta | Qué hace |
|---|---|
| `backend/` | API FastAPI: chat, sesiones, panel, evaluaciones |
| `recolector/`, `paso1_recolectar.py`, `paso2_indexar.py` | Robot Scrapy que lee las fuentes oficiales y arma la memoria |
| `datos/indice.json` | Memoria del agente (fragmentos de fuentes oficiales) |
| `modelo/` | Modelo propio `tributia` (Ollama), reentrenamiento y puente para compararlo |
| `render.yaml` | Publicación en Render |

## Publicar en Render
1. **New → Blueprint** → este repositorio.
2. Variables secretas: `ANTHROPIC_API_KEY`, `CLAVE_ACCESO`, `DATABASE_URL` (Neon), `FRONTEND_ORIGINS` (dirección del frontend) y, para comparar con el modelo propio, `MODELO_PROPIO_URL`, `MODELO_PROPIO_NOMBRE`, `MODELO_PROPIO_VERSION`, `MODELO_PROPIO_API_KEY`.
3. Comprobación: `https://<servicio>.onrender.com/salud` responde `{"ok": true}`.

## Sesión con el frontend
El frontend inicia sesión en `/api/sesion/entrar` y recibe un token que envía en cada pedido (`Authorization: Bearer …`). Solo se aceptan pedidos desde las direcciones de `FRONTEND_ORIGINS` (CORS).

## Ejecutar en una computadora
```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ejemplo.env .env      # y completar
python backend/main.py   # API en http://localhost:8000
```
Guía completa en `LEEME.md`. Nunca subas el archivo `.env` al repositorio.
