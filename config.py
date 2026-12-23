"""
CONFIGURACIÓN CENTRAL DEL PROYECTO
==================================
Todo lo que normalmente querrás cambiar está en el archivo .env
(copia .env.ejemplo y renómbralo a .env).
"""
import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent
load_dotenv(RAIZ / ".env")


def _env(nombre, defecto=""):
    return os.getenv(nombre, defecto).strip()


# ---------- Marca comercial ----------
NOMBRE_PRODUCTO = _env("NOMBRE_PRODUCTO", "TributIA Perú")
EMPRESA = _env("EMPRESA", "[RAZÓN SOCIAL DE TU EMPRESA]")
RUC_EMPRESA = _env("RUC_EMPRESA", "[RUC]")
CORREO_CONTACTO = _env("CORREO_CONTACTO", "[correo@tuempresa.pe]")

# ---------- ¿Qué cerebro responde a los usuarios? ----------
#   ollama -> tu modelo propio "tributia" (Qwen3) en tu computadora o servidor
#   claude -> Claude de Anthropic, por su API (de pago por uso). Claude solo
#             RESPONDE: sus respuestas no se usan para entrenar a tributia,
#             porque los términos de Anthropic lo prohíben sin permiso escrito.
PROVEEDOR = _env("PROVEEDOR", "ollama").lower()
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")
CLAUDE_MODELO = _env("CLAUDE_MODELO", "claude-sonnet-5-5")
MAX_TOKENS_RESPUESTA = int(_env("MAX_TOKENS_RESPUESTA", "1500"))

# ---------- Modelo propio en la nube (para compararlo con Claude) ----------
# Tu modelo "tributia" en tu Mac, publicado con modelo/puente_modelo.py y un túnel:
#   MODELO_PROPIO_URL=https://<tu-dominio>.ngrok-free.app/v1
#   MODELO_PROPIO_NOMBRE=tributia
# (también sirve cualquier servicio compatible con OpenAI, por ejemplo Groq).
# Cada vez que reentrenes, sube MODELO_PROPIO_VERSION y el tablero compara versiones.
MODELO_PROPIO_URL = _env("MODELO_PROPIO_URL")
MODELO_PROPIO_NOMBRE = _env("MODELO_PROPIO_NOMBRE")
MODELO_PROPIO_API_KEY = _env("MODELO_PROPIO_API_KEY")
MODELO_PROPIO_VERSION = _env("MODELO_PROPIO_VERSION", "tributia-v0")
# si: cada consulta se responde también con el modelo propio, en segundo plano,
# y ambas respuestas quedan guardadas para que los especialistas las evalúen.
COMPARAR_MODELOS = _env("COMPARAR_MODELOS", "si").lower() in {"si", "sí", "true", "1", "yes"}

# ---------- Base de datos (cuentas, fuentes de especialistas, evaluaciones) ----------
# En la nube: la cadena de conexión de Neon (con pooling) o de Supabase (Session pooler).
# Sin ella, se usa un archivo local datos/tributia.db.
def _limpiar_url_bd(valor: str) -> str:
    """Acepta la cadena tal como se copia de Neon o Supabase, aunque venga con
    'psql', comillas, 'DATABASE_URL=' delante o traducida por el navegador."""
    import re as _re
    v = valor.strip()
    for traducido in ("requerido", "requerida", "requerir"):
        v = v.replace("=" + traducido, "=require")
    # Si se pegó un fragmento de código o un .env, se extrae la dirección que contiene
    encontrada = _re.search(r"postgres(?:ql)?://[^\s'\"`]+", v)
    if encontrada:
        return encontrada.group(0)
    # Formato de "parámetros" de Neon: PGHOST=…, PGDATABASE=…, PGUSER=…, PGPASSWORD=…
    pares = dict(_re.findall(r"(PG[A-Z]+)\s*=\s*['\"]?([^'\"\s]+)", v))
    if pares.get("PGHOST") and pares.get("PGUSER") and pares.get("PGPASSWORD"):
        from urllib.parse import quote as _q
        return (f"postgresql://{_q(pares['PGUSER'])}:{_q(pares['PGPASSWORD'])}@{pares['PGHOST']}/"
                f"{pares.get('PGDATABASE', 'neondb')}?sslmode=require")
    if v.upper().startswith("DATABASE_URL="):
        v = v.split("=", 1)[1].strip()
    if v.lower().startswith("psql "):
        v = v[5:].strip()
    v = v.strip("'\"` ")
    for traducido in ("requerido", "requerida", "requerir"):
        v = v.replace("=" + traducido, "=require")
    return v


DATABASE_URL_ORIGINAL = _env("DATABASE_URL")
DATABASE_URL = _limpiar_url_bd(DATABASE_URL_ORIGINAL)


