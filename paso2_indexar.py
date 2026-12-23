"""
PASO 2: CREAR EL ÍNDICE DE BÚSQUEDA
===================================
Ejecuta:   python paso2_indexar.py
Lee:       datos/sunat_paginas.jsonl  (y cualquier .jsonl extra en datos/extra/)
Crea:      datos/indice.json

TUS PROPIOS DOCUMENTOS
Copia tus archivos PDF, TXT o MD en la carpeta  datos/documentos/
(puedes crear subcarpetas). Se leen automáticamente al ejecutar este paso.
  - Los PDF deben tener texto seleccionable (no fotos ni escaneos sin OCR).
  - Avanzado: también acepta datos/extra/*.jsonl con {"url", "titulo", "texto"}.
"""
import json
import sys

import config

sys.path.insert(0, str(config.RAIZ / "backend"))
from buscador import Buscador, fragmentar  # noqa: E402


def leer_jsonl(ruta):
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea:
                try:
                    yield json.loads(linea)
                except json.JSONDecodeError:
                    pass


EXTENSIONES = {".pdf", ".txt", ".md"}


def leer_documentos_propios():
    """Lee los PDF/TXT/MD de datos/documentos/ y los devuelve como páginas."""
    from urllib.parse import quote
    from recolector.extraer import texto_de_pdf

    carpeta = config.CARPETA_DATOS / "documentos"
    carpeta.mkdir(parents=True, exist_ok=True)
    for ruta in sorted(carpeta.rglob("*")):
        if ruta.suffix.lower() not in EXTENSIONES or ruta.name.startswith("."):
            continue
        relativa = ruta.relative_to(carpeta).as_posix()
        try:
            if ruta.suffix.lower() == ".pdf":
                texto = texto_de_pdf(ruta.read_bytes(), max_paginas=500)
            else:
                texto = ruta.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            print(f"  ⚠️  No se pudo leer {relativa}: {e}")
            continue
        if len(texto.strip()) < 100:
            print(f"  ⚠️  {relativa}: casi no tiene texto (¿es un escaneo o imagen?). Se omite.")
            continue
        print(f"  📄 {relativa}: {len(texto):,} caracteres")
        yield {
            "url": "/documentos/" + quote(relativa),
            "titulo": ruta.stem.replace("_", " ").replace("-", " "),
            "texto": texto,
            "sitio": "Documentos propios",
        }


def main():
    archivos = []
    if config.ARCHIVO_PAGINAS.exists():
        archivos.append(config.ARCHIVO_PAGINAS)
    archivos += sorted((config.CARPETA_DATOS / "extra").glob("*.jsonl"))
    print("Leyendo documentos propios de datos/documentos/ ...")
    propios = list(leer_documentos_propios())
    if not archivos and not propios:
        sys.exit("No hay datos. Ejecuta paso1_recolectar.py o copia PDFs en datos/documentos/")

    def todas_las_paginas():
        yield from propios
        for archivo in archivos:
            yield from leer_jsonl(archivo)

    fragmentos, urls, textos_vistos = [], set(), set()
    if True:
        for pag in todas_las_paginas():
            if not pag.get("texto") or pag["url"] in urls:
                continue
            urls.add(pag["url"])
            for i, trozo in enumerate(fragmentar(pag["texto"])):
                huella = trozo[:300]
                if huella in textos_vistos:  # menús o textos repetidos en muchas páginas
                    continue
                textos_vistos.add(huella)
                fragmentos.append({
                    "id": f"{len(fragmentos)}",
                    "url": pag["url"],
                    "titulo": (pag.get("titulo") or "")[:200],
                    "sitio": pag.get("sitio", "SUNAT"),
                    "texto": trozo,
                    "fecha": pag.get("fecha_recoleccion", ""),
                })

    Buscador(fragmentos).guardar(config.ARCHIVO_INDICE)
    print(f"Índice creado: {len(urls)} documentos/páginas -> {len(fragmentos)} fragmentos"
          f" (incluye {len(propios)} documentos propios)")
    print(f"Guardado en: {config.ARCHIVO_INDICE}")
    print("Siguiente paso: iniciar el agente (iniciar_windows.bat o iniciar_mac_linux.sh)")


if __name__ == "__main__":
    main()
