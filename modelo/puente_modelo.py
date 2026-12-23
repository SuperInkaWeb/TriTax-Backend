"""
PUENTE ENTRE LA NUBE Y TU MODELO PROPIO (en tu Mac)
===================================================
Permite que TributIA en la nube (Render) le haga la misma pregunta a tu
modelo "tributia", que corre con Ollama en tu Mac, para compararlo con Claude.

    Nube (Render) --internet--> túnel (ngrok) --> este puente --> Ollama (tributia)

El puente pide una clave secreta: sin ella, nadie más puede usar tu Mac.

Uso (en la carpeta del proyecto, con el entorno activado):
    1. Pon en tu archivo .env una línea:  CLAVE_PUENTE=<una clave larga inventada>
    2. python modelo/puente_modelo.py
    3. En otra ventana de Terminal:   ngrok http --url=<tu-dominio>.ngrok-free.app 8090
En Render:
    MODELO_PROPIO_URL      = https://<tu-dominio>.ngrok-free.app/v1
    MODELO_PROPIO_NOMBRE   = tributia
    MODELO_PROPIO_API_KEY  = la misma CLAVE_PUENTE
    MODELO_PROPIO_VERSION  = tributia-v0   (súbela a v1, v2... cada vez que reentrenes)
"""
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

import uvicorn  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402

import config  # noqa: E402

CLAVE = os.getenv("CLAVE_PUENTE", "").strip()
OLLAMA = config.MODELO_URL.rstrip("/")  # http://localhost:11434/v1
PERMITIDOS = {"/v1/chat/completions", "/v1/models"}
# También se aceptan sin "/v1" por si la dirección en Render quedó sin esa terminación
SIN_PREFIJO = {"/chat/completions": "/v1/chat/completions", "/models": "/v1/models"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.api_route("/{ruta:path}", methods=["GET", "POST"])
async def reenviar(ruta: str, request: Request):
    ruta = "/" + ruta.rstrip("/")
    ruta = SIN_PREFIJO.get(ruta, ruta)
    autorizacion = request.headers.get("authorization", "")
    dada = autorizacion[7:] if autorizacion.lower().startswith("bearer ") else ""
    if not CLAVE or not secrets.compare_digest(dada.encode(), CLAVE.encode()):
        return JSONResponse({"error": "No autorizado"}, status_code=401)
    if ruta not in PERMITIDOS:
        return JSONResponse({"error": "Ruta no permitida"}, status_code=404)
    destino = OLLAMA + ruta[3:]  # quita el "/v1" repetido
    cuerpo = await request.body()
    pedido = urllib.request.Request(destino, data=cuerpo if request.method == "POST" else None,
                                    method=request.method,
                                    headers={"Content-Type": request.headers.get("content-type", "application/json")})
    try:
        respuesta = urllib.request.urlopen(pedido, timeout=300)
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", "ignore")[:500]
        print(f"  Ollama respondió {e.code}: {detalle}")
        if e.code == 404:
            print(f"  ¿Existe el modelo? Revisa con:  ollama list   (debe aparecer {config.MODELO})")
        return JSONResponse({"error": detalle}, status_code=e.code)
    except Exception as e:
        return JSONResponse({"error": f"No se pudo conectar con Ollama. ¿Está abierto? ({e})"}, status_code=502)

    def trozos():
        with respuesta:
            while True:
                bloque = respuesta.read1(8192)
                if not bloque:
                    break
                yield bloque

    return StreamingResponse(trozos(), status_code=respuesta.status,
                             media_type=respuesta.headers.get("Content-Type"))


if __name__ == "__main__":
    if len(CLAVE) < 24:
        sys.exit("Falta CLAVE_PUENTE en el archivo .env (al menos 24 caracteres). "
                 "Puedes generar una con:  python -c \"import secrets; print(secrets.token_urlsafe(32))\"")
    print(f"\n  Puente listo en http://localhost:8090  ->  {OLLAMA}  (modelo {config.MODELO})")
    print("  Ahora abre el túnel en otra ventana:  ngrok http --url=<tu-dominio>.ngrok-free.app 8090\n")
    uvicorn.run(app, host="127.0.0.1", port=8090)
