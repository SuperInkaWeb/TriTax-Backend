"""
ARAÑA (SPIDER) DE SCRAPY PARA FUENTES TRIBUTARIAS PÚBLICAS
==========================================================
Lee los sitios configurados en sitios.json (SUNAT, El Peruano, Congreso,
Tribunal Fiscal, SBS…), guarda el texto de cada página y sigue los enlaces
internos de cada sitio, con buenas prácticas:
  - Respeta robots.txt (las reglas que cada sitio publica para robots).
  - Espera unos segundos entre páginas para no sobrecargar los servidores.
  - Cada sitio tiene su propio límite de páginas.
  - En los sitios grandes (diarios, Congreso…) solo guarda páginas con temas
    tributarios y visita primero los enlaces que parecen tributarios.
  - NO entra a zonas con clave (SUNAT Operaciones en Línea, intranets, etc.).
"""
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

import scrapy

from config import DOMINIOS_PERMITIDOS, INCLUIR_PDF, SITIOS
from recolector.extraer import texto_de_html, texto_de_pdf

# Direcciones que NO se deben visitar (zonas privadas, trámites, redes sociales…)
_PROHIBIDO = re.compile(
    r"(e-menu|api-seguridad|ww1\.sunat\.gob\.pe/ol-|/ol-ti-|/cl-ti-|/ol-at-|login|logout|"
    r"signin|intranet|/sol/|carrito|consulta-ruc|/cgi-bin/|javascript:|mailto:|tel:|whatsapp|"
    r"facebook\.com|twitter\.com|x\.com|instagram|youtube|tiktok|linkedin|"
    r"/feed|/rss|/print|imprimir|/tag/|/autor/|format=feed|share=)",
    re.I,
)
_EXT_IGNORAR = (
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip", ".rar",
    ".exe", ".mp4", ".mp3", ".avi", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".xml",
)

# Palabras que indican que una página trata temas tributarios
_TEMAS = [
    "tribut", "impuesto", "igv", "renta", "sunat", "uit", "contribuyente", "aduan", "fiscal",
    "arancel", "detraccion", "percepcion", "retencion", "comprobante", "factura", "declaracion",
    "isc", "itf", "exoneracion", "inafect", "regimen", "rus", "mype", "codigo tributario",
    "infraccion", "multa", "fraccionamiento", "devolucion", "credito fiscal", "drawback",
    "tribunal fiscal", "resolucion", "decreto supremo", "decreto legislativo",
]
_MIN_TEMAS = 3  # cuántas menciones tributarias debe tener una página filtrada


def _sin_tildes(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def puntaje_tributario(texto: str) -> int:
    t = _sin_tildes(texto)
    return sum(t.count(p) for p in _TEMAS)


def sitio_de(url: str):
    """Devuelve la configuración del sitio al que pertenece la URL (o None)."""
    partes = urlparse(url)
    host = partes.netloc.lower().split(":")[0]
    for sitio in SITIOS:
        if any(host == d or host.endswith("." + d) for d in sitio["dominios"]):
            rutas = sitio.get("rutas_permitidas")
            if rutas and not any(partes.path.startswith(r) for r in rutas):
                continue
            return sitio
    return None


class SunatSpider(scrapy.Spider):
    name = "fuentes_tributarias"
    allowed_domains = DOMINIOS_PERMITIDOS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.guardadas = Counter()   # páginas guardadas por sitio
        self.pedidas = Counter()     # páginas solicitadas por sitio

    start_urls = [u for s in SITIOS for u in s["inicio"]]

    def _solicitudes_iniciales(self):
        for sitio in SITIOS:
            for url in sitio["inicio"]:
                yield scrapy.Request(url, callback=self.parse, priority=100, dont_filter=True)

    async def start(self):  # Scrapy 2.13 o más nuevo
        for solicitud in self._solicitudes_iniciales():
            yield solicitud

    def start_requests(self):  # Scrapy antiguo
        yield from self._solicitudes_iniciales()

    def _lleno(self, sitio) -> bool:
        return self.guardadas[sitio["nombre"]] >= sitio.get("max_paginas", 100)

    def parse(self, response):
        sitio = sitio_de(response.url)
        if not sitio or self._lleno(sitio):
            return
        nombre = sitio["nombre"]
        tipo = response.headers.get("Content-Type", b"").decode("latin-1").lower()
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")

        # ---- PDF ----
        if "pdf" in tipo or response.url.lower().endswith(".pdf"):
            if not INCLUIR_PDF:
                return
            try:
                texto = texto_de_pdf(response.body)
            except Exception as e:
                self.logger.warning(f"PDF ilegible {response.url}: {e}")
                return
            if len(texto) > 200 and (not sitio.get("filtrar_tema") or puntaje_tributario(texto) >= _MIN_TEMAS):
                self.guardadas[nombre] += 1
                titulo = urlparse(response.url).path.rsplit("/", 1)[-1]
                yield {"url": response.url, "titulo": titulo, "texto": texto, "sitio": nombre,
                       "tipo": "pdf", "fecha_recoleccion": ahora}
            return

        # ---- HTML ----
        if "html" not in tipo:
            return
        titulo, texto = texto_de_html(response.text)
        relevante = not sitio.get("filtrar_tema") or puntaje_tributario(titulo + " " + texto) >= _MIN_TEMAS
        if len(texto) > 150 and relevante:
            self.guardadas[nombre] += 1
            yield {"url": response.url, "titulo": titulo or response.url, "texto": texto, "sitio": nombre,
                   "tipo": "html", "fecha_recoleccion": ahora}

        # ---- Seguir enlaces (primero los que parecen tributarios) ----
        for enlace in response.css("a[href]"):
            href = enlace.attrib.get("href", "").strip()
            url = response.urljoin(href).split("#")[0]
            if not url.startswith("http") or _PROHIBIDO.search(url):
                continue
            if url.lower().endswith(_EXT_IGNORAR):
                continue
            if url.lower().endswith(".pdf") and not INCLUIR_PDF:
                continue
            destino = sitio_de(url)
            if not destino or self._lleno(destino):
                continue
            # no pedir muchísimas más páginas de las que se van a guardar
            if self.pedidas[destino["nombre"]] > destino.get("max_paginas", 100) * 8:
                continue
            ancla = " ".join(enlace.css("::text").getall())
            prioridad = 10 if puntaje_tributario(url + " " + ancla) > 0 else 0
            self.pedidas[destino["nombre"]] += 1
            yield scrapy.Request(url, callback=self.parse, priority=prioridad)

    def closed(self, reason):
        self.logger.info("Páginas guardadas por sitio: " + ", ".join(
            f"{s['nombre']}: {self.guardadas[s['nombre']]}" for s in SITIOS))
