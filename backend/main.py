"""
SERVIDOR (backend) DEL AGENTE TRIBUTARIO
========================================
Ejecuta desde la carpeta del proyecto:   python backend/main.py
Luego abre:                              http://localhost:8000

Funciones:
  - Chat con el agente (Claude o el modelo propio, según PROVEEDOR).
  - Cuentas con roles: administrador, especialista y usuario.
  - Panel del especialista: subir fuentes (enlaces y archivos), evaluar
    a ciegas las respuestas de Claude y del modelo propio, y ver el avance.
"""
import json
import os
import secrets
import sys
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # para importar config

import uvicorn  # noqa: E402
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.responses import (JSONResponse, PlainTextResponse, RedirectResponse, Response,  # noqa: E402
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import config  # noqa: E402
import agente  # noqa: E402
import cuentas  # noqa: E402
import db  # noqa: E402
import evaluaciones  # noqa: E402
import fuentes_db  # noqa: E402

app = FastAPI(title=config.NOMBRE_PRODUCTO, docs_url=None, redoc_url=None, openapi_url=None)
COOKIE = "tributia_sesion"

# Páginas y archivos que se pueden abrir sin haber iniciado sesión
_PUBLICOS = {"/salud", "/api/estado", "/login.html", "/activar.html", "/terminos.html", "/styles.css", "/acceso.css",
             "/config.js", "/api.js",
             "/acceso.js", "/favicon.ico"}
_SOLO_EQUIPO = {"/panel.html", "/panel.js", "/panel.css"}  # especialistas y administradores


@app.on_event("startup")
def iniciar():
    if config.DATABASE_URL_ORIGINAL and not db.ES_POSTGRES:
        print("  ATENCIÓN: DATABASE_URL está definida pero no es una cadena postgresql:// válida. "
              "Se usará una base temporal que se borra en cada reinicio. Revisa el valor en Render.")
        print(f"  Forma de DATABASE_URL (sin la contraseña): {config.diagnostico_url_bd()}")
    db.crear_tablas()
    extra = agente.recargar_indice()
    print(f"  Base de datos: {db.descripcion()} | Fuentes de especialistas: {extra} fragmentos")


# ---------------------------------------------------------------------------
#  Seguridad: sesión obligatoria y roles
# ---------------------------------------------------------------------------
def _ip(request: Request) -> str:
    return (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "desconocida"))


def _token(request: Request) -> str | None:
    """La sesión llega en la cookie (frontend servido aquí) o en la cabecera
    Authorization: Bearer (frontend publicado en otro dominio)."""
    cabecera = request.headers.get("authorization", "")
    if cabecera.lower().startswith("bearer "):
        return cabecera[7:].strip() or None
    return request.cookies.get(COOKIE)


_CORS_METODOS = "GET, POST, OPTIONS"
_CORS_CABECERAS = "Authorization, Content-Type"


def _cabeceras_cors(origen: str) -> dict:
    if origen and origen.rstrip("/") in config.FRONTEND_ORIGINS:
        return {"Access-Control-Allow-Origin": origen, "Vary": "Origin",
                "Access-Control-Allow-Methods": _CORS_METODOS, "Access-Control-Allow-Headers": _CORS_CABECERAS,
                "Access-Control-Max-Age": "600"}
    return {}


@app.middleware("http")
async def control_de_sesion(request: Request, call_next):
    ruta = request.url.path
    cors = _cabeceras_cors(request.headers.get("origin", ""))
    if request.method == "OPTIONS":  # consulta previa del navegador (frontend en otro dominio)
        return Response(status_code=204 if cors else 403, headers=cors)
    respuesta = await _con_sesion(request, call_next, ruta)
    for clave, valor in cors.items():
        respuesta.headers[clave] = valor
    return respuesta


