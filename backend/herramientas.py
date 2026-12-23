"""
HERRAMIENTAS DEL AGENTE TRIBUTARIO
==================================
Funciones exactas que el modelo puede usar en vez de "calcular de memoria".
Para agregar una: escribe la función, su descripción en DESCRIPCIONES y
regístrala en FUNCIONES.
"""
import ast
import math
import operator

import config

_buscador = None  # lo asigna agente.py


def _formato_soles(x: float) -> str:
    return f"S/ {x:,.2f}"


# ---------- Calculadora segura ----------
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _evaluar(n):
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        a, b = _evaluar(n.left), _evaluar(n.right)
        if isinstance(n.op, ast.Pow) and abs(b) > 100:
            raise ValueError("exponente muy grande")
        return _OPS[type(n.op)](a, b)
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_evaluar(n.operand))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in {"round", "abs", "min", "max"}:
        return {"round": round, "abs": abs, "min": min, "max": max}[n.func.id](*[_evaluar(a) for a in n.args])
    raise ValueError("expresión no permitida")


def calculadora(expresion: str) -> str:
    try:
        limpia = expresion.replace("^", "**").replace("%", "/100")
        return f"{expresion} = {round(_evaluar(ast.parse(limpia, mode='eval').body), 4)}"
    except Exception as e:
        return f"No pude calcular '{expresion}': {e}"


# ---------- IGV ----------
def calcular_igv(monto: float, monto_incluye_igv: bool = False) -> str:
    t = config.TASA_IGV
    monto = float(monto)
    if monto_incluye_igv:
        base = monto / (1 + t)
        igv = monto - base
        total = monto
    else:
        base = monto
        igv = monto * t
        total = monto + igv
    return (f"Tasa IGV usada: {t*100:.0f}% (16% IGV + 2% IPM). Valor de venta: {_formato_soles(base)}; "
            f"IGV: {_formato_soles(igv)}; Precio de venta total: {_formato_soles(total)}.")


# ---------- UIT ----------
def valor_uit(cantidad_uit: float = 1) -> str:
    cantidad_uit = float(cantidad_uit)
    return (f"UIT {config.UIT_ANIO}: {_formato_soles(config.UIT_VALOR)} ({config.UIT_NORMA}). "
            f"{cantidad_uit:g} UIT = {_formato_soles(config.UIT_VALOR * cantidad_uit)}.")


# ---------- Búsqueda adicional ----------
def buscar_sunat(consulta: str) -> str:
    if not _buscador or not _buscador.fragmentos:
        return "El índice de documentos está vacío."
    res = _buscador.buscar(consulta, k=3)
    if not res:
        return "No se encontró información sobre eso en los documentos de SUNAT recolectados."
    return "\n\n".join(f"[{r['titulo']}]({r['url']})\n{r['texto'][:1200]}" for r in res)


DESCRIPCIONES = [
    {"type": "function", "function": {
        "name": "calcular_igv",
        "description": "Calcula el IGV exacto de un monto en soles. Úsala siempre que pidan IGV o precio con/sin IGV.",
        "parameters": {"type": "object", "properties": {
            "monto": {"type": "number", "description": "Monto en soles"},
            "monto_incluye_igv": {"type": "boolean", "description": "true si el monto ya incluye IGV"},
        }, "required": ["monto"]}}},
    {"type": "function", "function": {
        "name": "valor_uit",
        "description": "Devuelve el valor oficial de la UIT vigente y convierte una cantidad de UIT a soles.",
        "parameters": {"type": "object", "properties": {
            "cantidad_uit": {"type": "number", "description": "Cuántas UIT convertir (por defecto 1)"},
        }}}},
    {"type": "function", "function": {
        "name": "calculadora",
        "description": "Calcula operaciones matemáticas exactas, por ejemplo '5500*7' o '(1200-300)*0.08'.",
        "parameters": {"type": "object", "properties": {"expresion": {"type": "string"}},
                       "required": ["expresion"]}}},
    {"type": "function", "function": {
        "name": "buscar_sunat",
        "description": "Busca más información en los documentos públicos de SUNAT recolectados, con otras palabras clave.",
        "parameters": {"type": "object", "properties": {"consulta": {"type": "string"}},
                       "required": ["consulta"]}}},
]

FUNCIONES = {
    "calcular_igv": calcular_igv,
    "valor_uit": valor_uit,
    "calculadora": calculadora,
    "buscar_sunat": buscar_sunat,
}