def diagnostico_url_bd() -> str:
    """Describe la forma de DATABASE_URL sin mostrar la contraseña (para los registros)."""
    v = DATABASE_URL_ORIGINAL
    if not v:
        return "vacía"
    partes = [f"{len(v)} caracteres", f"{v.count(chr(10)) + 1} línea(s)"]
    partes.append("contiene 'postgres'" if "postgres" in v.lower() else "NO contiene 'postgres'")
    partes.append("contiene 'neon.tech'" if "neon.tech" in v else "NO contiene 'neon.tech'")
    partes.append("contiene '@'" if "@" in v else "NO contiene '@'")
    inicio = "".join(c if c.isalpha() or c in ":/_ =-'\"" else "·" for c in v[:10])
    partes.append(f"empieza con «{inicio}»")
    return ", ".join(partes)

# ---------- Frontend publicado por separado (repositorio TriTax-Frontend) ----------
# Direcciones desde donde se permite usar la API, separadas por comas. Ejemplo:
#   FRONTEND_ORIGINS=https://tritax-frontend.onrender.com
# Vacío: solo funciona el frontend servido por este mismo backend.
FRONTEND_ORIGINS = [o.strip().rstrip("/") for o in _env("FRONTEND_ORIGINS").split(",") if o.strip()]

# ---------- Seguridad al publicar en internet ----------
# CLAVE_ACCESO: se pide UNA vez, para crear la primera cuenta de administrador.
CLAVE_ACCESO = _env("CLAVE_ACCESO")
LIMITE_CONSULTAS_HORA = int(_env("LIMITE_CONSULTAS_HORA", "30"))  # por usuario

# ---------- Modelo (cerebro) ----------
# Por defecto: modelo abierto Qwen3 servido por Ollama en tu propia máquina.
MODELO_URL = _env("MODELO_URL", "http://localhost:11434/v1")
MODELO = _env("MODELO", "tributia")          # nombre del modelo propio creado con modelo/Modelfile
MODELO_RESPALDO = _env("MODELO_RESPALDO", "qwen3:8b")
MODELO_API_KEY = _env("MODELO_API_KEY", "ollama")  # Ollama no usa clave

# ---------- Modelo MAESTRO (genera datos para reentrenar a tributia) ----------
# Debe ser un modelo cuya licencia permita usar sus respuestas para entrenar otros
# modelos (por ejemplo Qwen3 grande, Apache 2.0, o DeepSeek-R1, MIT).
# Claude NO puede usarse como maestro: los términos de Anthropic lo prohíben
# sin permiso escrito.
MAESTRO_URL = _env("MAESTRO_URL", MODELO_URL)            # por defecto, Ollama local
MAESTRO_MODELO = _env("MAESTRO_MODELO", MODELO_RESPALDO)  # por defecto, qwen3:8b
MAESTRO_API_KEY = _env("MAESTRO_API_KEY", MODELO_API_KEY)

# ---------- Datos ----------
CARPETA_DATOS = RAIZ / "datos"
ARCHIVO_PAGINAS = CARPETA_DATOS / "sunat_paginas.jsonl"
ARCHIVO_INDICE = CARPETA_DATOS / "indice.json"
CARPETA_FRONTEND = RAIZ / "frontend"

# ---------- Recolector (Scrapy) ----------
# Los sitios a leer se configuran en sitios.json (nombre, páginas de inicio,
# dominios, límite de páginas y si se filtra por temas tributarios).
import json as _json

ARCHIVO_SITIOS = RAIZ / "sitios.json"
SITIOS = _json.loads(ARCHIVO_SITIOS.read_text(encoding="utf-8")) if ARCHIVO_SITIOS.exists() else []
SITIOS_INICIALES = [u for s in SITIOS for u in s["inicio"]]
DOMINIOS_PERMITIDOS = sorted({d for s in SITIOS for d in s["dominios"]})
MAX_PAGINAS = sum(s.get("max_paginas", 100) for s in SITIOS) or 400
PROFUNDIDAD_MAX = int(_env("PROFUNDIDAD_MAX", "3"))
SEGUNDOS_ENTRE_PAGINAS = float(_env("SEGUNDOS_ENTRE_PAGINAS", "2"))
INCLUIR_PDF = _env("INCLUIR_PDF", "si").lower() in {"si", "sí", "true", "1", "yes"}

# ---------- Datos tributarios de referencia (verificar cada año) ----------
# UIT 2026: S/ 5 500, aprobada por Decreto Supremo N.° 301-2025-EF.
UIT_VALOR = float(_env("UIT_VALOR", "5500"))
UIT_ANIO = int(_env("UIT_ANIO", "2026"))
UIT_NORMA = _env("UIT_NORMA", "Decreto Supremo N.° 301-2025-EF")
TASA_IGV = float(_env("TASA_IGV", "0.18"))  # 16% IGV + 2% IPM

# ---------- Límites ----------
FRAGMENTOS_POR_RESPUESTA = int(_env("FRAGMENTOS_POR_RESPUESTA", "5"))
MAX_PASOS_HERRAMIENTAS = 4
MAX_MENSAJES_HISTORIAL = 16
MAX_LARGO_MENSAJE = 4000