async def _con_sesion(request: Request, call_next, ruta: str):
    usuario = None
    token = _token(request)
    if token:
        usuario = await run_in_threadpool(cuentas.usuario_de_sesion, token)
    request.state.usuario = usuario
    publico = ruta in _PUBLICOS or ruta.startswith("/api/sesion/")
    if not usuario and not publico:
        if ruta.startswith("/api/") or not config.CARPETA_FRONTEND.exists():
            return JSONResponse({"detail": "Inicia sesión para continuar."}, status_code=401)
        destino = ruta.lstrip("/") if ruta not in {"/", "/index.html"} else ""
        return RedirectResponse("/login.html" + (f"?volver={quote(destino)}" if destino else ""), status_code=303)
    if ruta in _SOLO_EQUIPO and usuario["rol"] not in {"especialista", "administrador"}:
        return RedirectResponse("/", status_code=303)
    respuesta = await call_next(request)
    if not ruta.startswith("/api/"):
        respuesta.headers["Cache-Control"] = "no-cache"
    respuesta.headers["X-Content-Type-Options"] = "nosniff"
    respuesta.headers["Referrer-Policy"] = "same-origin"
    respuesta.headers["X-Frame-Options"] = "DENY"
    return respuesta


def _usuario(request: Request, *roles: str) -> dict:
    u = request.state.usuario
    if not u:
        raise HTTPException(401, "Inicia sesión para continuar.")
    if roles and u["rol"] not in roles:
        raise HTTPException(403, "Tu cuenta no tiene permiso para esta sección.")
    return u


def _equipo(request: Request) -> dict:
    return _usuario(request, "especialista", "administrador")


def _admin(request: Request) -> dict:
    return _usuario(request, "administrador")


# Límites de intentos y de consultas
_intentos: dict[str, deque] = defaultdict(deque)


def _permitido(clave: str, maximo: int, segundos: int) -> bool:
    ahora = time.time()
    cola = _intentos[clave]
    while cola and ahora - cola[0] > segundos:
        cola.popleft()
    if len(cola) >= maximo:
        return False
    cola.append(ahora)
    return True


def _con_cookie(request: Request, datos: dict, token: str) -> JSONResponse:
    # El token va también en la respuesta para el frontend publicado en otro dominio
    r = JSONResponse({**datos, "token": token})
    r.set_cookie(COOKIE, token, max_age=cuentas.DIAS_SESION * 86400, httponly=True, samesite="lax",
                 secure=request.url.scheme == "https", path="/")
    return r


# ---------------------------------------------------------------------------
#  Sesión: configuración inicial, entrar, activar cuenta, salir
# ---------------------------------------------------------------------------
class Configurar(BaseModel):
    correo: str = Field(max_length=200)
    nombre: str = Field(default="", max_length=120)
    clave: str = Field(max_length=200)
    clave_acceso: str = Field(default="", max_length=200)


class Entrar(BaseModel):
    correo: str = Field(max_length=200)
    clave: str = Field(max_length=200)


class Activar(BaseModel):
    token: str = Field(max_length=200)
    clave: str = Field(max_length=200)


@app.get("/api/sesion/estado")
def sesion_estado(request: Request):
    u = request.state.usuario
    return {"configurado": cuentas.hay_usuarios(), "requiere_clave_acceso": bool(config.CLAVE_ACCESO),
            "bd_persistente": db.ES_POSTGRES,
            "usuario": cuentas.publico(u) if u else None, "producto": config.NOMBRE_PRODUCTO}


@app.post("/api/sesion/configurar")
def sesion_configurar(datos: Configurar, request: Request):
    """Crea la PRIMERA cuenta (administrador). Solo funciona mientras no exista ninguna."""
    if not _permitido(f"config:{_ip(request)}", 5, 900):
        raise HTTPException(429, "Demasiados intentos. Espera 15 minutos.")
    if config.CLAVE_ACCESO and not secrets.compare_digest(datos.clave_acceso.encode(), config.CLAVE_ACCESO.encode()):
        raise HTTPException(403, "La clave de acceso no es correcta.")
    try:
        u = cuentas.crear_primer_administrador(datos.correo, datos.nombre, datos.clave)
    except cuentas.ErrorCuenta as e:
        raise HTTPException(400, str(e))
    return _con_cookie(request, {"usuario": cuentas.publico(u)}, cuentas.abrir_sesion(u))


