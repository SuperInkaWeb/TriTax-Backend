"""
PASO 1: RECOLECTAR INFORMACIÓN TRIBUTARIA (Scrapy)
=================================================
Ejecuta:   python paso1_recolectar.py
Resultado: datos/sunat_paginas.jsonl  (una página por línea)

Los sitios y el límite de páginas de cada uno se configuran en sitios.json.
Puede tardar bastante: espera unos segundos entre páginas a propósito,
para no sobrecargar los servidores de cada sitio.
"""
import json

from scrapy.crawler import CrawlerProcess

import config
from recolector.spider_sunat import SunatSpider


def main():
    config.CARPETA_DATOS.mkdir(exist_ok=True)
    destino = config.ARCHIVO_PAGINAS
    print(f"\nRecolectando hasta {config.MAX_PAGINAS} páginas de {len(config.SITIOS)} sitios:")
    for s in config.SITIOS:
        print(f"  - {s['nombre']}: hasta {s.get('max_paginas', 100)} páginas"
              f"{' (solo temas tributarios)' if s.get('filtrar_tema') else ''}")
    print(f"Guardando en: {destino}\n(Presiona Ctrl+C dos veces para detener)\n")

    proceso = CrawlerProcess(settings={
        "USER_AGENT": f"Mozilla/5.0 (compatible; TributIA-bot/1.0; +{config.CORREO_CONTACTO})",
        "ROBOTSTXT_OBEY": True,
        "DOWNLOAD_DELAY": config.SEGUNDOS_ENTRE_PAGINAS,
        "RANDOMIZE_DOWNLOAD_DELAY": True,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "AUTOTHROTTLE_ENABLED": True,
        "AUTOTHROTTLE_START_DELAY": config.SEGUNDOS_ENTRE_PAGINAS,
        "AUTOTHROTTLE_MAX_DELAY": 30,
        "DEPTH_LIMIT": config.PROFUNDIDAD_MAX,
        "CLOSESPIDER_ITEMCOUNT": config.MAX_PAGINAS,
        "DOWNLOAD_MAXSIZE": 20 * 1024 * 1024,
        "DOWNLOAD_TIMEOUT": 90,
        "RETRY_TIMES": 3,
        "HTTPCACHE_ENABLED": True,           # no vuelve a descargar lo ya leído
        "HTTPCACHE_DIR": str(config.CARPETA_DATOS / "cache_scrapy"),
        "HTTPCACHE_EXPIRATION_SECS": 7 * 24 * 3600,
        "LOG_LEVEL": "INFO",
        "FEEDS": {str(destino): {"format": "jsonlines", "encoding": "utf8", "overwrite": True}},
    })
    proceso.crawl(SunatSpider)
    proceso.start()

    import collections
    por_sitio = collections.Counter()
    if destino.exists():
        for linea in open(destino, encoding="utf-8"):
            try:
                por_sitio[json.loads(linea).get("sitio", "?")] += 1
            except json.JSONDecodeError:
                pass
    print(f"\nListo: {sum(por_sitio.values())} páginas guardadas en {destino}")
    for nombre, n in por_sitio.most_common():
        print(f"  - {nombre}: {n}")
    print("Siguiente paso: python paso2_indexar.py\n")


if __name__ == "__main__":
    main()
