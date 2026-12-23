"""
COMPARACIÓN CLAUDE vs. MODELO PROPIO
====================================
Cada consulta de un usuario queda guardada con dos respuestas:
  - la de Claude (la que ve el usuario), y
  - la del modelo propio (Qwen3 hoy; "tributia" reentrenado mañana).

Los especialistas las evalúan "a ciegas": ven Respuesta A y Respuesta B
sin saber cuál es cuál. Así se mide, versión por versión, si el modelo
propio mejora y cuánto le falta para alcanzar a Claude.

REGLA: las respuestas de Claude NUNCA se exportan para entrenar.
Los términos de Anthropic lo prohíben sin permiso escrito.
"""
import json
import random
import secrets

import db

CALIFICACIONES = ("correcta", "parcial", "incorrecta")
PREFERENCIAS = ("a", "b", "empate")


def guardar_consulta(usuario_id, pregunta, historial, modo, fuentes) -> int:
    return db.ejecutar(
        "INSERT INTO consultas (usuario_id, pregunta, historial, modo, fuentes, creado) "
        "VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
        (usuario_id, pregunta, json.dumps(historial[-8:], ensure_ascii=False), modo,
         json.dumps(fuentes, ensure_ascii=False), db.ahora()))


def guardar_respuesta(consulta_id, motor, modelo, version, texto, estado="ok", detalle="", segundos=0.0) -> int:
    return db.ejecutar(
        "INSERT INTO respuestas (clave, consulta_id, motor, modelo, version, texto, estado, detalle_error, "
        "segundos, creado) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (secrets.token_hex(8), consulta_id, motor, modelo, version, texto, estado, detalle[:500], segundos,
         db.ahora()))


# ---------- cola de evaluación ----------
def _pares_completos_sql() -> str:
    return ("FROM consultas c "
            "JOIN respuestas rc ON rc.consulta_id = c.id AND rc.motor = 'claude' AND rc.estado = 'ok' "
            "JOIN respuestas rp ON rp.consulta_id = c.id AND rp.motor = 'propio' AND rp.estado = 'ok' ")


def pendientes(especialista_id: int, limite: int = 50) -> list[dict]:
    """Consultas con ambas respuestas que este especialista aún no evaluó."""
    return db.todos(
        "SELECT c.id, c.pregunta, c.modo, c.creado " + _pares_completos_sql() +
        "WHERE NOT EXISTS (SELECT 1 FROM evaluaciones e WHERE e.consulta_id = c.id AND e.especialista_id = ?) "
        "ORDER BY c.creado DESC LIMIT ?", (especialista_id, limite))


def par_a_ciegas(consulta_id: int) -> dict | None:
    """Devuelve la consulta con sus dos respuestas en orden al azar, sin decir cuál es cuál."""
    c = db.uno("SELECT id, pregunta, modo, fuentes, historial, creado FROM consultas WHERE id = ?", (consulta_id,))
    if not c:
        return None
    resp = db.todos("SELECT clave, motor, texto FROM respuestas WHERE consulta_id = ? AND estado = 'ok' "
                    "AND motor IN ('claude', 'propio')", (consulta_id,))
    por_motor = {r["motor"]: r for r in resp}
    if set(por_motor) != {"claude", "propio"}:
        return None
    orden = ["claude", "propio"]
    random.shuffle(orden)
    historial = json.loads(c["historial"] or "[]")
    return {"id": c["id"], "pregunta": c["pregunta"], "modo": c["modo"], "creado": c["creado"],
            "contexto": [m for m in historial[:-1] if m.get("content")][-4:],
            "fuentes": json.loads(c["fuentes"] or "[]"),
            "a": {"clave": por_motor[orden[0]]["clave"], "texto": por_motor[orden[0]]["texto"]},
            "b": {"clave": por_motor[orden[1]]["clave"], "texto": por_motor[orden[1]]["texto"]}}


def guardar_evaluacion(consulta_id, especialista_id, clave_a, clave_b, calif_a, calif_b, cita_a, cita_b,
                       preferida, nota, correccion) -> dict:
    if calif_a not in CALIFICACIONES or calif_b not in CALIFICACIONES or preferida not in PREFERENCIAS:
        raise ValueError("Calificación no válida.")
    filas = {r["clave"]: r for r in db.todos(
        "SELECT clave, motor, version FROM respuestas WHERE consulta_id = ?", (consulta_id,))}
    if clave_a not in filas or clave_b not in filas or filas[clave_a]["motor"] == filas[clave_b]["motor"]:
        raise ValueError("Las respuestas no corresponden a esta consulta.")
    motor_a, motor_b = filas[clave_a]["motor"], filas[clave_b]["motor"]
    calif = {motor_a: calif_a, motor_b: calif_b}
    cita = {motor_a: 1 if cita_a else 0, motor_b: 1 if cita_b else 0}
    pref = {"a": motor_a, "b": motor_b, "empate": "empate"}[preferida]
    version = filas[clave_a]["version"] if motor_a == "propio" else filas[clave_b]["version"]
    if db.uno("SELECT id FROM evaluaciones WHERE consulta_id = ? AND especialista_id = ?",
              (consulta_id, especialista_id)):
        raise ValueError("Ya evaluaste esta consulta.")
    db.ejecutar(
        "INSERT INTO evaluaciones (consulta_id, especialista_id, calif_claude, calif_propio, cita_claude, "
        "cita_propio, preferida, version_propio, nota, correccion, creado) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (consulta_id, especialista_id, calif["claude"], calif["propio"], cita["claude"], cita["propio"], pref,
         version, (nota or "").strip()[:2000], (correccion or "").strip()[:20000], db.ahora()))
    # Después de guardar se revela cuál era cuál
    return {"a": motor_a, "b": motor_b}