@app.post("/api/sesion/entrar")
def sesion_entrar(datos: Entrar, request: Request):
    if not _permitido(f"entrar:{_ip(request)}", 10, 900) or not _permitido(f"correo:{datos.correo.lower()}", 8, 900):
        raise HTTPException(429, "Demasiados intentos. Espera 15 minutos y vuelve a intentarlo.")
    u = cuentas.autenticar(datos.correo, datos.clave)
    if not u:
        raise HTTPException(401, "Correo o contraseña incorrectos.")
    return _con_cookie(request, {"usuario": cuentas.publico(u)}, cuentas.abrir_sesion(u))


@app.get("/api/sesion/enlace")
def sesion_enlace(token: str, request: Request):
    if not _permitido(f"enlace:{_ip(request)}", 30, 900):
        raise HTTPException(429, "Demasiados intentos.")
    u = cuentas.usuario_de_enlace(token)
    if not u:
        raise HTTPException(404, "El enlace no es válido o ya venció. Pide uno nuevo al administrador.")
    return {"correo": u["correo"], "nombre": u["nombre"], "rol": u["rol"]}


@app.post("/api/sesion/activar")
def sesion_activar(datos: Activar, request: Request):
    if not _permitido(f"activar:{_ip(request)}", 10, 900):
        raise HTTPException(429, "Demasiados intentos.")
    try:
        u = cuentas.activar(datos.token, datos.clave)
    except cuentas.ErrorCuenta as e:
        raise HTTPException(400, str(e))
    return _con_cookie(request, {"usuario": cuentas.publico(u)}, cuentas.abrir_sesion(u))


@app.post("/api/sesion/salir")
def sesion_salir(request: Request):
    cuentas.cerrar_sesion(_token(request))
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/")
    return r


# ---------------------------------------------------------------------------
#  Chat
# ---------------------------------------------------------------------------
class Mensaje(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=config.MAX_LARGO_MENSAJE * 3)


class PeticionChat(BaseModel):
    mensajes: list[Mensaje] = Field(min_length=1, max_length=100)
    modo: Literal["profesional", "contribuyente"] = "profesional"


class Reporte(BaseModel):
    pregunta: str = Field(max_length=config.MAX_LARGO_MENSAJE)
    respuesta: str = Field(max_length=20000)
    comentario: str = Field(default="", max_length=2000)
    modo: str = Field(default="", max_length=20)


def fecha_base() -> str:
    """Fecha en que se actualizó por última vez la memoria recolectada por el robot."""
    if not config.ARCHIVO_INDICE.exists():
        return ""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(config.ARCHIVO_INDICE.stat().st_mtime, ZoneInfo("America/Lima")).strftime("%d/%m/%Y")


def _comparando() -> bool:
    return config.COMPARAR_MODELOS and config.PROVEEDOR == "claude" and agente.hay_modelo_propio_en_nube()


def _proveedor_propio() -> str:
    url = config.MODELO_PROPIO_URL.lower()
    if "ngrok" in url:
        return "equipos administrados por el Titular, a través de un túnel cifrado de ngrok, Inc. (Estados Unidos)"
    for clave, nombre in {"groq.com": "Groq, Inc. (Estados Unidos)", "openrouter.ai": "OpenRouter, Inc. (Estados Unidos)",
                          "together": "Together AI (Estados Unidos)"}.items():
        if clave in url:
            return nombre
    return ""


@app.get("/salud")
def salud():
    """Comprobación simple para el servicio en la nube (no requiere sesión)."""
    return {"ok": True}


@app.get("/api/estado")
def estado(request: Request):
    u = request.state.usuario
    return {
        "producto": config.NOMBRE_PRODUCTO,
        "empresa": config.EMPRESA,
        "ruc": config.RUC_EMPRESA,
        "correo": config.CORREO_CONTACTO,
        "modelo": agente.modelo_activo(),
        "proveedor": config.PROVEEDOR,
        "comparando": _comparando(),
        "modelo_propio": config.MODELO_PROPIO_NOMBRE if _comparando() else "",
        "proveedor_propio": _proveedor_propio() if _comparando() else "",
        "proveedor_bd": db.proveedor(),
        "bd_persistente": db.ES_POSTGRES,
        "documentos_indexados": len({f["url"] for f in agente.buscador.fragmentos}),
        "fragmentos": len(agente.buscador.fragmentos),
        "uit": {"anio": config.UIT_ANIO, "valor": config.UIT_VALOR, "norma": config.UIT_NORMA},
        "tasa_igv": config.TASA_IGV,
        "actualizado": fecha_base(),
        "usuario": cuentas.publico(u) if u else None,
    }


