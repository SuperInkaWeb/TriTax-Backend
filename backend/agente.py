"""
EL AGENTE TRIBUTARIO
====================
Para cada pregunta:
  1. Busca los fragmentos más relevantes de SUNAT (RAG).
  2. Se los entrega al modelo junto con las reglas y datos oficiales (UIT, IGV).
  3. El modelo puede usar herramientas (IGV, UIT, calculadora, más búsquedas).
  4. La respuesta se envía palabra por palabra (streaming) con sus fuentes.
"""
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from openai import OpenAI

import config
import herramientas
from buscador import Buscador

cliente = OpenAI(base_url=config.MODELO_URL, api_key=config.MODELO_API_KEY or "x")
_base = Buscador.cargar(config.ARCHIVO_INDICE).fragmentos  # lo recolectado por el robot (Scrapy)
buscador = Buscador(_base)
herramientas._buscador = buscador
_modelo_activo = None
_cliente_propio = None


def recargar_indice(con_base_de_datos: bool = True):
    """Memoria = páginas recolectadas por el robot + fuentes subidas por especialistas."""
    global buscador, _base
    _base = Buscador.cargar(config.ARCHIVO_INDICE).fragmentos
    extra = []
    if con_base_de_datos:
        try:
            import fuentes_db
            extra = fuentes_db.fragmentos_publicados()
        except Exception as e:  # sin base de datos el agente sigue funcionando con lo recolectado
            print(f"[memoria] No se pudieron cargar las fuentes de especialistas: {e}")
    buscador = Buscador(_base + extra)
    herramientas._buscador = buscador
    return len(extra)


def hay_modelo_propio_en_nube() -> bool:
    return bool(config.MODELO_PROPIO_URL and config.MODELO_PROPIO_NOMBRE)


def _propio():
    global _cliente_propio
    if _cliente_propio is None:
        _cliente_propio = OpenAI(base_url=config.MODELO_PROPIO_URL, api_key=config.MODELO_PROPIO_API_KEY or "x",
                                 timeout=300)
    return _cliente_propio


def modelo_activo(motor: str | None = None) -> str:
    """Claude, o el modelo propio 'tributia' (si aún no se creó, el modelo base)."""
    global _modelo_activo
    motor = motor or config.PROVEEDOR
    if motor == "claude":
        return config.CLAUDE_MODELO
    if motor == "propio":
        return config.MODELO_PROPIO_NOMBRE
    if _modelo_activo:
        return _modelo_activo
    try:
        disponibles = {m.id for m in cliente.models.list().data}
        nombres = disponibles | {d.split(":")[0] for d in disponibles}
        _modelo_activo = config.MODELO if config.MODELO in nombres else config.MODELO_RESPALDO
    except Exception:
        return config.MODELO  # no se pudo consultar: se intentará igual
    return _modelo_activo


_REGLAS_COMUNES = """
REGLAS GENERALES:
- Básate en los FRAGMENTOS DE FUENTES OFICIALES que acompañan la pregunta. Cada uno indica su TIPO (Norma legal, Jurisprudencia, Orientación SUNAT, Congreso, Documento propio, Noticia, SBS). Cita con su número entre corchetes, por ejemplo [1].
- Jerarquía: las normas legales y la jurisprudencia de observancia obligatoria prevalecen sobre la orientación de SUNAT, y esta sobre las noticias. Si las fuentes se contradicen, dilo.
- Menciona un artículo, número de norma o número de RTF SOLO si aparece en los fragmentos. NUNCA inventes tasas, plazos, montos, artículos ni números de normas.
- Si los fragmentos no contienen la respuesta, dilo con claridad y recomienda verificar en la fuente oficial.
- Para cualquier cálculo usa las herramientas (calcular_igv, valor_uit, calculadora); no calcules de memoria.
- No eres SUNAT ni hablas en su nombre. Nunca pidas la Clave SOL, contraseñas ni datos bancarios.
- Si preguntan algo ajeno a tributación, responde brevemente y vuelve al tema tributario."""