# ---------- tablero ----------
def _resumen(filas: list[dict], motor: str) -> dict:
    n = len(filas)
    if not n:
        return {"n": 0, "correcta": 0, "parcial": 0, "incorrecta": 0, "cita": 0, "puntaje": 0}
    cuenta = {k: sum(1 for f in filas if f[f"calif_{motor}"] == k) for k in CALIFICACIONES}
    puntos = (cuenta["correcta"] * 1 + cuenta["parcial"] * 0.5) / n
    return {"n": n, **{k: round(100 * v / n) for k, v in cuenta.items()},
            "cita": round(100 * sum(f[f"cita_{motor}"] for f in filas) / n),
            "puntaje": round(100 * puntos)}


def tablero() -> dict:
    filas = db.todos("SELECT calif_claude, calif_propio, cita_claude, cita_propio, preferida, version_propio, "
                     "creado FROM evaluaciones ORDER BY creado")
    versiones = []
    for v in dict.fromkeys(f["version_propio"] for f in filas):
        grupo = [f for f in filas if f["version_propio"] == v]
        n = len(grupo)
        versiones.append({
            "version": v or "(sin versión)", "evaluaciones": n,
            "desde": grupo[0]["creado"][:10], "hasta": grupo[-1]["creado"][:10],
            "propio": _resumen(grupo, "propio"), "claude": _resumen(grupo, "claude"),
            "preferido_propio": round(100 * sum(1 for f in grupo if f["preferida"] == "propio") / n),
            "empates": round(100 * sum(1 for f in grupo if f["preferida"] == "empate") / n),
            "brecha": _resumen(grupo, "claude")["puntaje"] - _resumen(grupo, "propio")["puntaje"],
        })
    totales = db.uno("SELECT (SELECT COUNT(*) FROM consultas) AS consultas, "
                     "(SELECT COUNT(*) FROM respuestas WHERE motor = 'propio' AND estado = 'ok') AS con_propio, "
                     "(SELECT COUNT(*) FROM respuestas WHERE motor = 'propio' AND estado = 'error') AS errores_propio, "
                     "(SELECT COUNT(*) FROM evaluaciones) AS evaluaciones, "
                     "(SELECT COUNT(*) FROM fuentes WHERE estado = 'publicada') AS fuentes")
    por_especialista = db.todos(
        "SELECT COALESCE(u.nombre, u.correo, '(cuenta eliminada)') AS nombre, COUNT(*) AS n FROM evaluaciones e "
        "LEFT JOIN usuarios u ON u.id = e.especialista_id GROUP BY u.nombre, u.correo ORDER BY n DESC")
    return {"versiones": versiones, "totales": totales, "por_especialista": por_especialista}


# ---------- exportación para reentrenar ----------
def ejemplos_para_entrenar() -> list[dict]:
    """Solo ejemplos que NO vienen de Claude:
      1) la corrección escrita por el especialista, o
      2) la respuesta del modelo propio calificada como correcta.
    """
    filas = db.todos(
        "SELECT c.pregunta, c.modo, e.correccion, e.calif_propio, rp.texto AS texto_propio, e.version_propio "
        "FROM evaluaciones e JOIN consultas c ON c.id = e.consulta_id "
        "JOIN respuestas rp ON rp.consulta_id = c.id AND rp.motor = 'propio' AND rp.estado = 'ok' "
        "ORDER BY e.creado")
    salida, vistas = [], set()
    for f in filas:
        if f["correccion"].strip():
            texto, origen = f["correccion"].strip(), "correccion_especialista"
        elif f["calif_propio"] == "correcta":
            texto, origen = f["texto_propio"], "modelo_propio_validado"
        else:
            continue
        clave = (f["pregunta"], texto)
        if clave in vistas:
            continue
        vistas.add(clave)
        salida.append({"messages": [{"role": "user", "content": f["pregunta"]},
                                    {"role": "assistant", "content": texto}],
                       "modo": f["modo"], "origen": origen, "version_evaluada": f["version_propio"]})
    return salida