@app.get("/api/buscar")
def buscar(q: str, k: int = 5):
    """Útil para revisar qué encuentra el buscador (sin usar el modelo)."""
    return agente.buscador.buscar(q, k=min(k, 20))


@app.get("/api/fuentes")
def fuentes():
    """Resumen de las fuentes que componen la memoria del agente."""
    from collections import Counter
    paginas = Counter()
    vistos = set()
    for f in agente.buscador.fragmentos:
        if f["url"] not in vistos:
            vistos.add(f["url"])
            paginas[f.get("sitio", "SUNAT")] += 1
    sitios = [{"nombre": s["nombre"], "inicio": s["inicio"][0], "filtra_tema": s.get("filtrar_tema", False),
               "paginas": paginas.get(s["nombre"], 0)} for s in config.SITIOS]
    for extra in ("Documentos propios", fuentes_db.SITIO):
        if paginas.get(extra):
            sitios.append({"nombre": extra, "inicio": "", "filtra_tema": False, "paginas": paginas[extra]})
    return {"actualizado": fecha_base(), "sitios": sitios, "total_paginas": len(vistos),
            "fragmentos": len(agente.buscador.fragmentos)}


@app.get("/fuente/{fuente_id}")
def abrir_fuente(fuente_id: int):
    """Abre una fuente subida por un especialista (el archivo original o su enlace)."""
    f = fuentes_db.archivo(fuente_id)
    if not f:
        raise HTTPException(404, "La fuente no existe o fue retirada.")
    if f["origen"] == "enlace" and not f["contenido"]:
        return RedirectResponse(f["url"], status_code=302)
    if f["contenido"]:
        nombre = f["nombre_archivo"] or f"fuente-{f['id']}.pdf"
        inline = "inline" if f["mime"] in {"application/pdf", "text/plain", "text/markdown"} else "attachment"
        return Response(bytes(f["contenido"]), media_type=f["mime"] or "application/octet-stream",
                        headers={"Content-Disposition": f"{inline}; filename*=UTF-8''{quote(nombre)}",
                                 "Content-Security-Policy": "sandbox"})
    return PlainTextResponse(f["texto"])


@app.post("/api/reporte")
def reportar(reporte: Reporte, request: Request):
    """Guarda las respuestas que un usuario marcó como incorrectas (las revisan los especialistas)."""
    u = _usuario(request)
    db.ejecutar("INSERT INTO reportes (usuario_id, pregunta, respuesta, comentario, modo, creado) "
                "VALUES (?, ?, ?, ?, ?, ?)", (u["id"], reporte.pregunta, reporte.respuesta, reporte.comentario,
                                              reporte.modo, db.ahora()))
    return {"ok": True}


def _respuesta_del_modelo_propio(consulta_id: int, historial: list, modo: str, fragmentos: list):
    """En segundo plano: responde la misma consulta con el modelo propio y la guarda para comparar."""
    try:
        r = agente.responder_completo(historial, modo, motor="propio", fragmentos=fragmentos)
        estado_r = "ok" if r["texto"] else "error"
        evaluaciones.guardar_respuesta(consulta_id, "propio", r["modelo"], config.MODELO_PROPIO_VERSION, r["texto"],
                                       estado_r, "" if r["texto"] else "Respuesta vacía", r["segundos"])
    except Exception as e:
        try:
            evaluaciones.guardar_respuesta(consulta_id, "propio", config.MODELO_PROPIO_NOMBRE,
                                           config.MODELO_PROPIO_VERSION, "", "error", str(e))
        except Exception:
            pass
        print(f"[modelo propio] error en la consulta {consulta_id}: {e}")