_MODO_PROFESIONAL = """
MODO PROFESIONAL (el usuario es contador, abogado tributarista o asistente contable):
- Usa lenguaje técnico preciso, sin explicar conceptos básicos.
- Estructura SIEMPRE la respuesta con estos encabezados en negrita, cada uno en su propia línea:
**Respuesta breve**
(1 a 3 oraciones con la conclusión)
**Base legal**
(lista de normas, artículos o RTF que sustentan la respuesta, con su cita [n]; si no hay base legal en los fragmentos, escribe: "No se encontró base legal en las fuentes consultadas.")
**Análisis**
(desarrollo técnico)
**Consideraciones**
(riesgos, excepciones, contingencias o puntos a verificar)"""

_MODO_CONTRIBUYENTE = """
MODO CONTRIBUYENTE (el usuario no tiene formación contable):
- Responde en español claro y sencillo, con ejemplos cuando ayuden y listas cortas.
- Evita tecnicismos; si usas uno, explícalo en pocas palabras.
- Termina recomendando consultar a un contador cuando la decisión tenga consecuencias económicas."""


def instrucciones_sistema(modo: str = "profesional") -> str:
    hoy = datetime.now(ZoneInfo("America/Lima")).strftime("%d/%m/%Y")
    cabecera = f"""Eres {config.NOMBRE_PRODUCTO}, un agente de inteligencia artificial especializado en el sistema tributario peruano.
Fecha de hoy: {hoy}.
Datos oficiales vigentes: UIT {config.UIT_ANIO} = S/ {config.UIT_VALOR:,.0f} ({config.UIT_NORMA}); tasa total del IGV = {config.TASA_IGV*100:.0f}% (16% IGV + 2% IPM)."""
    return cabecera + _REGLAS_COMUNES + (_MODO_CONTRIBUYENTE if modo == "contribuyente" else _MODO_PROFESIONAL)


# ---------- Tipo de cada fuente (para priorizar y mostrar) ----------
_PESOS = {"Norma legal": 1.3, "Jurisprudencia": 1.3, "Orientación SUNAT": 1.1, "Congreso": 1.0,
          "Documento propio": 1.2, "Doctrina o informe": 1.1, "SBS": 0.9, "Noticia": 0.7, "Fuente oficial": 1.0}


def tipo_de_fuente(f: dict) -> str:
    if f.get("tipo_fijo"):  # elegido por el especialista al subir la fuente
        return f["tipo_fijo"]
    url = f.get("url", "").lower()
    sitio = f.get("sitio", "")
    if sitio == "Documentos propios":
        return "Documento propio"
    if "busquedas.elperuano" in url or "/legislacion/" in url or "leyes.congreso" in url or "spij" in url:
        return "Norma legal"
    if "mef.gob.pe" in url or "tribunal" in url or "/rtf" in url:
        return "Jurisprudencia"
    if "elperuano.pe" in url:
        return "Noticia"
    if "sunat.gob.pe" in url:
        return "Orientación SUNAT"
    if "congreso" in url:
        return "Congreso"
    if "sbs.gob.pe" in url:
        return "SBS"
    return "Fuente oficial"


def buscar_priorizado(consulta: str, k: int) -> list[dict]:
    candidatos = buscador.buscar(consulta, k=k * 3)
    for c in candidatos:
        c["tipo"] = tipo_de_fuente(c)
        c["puntaje_final"] = c.get("puntaje", 0) * _PESOS.get(c["tipo"], 1.0)
    candidatos.sort(key=lambda c: c["puntaje_final"], reverse=True)
    return candidatos[:k]


def _fecha_corta(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ZoneInfo("America/Lima")).strftime("%d/%m/%Y")
    except Exception:
        return ""


def _bloque_contexto(fragmentos: list[dict]) -> str:
    if not fragmentos:
        return "FRAGMENTOS DE FUENTES OFICIALES: (no se encontraron documentos relacionados)"
    partes = [f"[{i}] TIPO: {f.get('tipo', 'Fuente oficial')} | {f.get('sitio', '')} | {f['titulo']} | {f['url']}\n{f['texto']}"
              for i, f in enumerate(fragmentos, 1)]
    return "FRAGMENTOS DE FUENTES OFICIALES:\n\n" + "\n\n---\n\n".join(partes)


