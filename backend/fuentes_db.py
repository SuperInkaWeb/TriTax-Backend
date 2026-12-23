"""
FUENTES SUBIDAS POR ESPECIALISTAS
=================================
Un especialista puede agregar a la memoria del agente:
  - un ENLACE (página web o PDF público), que el servidor descarga una vez, o
  - un ARCHIVO (PDF, Word .docx, TXT, MD o HTML).
Se extrae el texto, se corta en fragmentos y entra al buscador al instante.
"""
import io
import ipaddress
import re
import socket
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # para importar recolector

import config
import db
from buscador import fragmentar

TIPOS_FUENTE = ["Norma legal", "Jurisprudencia", "Orientación SUNAT", "Documento propio",
                "Doctrina o informe", "Congreso", "SBS", "Noticia"]
EXTENSIONES = {".pdf", ".docx", ".txt", ".md", ".html", ".htm"}
MAX_BYTES = 15 * 1024 * 1024
SITIO = "Especialistas"


class ErrorFuente(ValueError):
    pass


# ---------- extracción de texto ----------
def _texto_docx(contenido: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    xml = re.sub(r"</w:p>", "\n\n", xml)
    xml = re.sub(r"<w:tab/>", " ", xml)
    texto = re.sub(r"<[^>]+>", "", xml)
    import html
    return html.unescape(texto)


def extraer_texto(contenido: bytes, nombre: str, mime: str = "") -> tuple[str, str]:
    """Devuelve (titulo_sugerido, texto)."""
    from recolector.extraer import limpiar_espacios, texto_de_html, texto_de_pdf
    ext = Path(nombre.lower()).suffix
    if ext == ".pdf" or "pdf" in mime or contenido[:5] == b"%PDF-":
        return "", texto_de_pdf(contenido, max_paginas=300)
    if ext == ".docx":
        return "", limpiar_espacios(_texto_docx(contenido))
    if ext in {".html", ".htm"} or "html" in mime:
        return texto_de_html(contenido.decode("utf-8", "ignore"))
    return "", limpiar_espacios(contenido.decode("utf-8", "ignore"))


# ---------- descarga segura de enlaces ----------
def _direccion_publica(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise ErrorFuente("No se encontró ese sitio web. Revisa el enlace.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


def _validar_url(url: str) -> str:
    url = (url or "").strip()
    partes = urllib.parse.urlparse(url)
    if partes.scheme not in {"http", "https"} or not partes.hostname:
        raise ErrorFuente("El enlace debe empezar con https:// o http://")
    if not _direccion_publica(partes.hostname):
        raise ErrorFuente("Ese enlace apunta a una dirección privada y no se puede leer.")
    return url


class _RedireccionSegura(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validar_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def descargar(url: str) -> tuple[bytes, str, str]:
    """Devuelve (contenido, tipo_mime, url_final)."""
    url = _validar_url(url)
    abridor = urllib.request.build_opener(_RedireccionSegura())
    pedido = urllib.request.Request(url, headers={
        "User-Agent": f"Mozilla/5.0 (compatible; TributIA-bot/1.0; +{config.CORREO_CONTACTO})",
        "Accept": "text/html,application/pdf,*/*;q=0.8"})
    try:
        with abridor.open(pedido, timeout=45) as r:
            contenido = r.read(MAX_BYTES + 1)
            mime = r.headers.get_content_type() or ""
            final = r.geturl()
    except ErrorFuente:
        raise
    except Exception as e:
        raise ErrorFuente(f"No se pudo descargar el enlace ({str(e)[:120]}).")
    if len(contenido) > MAX_BYTES:
        raise ErrorFuente("El documento pesa más de 15 MB.")
    return contenido, mime, final


# ---------- alta, baja y listado ----------
def _guardar(origen, url, titulo, tipo, fecha, nombre_archivo, mime, contenido, texto, usuario_id, nota) -> int:
    if tipo not in TIPOS_FUENTE:
        raise ErrorFuente("Tipo de fuente no válido.")
    if len(texto.strip()) < 200:
        raise ErrorFuente("No se pudo extraer texto suficiente. Si es un PDF escaneado (imagen), "
                          "necesita reconocimiento de texto (OCR) antes de subirlo.")
    n = len(fragmentar(texto))
    return db.ejecutar(
        "INSERT INTO fuentes (origen, url, titulo, tipo_fuente, fecha_norma, nombre_archivo, mime, contenido, "
        "texto, fragmentos, estado, nota, subido_por, creado) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'publicada', ?, ?, ?) "
        "RETURNING id",
        (origen, url, titulo.strip()[:300], tipo, (fecha or "").strip()[:20], nombre_archivo[:200], mime[:100],
         contenido, texto, n, (nota or "").strip()[:1000], usuario_id, db.ahora()))


def agregar_enlace(url: str, titulo: str, tipo: str, fecha: str, nota: str, usuario_id: int) -> int:
    url = url.strip()
    if db.uno("SELECT id FROM fuentes WHERE url = ? AND estado = 'publicada'", (url,)):
        raise ErrorFuente("Ese enlace ya está en la memoria.")
    contenido, mime, final = descargar(url)
    titulo_pag, texto = extraer_texto(contenido, urllib.parse.urlparse(final).path, mime)
    es_pdf = "pdf" in mime or contenido[:5] == b"%PDF-"
    return _guardar("enlace", final, titulo or titulo_pag or final, tipo, fecha, "",
                    mime, contenido if es_pdf else None, texto, usuario_id, nota)


def agregar_archivo(nombre: str, contenido: bytes, titulo: str, tipo: str, fecha: str, nota: str,
                    usuario_id: int) -> int:
    ext = Path(nombre.lower()).suffix
    if ext not in EXTENSIONES:
        raise ErrorFuente("Formato no admitido. Usa PDF, Word (.docx), TXT, MD o HTML.")
    if len(contenido) > MAX_BYTES:
        raise ErrorFuente("El archivo pesa más de 15 MB.")
    try:
        titulo_doc, texto = extraer_texto(contenido, nombre)
    except Exception:
        raise ErrorFuente("No se pudo leer el archivo. ¿Está dañado o protegido con contraseña?")
    mime = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document", ".txt": "text/plain", ".md": "text/markdown",
            ".html": "text/html", ".htm": "text/html"}[ext]
    return _guardar("archivo", "", titulo or titulo_doc or Path(nombre).stem, tipo, fecha, Path(nombre).name,
                    mime, contenido, texto, usuario_id, nota)


def retirar(fuente_id: int):
    db.ejecutar("UPDATE fuentes SET estado = 'retirada' WHERE id = ?", (fuente_id,))


def restaurar(fuente_id: int):
    db.ejecutar("UPDATE fuentes SET estado = 'publicada' WHERE id = ?", (fuente_id,))


def listar() -> list[dict]:
    return db.todos(
        "SELECT f.id, f.origen, f.url, f.titulo, f.tipo_fuente, f.fecha_norma, f.nombre_archivo, f.fragmentos, "
        "f.estado, f.nota, f.creado, u.nombre AS subido_por_nombre, u.correo AS subido_por_correo "
        "FROM fuentes f LEFT JOIN usuarios u ON u.id = f.subido_por ORDER BY f.creado DESC")


def enlace_publico(f: dict) -> str:
    """Dirección que verá el usuario al hacer clic en la cita."""
    if f["origen"] == "enlace":
        return f["url"]
    return f"/fuente/{f['id']}"


def fragmentos_publicados() -> list[dict]:
    """Fragmentos de todas las fuentes publicadas, listos para el buscador."""
    salida = []
    for f in db.todos("SELECT id, origen, url, titulo, tipo_fuente, fecha_norma, texto, creado FROM fuentes "
                      "WHERE estado = 'publicada'"):
        url = enlace_publico(f)
        for trozo in fragmentar(f["texto"]):
            salida.append({"url": url, "titulo": f["titulo"], "texto": trozo, "sitio": SITIO,
                           "tipo_fijo": f["tipo_fuente"], "fecha": f["creado"]})
    return salida


def archivo(fuente_id: int) -> dict | None:
    return db.uno("SELECT id, origen, url, titulo, nombre_archivo, mime, contenido, texto FROM fuentes "
                  "WHERE id = ? AND estado = 'publicada'", (fuente_id,))