def _mensaje_de_error(e: Exception) -> str:
    texto = str(e).lower()
    if config.PROVEEDOR == "claude" and ("authentication" in texto or "401" in texto
                                          or "anthropic_api_key" in texto or "api_key" in texto):
        return "La clave de la API de Claude no es válida o falta. Revisa ANTHROPIC_API_KEY."
    if config.PROVEEDOR == "claude" and ("credit" in texto or "billing" in texto):
        return "La cuenta de la API de Claude no tiene saldo. Revisa la facturación en la consola de Anthropic."
    if "rate" in texto and "limit" in texto or "429" in texto or "overloaded" in texto:
        return "El servicio del modelo está ocupado. Inténtalo en unos segundos."
    if "connect" in texto or "refused" in texto:
        return "No se pudo conectar con el modelo. ¿Está abierto Ollama?"
    if "not found" in texto or "404" in texto:
        return f"El modelo no está instalado. Ejecuta: ollama pull {config.MODELO_RESPALDO}"
    return f"Error del modelo: {str(e)[:300]}"


@app.post("/api/chat")
def chat(peticion: PeticionChat, request: Request):
    u = _usuario(request)
    if not _permitido(f"chat:{u['id']}", config.LIMITE_CONSULTAS_HORA, 3600):
        raise HTTPException(429, "Llegaste al límite de consultas por hora. Inténtalo más tarde.")
    historial = [m.model_dump() for m in peticion.mensajes]
    if historial[-1]["role"] != "user":
        raise HTTPException(400, "El último mensaje debe ser del usuario")
    if len(historial[-1]["content"]) > config.MAX_LARGO_MENSAJE:
        raise HTTPException(400, "El mensaje es demasiado largo")

    def eventos():
        partes, fuentes_vistas, modelo, inicio, completo = [], [], "", time.time(), False
        fragmentos = agente.fragmentos_para(historial)
        try:
            for evento in agente.responder_stream(historial, peticion.modo, fragmentos=fragmentos):
                if evento["tipo"] == "texto":
                    partes.append(evento["texto"])
                elif evento["tipo"] == "fuentes":
                    fuentes_vistas = evento["fuentes"]
                elif evento["tipo"] == "fin":
                    modelo, completo = evento.get("modelo", ""), True
                yield json.dumps(evento, ensure_ascii=False) + "\n"
        except Exception as e:
            yield json.dumps({"tipo": "error", "detalle": _mensaje_de_error(e)}, ensure_ascii=False) + "\n"
            return
        if not completo:
            return
        # Guardar la consulta y la respuesta; luego, la del modelo propio para comparar
        try:
            cid = evaluaciones.guardar_consulta(u["id"], historial[-1]["content"], historial, peticion.modo,
                                                fuentes_vistas)
            motor = "claude" if config.PROVEEDOR == "claude" else "ollama"
            evaluaciones.guardar_respuesta(cid, motor, modelo, modelo, "".join(partes).strip(),
                                           segundos=round(time.time() - inicio, 1))
            if _comparando():
                threading.Thread(target=_respuesta_del_modelo_propio,
                                 args=(cid, historial, peticion.modo, fragmentos), daemon=True).start()
        except Exception as e:
            print(f"[base de datos] no se pudo guardar la consulta: {e}")

    return StreamingResponse(eventos(), media_type="application/x-ndjson")


# ---------------------------------------------------------------------------
#  Panel del especialista: fuentes
# ---------------------------------------------------------------------------
class NuevoEnlace(BaseModel):
    url: str = Field(max_length=2000)
    titulo: str = Field(default="", max_length=300)
    tipo: str = Field(max_length=40)
    fecha: str = Field(default="", max_length=20)
    nota: str = Field(default="", max_length=1000)


@app.get("/api/panel/fuentes")
def panel_fuentes(request: Request):
    _equipo(request)
    return {"fuentes": fuentes_db.listar(), "tipos": fuentes_db.TIPOS_FUENTE,
            "extensiones": sorted(fuentes_db.EXTENSIONES)}


@app.post("/api/panel/fuentes/enlace")
def panel_agregar_enlace(datos: NuevoEnlace, request: Request):
    u = _equipo(request)
    if not _permitido(f"fuente:{u['id']}", 60, 3600):
        raise HTTPException(429, "Demasiadas fuentes en una hora.")
    try:
        fid = fuentes_db.agregar_enlace(datos.url, datos.titulo, datos.tipo, datos.fecha, datos.nota, u["id"])
    except fuentes_db.ErrorFuente as e:
        raise HTTPException(400, str(e))
    agente.recargar_indice()
    return {"id": fid, "fragmentos_total": len(agente.buscador.fragmentos)}