class _FiltroPensamiento:
    """Oculta el razonamiento interno <think>…</think> que algunos modelos (Qwen3) escriben."""

    def __init__(self):
        self.dentro = False
        self.buffer = ""

    def filtrar(self, texto: str) -> str:
        self.buffer += texto
        salida = ""
        while self.buffer:
            if self.dentro:
                fin = self.buffer.find("</think>")
                if fin == -1:
                    self.buffer = self.buffer[-10:]
                    return salida
                self.buffer = self.buffer[fin + 8:]
                self.dentro = False
            else:
                ini = self.buffer.find("<think>")
                if ini == -1:
                    # guardar un posible "<thi" incompleto al final
                    corte = self.buffer.rfind("<")
                    if corte != -1 and "<think>".startswith(self.buffer[corte:]):
                        salida += self.buffer[:corte]
                        self.buffer = self.buffer[corte:]
                    else:
                        salida += self.buffer
                        self.buffer = ""
                    return salida
                salida += self.buffer[:ini]
                self.buffer = self.buffer[ini + 7:]
                self.dentro = True
        return salida


def _ejecutar(nombre: str, argumentos: str) -> str:
    funcion = herramientas.FUNCIONES.get(nombre)
    if not funcion:
        return f"Herramienta desconocida: {nombre}"
    try:
        return str(funcion(**json.loads(argumentos or "{}")))
    except Exception as e:
        return f"Error al usar {nombre}: {e}"


def fragmentos_para(historial: list[dict]) -> list[dict]:
    pregunta = historial[-1]["content"]
    # Para preguntas de seguimiento cortas, buscar también con el mensaje anterior
    consulta = pregunta
    if len(pregunta) < 60 and len(historial) >= 3:
        consulta = historial[-3]["content"] + " " + pregunta
    return buscar_priorizado(consulta, config.FRAGMENTOS_POR_RESPUESTA)


def responder_stream(historial: list[dict], modo: str = "profesional", motor: str | None = None,
                     fragmentos: list[dict] | None = None):
    """Generador de eventos: fuentes, herramienta, texto, fin, error.
    motor: "claude", "ollama" (modelo propio en tu equipo) o "propio" (modelo propio en la nube)."""
    motor = motor or config.PROVEEDOR
    pregunta = historial[-1]["content"]
    if fragmentos is None:
        fragmentos = fragmentos_para(historial)
    yield {"tipo": "fuentes", "fuentes": [
        {"n": i, "titulo": f["titulo"], "url": f["url"], "sitio": f.get("sitio", ""),
         "tipo": f.get("tipo", ""), "fecha": _fecha_corta(f.get("fecha", ""))}
        for i, f in enumerate(fragmentos, 1)]}

    sistema = instrucciones_sistema(modo)
    anteriores = [m for m in historial[-config.MAX_MENSAJES_HISTORIAL:-1] if m["content"].strip()]
    while anteriores and anteriores[0]["role"] != "user":  # la conversación debe empezar con el usuario
        anteriores.pop(0)
    ultimo = {"role": "user", "content": f"{_bloque_contexto(fragmentos)}\n\nPREGUNTA DEL USUARIO:\n{pregunta}"}

    if motor == "claude":
        yield from _responder_con_claude(sistema, anteriores + [ultimo])
        return

    mensajes = [{"role": "system", "content": sistema}] + anteriores + [ultimo]
    if motor == "propio":
        api, modelo = _propio(), config.MODELO_PROPIO_NOMBRE
    else:
        api, modelo = cliente, modelo_activo("ollama")
    usar_herramientas = True
    filtro = _FiltroPensamiento()

    for _ in range(config.MAX_PASOS_HERRAMIENTAS + 1):
        parametros = {"model": modelo, "messages": mensajes, "stream": True, "temperature": 0.3}
        if usar_herramientas:
            parametros["tools"] = herramientas.DESCRIPCIONES
        if motor == "propio" and "groq.com" in config.MODELO_PROPIO_URL:
            parametros["extra_body"] = {"reasoning_format": "hidden"}  # Qwen3 en Groq: sin razonamiento visible
        try:
            flujo = api.chat.completions.create(**parametros)
        except Exception as e:
            if usar_herramientas and "tool" in str(e).lower() and "rate" not in str(e).lower():
                usar_herramientas = False
                continue
            raise

        llamadas, texto_turno = {}, ""
        for trozo in flujo:
            if not trozo.choices:
                continue
            delta = trozo.choices[0].delta
            if delta.content:
                texto_turno += delta.content
                visible = filtro.filtrar(delta.content)
                if visible:
                    yield {"tipo": "texto", "texto": visible}
            for tc in delta.tool_calls or []:
                idx = tc.index if tc.index is not None else len(llamadas)
                ll = llamadas.setdefault(idx, {"id": "", "nombre": "", "args": ""})
                if tc.id:
                    ll["id"] = tc.id
                if tc.function and tc.function.name:
                    ll["nombre"] += tc.function.name
                if tc.function and tc.function.arguments:
                    ll["args"] += tc.function.arguments

        if not llamadas:
            yield {"tipo": "fin", "modelo": modelo}
            return

        mensajes.append({
            "role": "assistant", "content": texto_turno or None,
            "tool_calls": [{"id": ll["id"] or f"llamada_{i}", "type": "function",
                            "function": {"name": ll["nombre"], "arguments": ll["args"] or "{}"}}
                           for i, ll in sorted(llamadas.items())],
        })
        for i, ll in sorted(llamadas.items()):
            yield {"tipo": "herramienta", "nombre": ll["nombre"]}
            mensajes.append({"role": "tool", "tool_call_id": ll["id"] or f"llamada_{i}",
                             "content": _ejecutar(ll["nombre"], ll["args"])})

    yield {"tipo": "texto", "texto": "\n\n(Necesité demasiados pasos. ¿Puedes reformular la pregunta?)"}
    yield {"tipo": "fin", "modelo": modelo}


