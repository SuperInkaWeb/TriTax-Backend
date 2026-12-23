"""
Funciones para convertir una página web (HTML) o un PDF en texto limpio.
"""
import io
import re

from parsel import Selector

# Partes de la página que no aportan contenido (menús, pies, scripts…)
_RUIDO = [
    "script", "style", "noscript", "nav", "header", "footer", "form",
    "iframe", "svg", "button", "select",
]
_RUIDO_CLASES = ["menu", "navbar", "breadcrumb", "footer", "cookie", "redes", "social"]


def limpiar_espacios(texto: str) -> str:
    texto = texto.replace("\xa0", " ")
    texto = re.sub(r"[ \t]+", " ", texto)
    texto = re.sub(r"\n\s*\n+", "\n\n", texto)
    return texto.strip()


def texto_de_html(html: str) -> tuple[str, str]:
    """Devuelve (titulo, texto) de una página HTML."""
    sel = Selector(text=html)
    titulo = (sel.css("h1::text").get() or sel.css("title::text").get() or "").strip()

    for etiqueta in _RUIDO:
        for nodo in sel.css(etiqueta):
            nodo.drop()
    for clase in _RUIDO_CLASES:
        for nodo in sel.xpath(f'//*[contains(@class, "{clase}") or contains(@id, "{clase}")]'):
            try:
                nodo.drop()
            except Exception:
                pass

    # Saltos de línea en bloques para conservar la estructura
    bloques = sel.xpath(
        "//body//*[self::p or self::li or self::h1 or self::h2 or self::h3 or self::h4 "
        "or self::td or self::th or self::dd or self::dt or self::blockquote or self::pre]"
    )
    partes = []
    for b in bloques:
        t = " ".join(x.strip() for x in b.xpath(".//text()").getall() if x.strip())
        if len(t) > 2:
            nombre = b.root.tag if hasattr(b.root, "tag") else ""
            if nombre in {"h1", "h2", "h3", "h4"}:
                t = f"\n## {t}"
            partes.append(t)
    texto = "\n".join(dict.fromkeys(partes))  # quita repetidos conservando el orden

    if len(texto) < 200:  # páginas antiguas sin <p>: tomar todo el texto
        texto = "\n".join(x.strip() for x in sel.xpath("//body//text()").getall() if x.strip())
    return titulo, limpiar_espacios(texto)


def texto_de_pdf(contenido: bytes, max_paginas: int = 40) -> str:
    """Extrae texto de un PDF (solo los que tienen texto, no escaneados)."""
    from pypdf import PdfReader

    lector = PdfReader(io.BytesIO(contenido))
    paginas = []
    for i, pagina in enumerate(lector.pages):
        if i >= max_paginas:
            break
        paginas.append(pagina.extract_text() or "")
    return limpiar_espacios("\n\n".join(paginas))