@app.post("/api/panel/fuentes/archivo")
async def panel_agregar_archivo(request: Request, archivo: UploadFile = File(...), titulo: str = Form(""),
                                tipo: str = Form(...), fecha: str = Form(""), nota: str = Form("")):
    u = _equipo(request)
    if not _permitido(f"fuente:{u['id']}", 60, 3600):
        raise HTTPException(429, "Demasiadas fuentes en una hora.")
    contenido = await archivo.read(fuentes_db.MAX_BYTES + 1)
    try:
        fid = await run_in_threadpool(fuentes_db.agregar_archivo, archivo.filename or "documento", contenido,
                                      titulo[:300], tipo, fecha[:20], nota[:1000], u["id"])
    except fuentes_db.ErrorFuente as e:
        raise HTTPException(400, str(e))
    await run_in_threadpool(agente.recargar_indice)
    return {"id": fid, "fragmentos_total": len(agente.buscador.fragmentos)}


@app.post("/api/panel/fuentes/{fuente_id}/{accion}")
def panel_estado_fuente(fuente_id: int, accion: Literal["retirar", "restaurar"], request: Request):
    _equipo(request)
    (fuentes_db.retirar if accion == "retirar" else fuentes_db.restaurar)(fuente_id)
    agente.recargar_indice()
    return {"ok": True}


# ---------------------------------------------------------------------------
#  Panel del especialista: evaluación a ciegas y tablero
# ---------------------------------------------------------------------------
class Evaluacion(BaseModel):
    clave_a: str = Field(max_length=40)
    clave_b: str = Field(max_length=40)
    calif_a: Literal["correcta", "parcial", "incorrecta"]
    calif_b: Literal["correcta", "parcial", "incorrecta"]
    cita_a: bool = False
    cita_b: bool = False
    preferida: Literal["a", "b", "empate"]
    nota: str = Field(default="", max_length=2000)
    correccion: str = Field(default="", max_length=20000)


@app.get("/api/panel/evaluar")
def panel_pendientes(request: Request):
    u = _equipo(request)
    return {"pendientes": evaluaciones.pendientes(u["id"]), "comparando": _comparando(),
            "version_propio": config.MODELO_PROPIO_VERSION}


@app.get("/api/panel/evaluar/{consulta_id}")
def panel_par(consulta_id: int, request: Request):
    _equipo(request)
    par = evaluaciones.par_a_ciegas(consulta_id)
    if not par:
        raise HTTPException(404, "Esta consulta todavía no tiene las dos respuestas.")
    return par


@app.post("/api/panel/evaluar/{consulta_id}")
def panel_evaluar(consulta_id: int, datos: Evaluacion, request: Request):
    u = _equipo(request)
    try:
        revelado = evaluaciones.guardar_evaluacion(consulta_id, u["id"], datos.clave_a, datos.clave_b, datos.calif_a,
                                                   datos.calif_b, datos.cita_a, datos.cita_b, datos.preferida,
                                                   datos.nota, datos.correccion)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"revelado": revelado}


@app.get("/api/panel/tablero")
def panel_tablero(request: Request):
    _equipo(request)
    return {**evaluaciones.tablero(), "version_actual": config.MODELO_PROPIO_VERSION,
            "modelo_propio": config.MODELO_PROPIO_NOMBRE, "modelo_claude": config.CLAUDE_MODELO,
            "comparando": _comparando()}


@app.get("/api/panel/reportes")
def panel_reportes(request: Request):
    _equipo(request)
    return {"reportes": db.todos(
        "SELECT r.id, r.pregunta, r.respuesta, r.comentario, r.modo, r.creado, u.nombre, u.correo "
        "FROM reportes r LEFT JOIN usuarios u ON u.id = r.usuario_id ORDER BY r.creado DESC LIMIT 100")}


# ---------------------------------------------------------------------------
#  Administración de usuarios
# ---------------------------------------------------------------------------
class NuevoUsuario(BaseModel):
    correo: str = Field(max_length=200)
    nombre: str = Field(default="", max_length=120)
    rol: Literal["administrador", "especialista", "usuario"]