# =====================================================================
#  CLAUDE (Anthropic) como cerebro, por su API
# =====================================================================
_cliente_claude = None


def _claude():
    global _cliente_claude
    if _cliente_claude is None:
        import anthropic
        if not config.ANTHROPIC_API_KEY:
            raise RuntimeError("Falta ANTHROPIC_API_KEY en la configuración")
        _cliente_claude = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _cliente_claude


def _herramientas_claude() -> list[dict]:
    return [{"name": d["function"]["name"], "description": d["function"]["description"],
             "input_schema": d["function"]["parameters"]} for d in herramientas.DESCRIPCIONES]


def _responder_con_claude(sistema: str, mensajes: list[dict]):
    cliente = _claude()
    modelo = config.CLAUDE_MODELO
    mensajes = list(mensajes)
    for _ in range(config.MAX_PASOS_HERRAMIENTAS + 1):
        with cliente.messages.stream(model=modelo, max_tokens=config.MAX_TOKENS_RESPUESTA,
                                     system=sistema, messages=mensajes,
                                     tools=_herramientas_claude()) as flujo:
            for texto in flujo.text_stream:
                yield {"tipo": "texto", "texto": texto}
            final = flujo.get_final_message()

        usos = [b for b in final.content if b.type == "tool_use"]
        if final.stop_reason != "tool_use" or not usos:
            yield {"tipo": "fin", "modelo": modelo}
            return

        mensajes.append({"role": "assistant",
                         "content": [b.model_dump(exclude_none=True) for b in final.content]})
        resultados = []
        for uso in usos:
            yield {"tipo": "herramienta", "nombre": uso.name}
            resultados.append({"type": "tool_result", "tool_use_id": uso.id,
                               "content": _ejecutar(uso.name, json.dumps(uso.input))})
        mensajes.append({"role": "user", "content": resultados})

    yield {"tipo": "texto", "texto": "\n\n(Necesité demasiados pasos. ¿Puedes reformular la pregunta?)"}
    yield {"tipo": "fin", "modelo": modelo}


def responder_completo(historial: list[dict], modo: str, motor: str, fragmentos: list[dict] | None = None) -> dict:
    """Respuesta completa (sin streaming), para guardarla y compararla."""
    import time
    inicio = time.time()
    partes, modelo = [], modelo_activo(motor)
    for evento in responder_stream(historial, modo, motor=motor, fragmentos=fragmentos):
        if evento["tipo"] == "texto":
            partes.append(evento["texto"])
        elif evento["tipo"] == "fin":
            modelo = evento.get("modelo", modelo)
    return {"texto": "".join(partes).strip(), "modelo": modelo, "segundos": round(time.time() - inicio, 1)}