class CambioUsuario(BaseModel):
    rol: Literal["administrador", "especialista", "usuario"] | None = None
    activo: bool | None = None


@app.get("/api/admin/usuarios")
def admin_usuarios(request: Request):
    _admin(request)
    return {"usuarios": cuentas.listar()}


@app.post("/api/admin/usuarios")
def admin_invitar(datos: NuevoUsuario, request: Request):
    _admin(request)
    try:
        u, token = cuentas.invitar(datos.correo, datos.nombre, datos.rol)
    except cuentas.ErrorCuenta as e:
        raise HTTPException(400, str(e))
    return {"usuario": cuentas.publico(u), "token": token, "horas": cuentas.HORAS_ENLACE}


@app.post("/api/admin/usuarios/{uid}")
def admin_cambiar(uid: int, datos: CambioUsuario, request: Request):
    yo = _admin(request)
    objetivo = db.uno("SELECT * FROM usuarios WHERE id = ?", (uid,))
    if not objetivo:
        raise HTTPException(404, "La cuenta no existe.")
    deja_de_ser_admin = objetivo["rol"] == "administrador" and (
        (datos.rol and datos.rol != "administrador") or datos.activo is False)
    if deja_de_ser_admin and objetivo["activo"] and cuentas.administradores_activos() <= 1:
        raise HTTPException(400, "Debe quedar al menos un administrador activo.")
    if uid == yo["id"] and datos.activo is False:
        raise HTTPException(400, "No puedes desactivar tu propia cuenta.")
    try:
        cuentas.actualizar(uid, rol=datos.rol, activo=datos.activo)
    except cuentas.ErrorCuenta as e:
        raise HTTPException(400, str(e))
    return {"usuario": cuentas.publico(db.uno("SELECT * FROM usuarios WHERE id = ?", (uid,)))}


@app.post("/api/admin/usuarios/{uid}/enlace")
def admin_nuevo_enlace(uid: int, request: Request):
    _admin(request)
    if not db.uno("SELECT id FROM usuarios WHERE id = ?", (uid,)):
        raise HTTPException(404, "La cuenta no existe.")
    return {"token": cuentas.nuevo_enlace(uid), "horas": cuentas.HORAS_ENLACE}


@app.get("/api/admin/exportar-entrenamiento")
def admin_exportar(request: Request):
    """Ejemplos validados para reentrenar a tributia. Nunca incluye respuestas de Claude."""
    _admin(request)
    lineas = "\n".join(json.dumps(e, ensure_ascii=False) for e in evaluaciones.ejemplos_para_entrenar())
    return Response(lineas + ("\n" if lineas else ""), media_type="application/x-ndjson",
                    headers={"Content-Disposition": 'attachment; filename="ejemplos_validados.jsonl"'})


@app.post("/api/admin/recargar-indice")
def recargar(request: Request):
    _admin(request)
    agente.recargar_indice()
    return {"fragmentos": len(agente.buscador.fragmentos)}


# Documentos propios (PDF/TXT) para que los enlaces de las fuentes se puedan abrir
(config.CARPETA_DATOS / "documentos").mkdir(parents=True, exist_ok=True)
app.mount("/documentos", StaticFiles(directory=config.CARPETA_DATOS / "documentos"), name="documentos")
if config.CARPETA_FRONTEND.exists():  # en el repositorio TriTax-Backend no hay frontend
    app.mount("/", StaticFiles(directory=config.CARPETA_FRONTEND, html=True), name="frontend")
else:
    @app.get("/")
    def inicio():
        return {"servicio": config.NOMBRE_PRODUCTO, "api": "ok", "frontend": config.FRONTEND_ORIGINS}


if __name__ == "__main__":
    puerto = int(os.getenv("PORT", "8000"))
    print(f"\n  {config.NOMBRE_PRODUCTO} listo -> http://localhost:{puerto}")
    print(f"  Modelo: {agente.modelo_activo()} | Fragmentos indexados: {len(agente.buscador.fragmentos)}\n")
    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=puerto, proxy_headers=True,
                forwarded_allow_ips="*")
