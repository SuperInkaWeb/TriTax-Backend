"""
CUENTAS, ROLES Y SESIONES
=========================
Roles:
  - administrador: crea cuentas, asigna roles, activa o desactiva usuarios.
  - especialista:  sube fuentes (enlaces y archivos) y evalúa respuestas.
  - usuario:       usa el chat.

Las contraseñas se guardan cifradas (scrypt), nunca en texto plano.
Las cuentas nuevas se crean con un enlace de activación: la persona
elige su propia contraseña.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

import db

ROLES = ("administrador", "especialista", "usuario")
DIAS_SESION = 14
HORAS_ENLACE = 72
_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ErrorCuenta(ValueError):
    pass


def _ahora():
    return datetime.now(timezone.utc)


def _iso(fecha: datetime) -> str:
    return fecha.isoformat(timespec="seconds")


def _vencido(iso: str | None) -> bool:
    if not iso:
        return True
    try:
        return datetime.fromisoformat(iso) < _ahora()
    except ValueError:
        return True


# ---------- contraseñas ----------
def cifrar_clave(clave: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(clave.encode(), salt=sal, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${sal.hex()}${h.hex()}"


def verificar_clave(clave: str, guardada: str) -> bool:
    try:
        _, sal, h = guardada.split("$")
        calc = hashlib.scrypt(clave.encode(), salt=bytes.fromhex(sal), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def validar_clave_nueva(clave: str):
    if len(clave) < 10:
        raise ErrorCuenta("La contraseña debe tener al menos 10 caracteres.")
    if clave.isdigit() or clave.isalpha():
        raise ErrorCuenta("La contraseña debe combinar letras y números o símbolos.")


def normalizar_correo(correo: str) -> str:
    correo = (correo or "").strip().lower()
    if not _CORREO.match(correo) or len(correo) > 200:
        raise ErrorCuenta("El correo no es válido.")
    return correo


# ---------- usuarios ----------
def hay_usuarios() -> bool:
    return db.uno("SELECT COUNT(*) AS n FROM usuarios")["n"] > 0


def publico(u: dict) -> dict:
    return {"id": u["id"], "correo": u["correo"], "nombre": u["nombre"], "rol": u["rol"],
            "activo": bool(u["activo"]), "creado": u["creado"], "ultimo_acceso": u.get("ultimo_acceso"),
            "pendiente": not u["clave_hash"]}


def crear_primer_administrador(correo: str, nombre: str, clave: str) -> dict:
    if hay_usuarios():
        raise ErrorCuenta("El sistema ya tiene un administrador.")
    correo = normalizar_correo(correo)
    validar_clave_nueva(clave)
    uid = db.ejecutar("INSERT INTO usuarios (correo, nombre, rol, clave_hash, activo, creado) "
                      "VALUES (?, ?, 'administrador', ?, 1, ?) RETURNING id",
                      (correo, nombre.strip()[:120], cifrar_clave(clave), db.ahora()))
    return db.uno("SELECT * FROM usuarios WHERE id = ?", (uid,))


def invitar(correo: str, nombre: str, rol: str) -> tuple[dict, str]:
    """Crea la cuenta (sin contraseña) y devuelve el token del enlace de activación."""
    if rol not in ROLES:
        raise ErrorCuenta("Rol no válido.")
    correo = normalizar_correo(correo)
    if db.uno("SELECT id FROM usuarios WHERE correo = ?", (correo,)):
        raise ErrorCuenta("Ya existe una cuenta con ese correo.")
    token = secrets.token_urlsafe(32)
    uid = db.ejecutar("INSERT INTO usuarios (correo, nombre, rol, activo, token_activacion, token_expira, creado) "
                      "VALUES (?, ?, ?, 1, ?, ?, ?) RETURNING id",
                      (correo, nombre.strip()[:120], rol, _hash_token(token),
                       _iso(_ahora() + timedelta(hours=HORAS_ENLACE)), db.ahora()))
    return db.uno("SELECT * FROM usuarios WHERE id = ?", (uid,)), token


def nuevo_enlace(uid: int) -> str:
    """Genera otro enlace de activación (también sirve para restablecer la contraseña)."""
    token = secrets.token_urlsafe(32)
    db.ejecutar("UPDATE usuarios SET token_activacion = ?, token_expira = ? WHERE id = ?",
                (_hash_token(token), _iso(_ahora() + timedelta(hours=HORAS_ENLACE)), uid))
    return token


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def usuario_de_enlace(token: str) -> dict | None:
    if not token:
        return None
    u = db.uno("SELECT * FROM usuarios WHERE token_activacion = ?", (_hash_token(token),))
    if not u or _vencido(u["token_expira"]) or not u["activo"]:
        return None
    return u


def activar(token: str, clave: str) -> dict:
    u = usuario_de_enlace(token)
    if not u:
        raise ErrorCuenta("El enlace no es válido o ya venció. Pide uno nuevo al administrador.")
    validar_clave_nueva(clave)
    db.ejecutar("UPDATE usuarios SET clave_hash = ?, token_activacion = NULL, token_expira = NULL WHERE id = ?",
                (cifrar_clave(clave), u["id"]))
    db.ejecutar("DELETE FROM sesiones WHERE usuario_id = ?", (u["id"],))
    olvidar_sesiones()
    return db.uno("SELECT * FROM usuarios WHERE id = ?", (u["id"],))


def autenticar(correo: str, clave: str) -> dict | None:
    try:
        correo = normalizar_correo(correo)
    except ErrorCuenta:
        return None
    u = db.uno("SELECT * FROM usuarios WHERE correo = ?", (correo,))
    if not u or not u["activo"] or not u["clave_hash"]:
        verificar_clave(clave, cifrar_clave("relleno-para-igualar-tiempos"))
        return None
    return u if verificar_clave(clave, u["clave_hash"]) else None


def actualizar(uid: int, rol: str | None = None, activo: bool | None = None, nombre: str | None = None):
    olvidar_sesiones()
    if rol is not None:
        if rol not in ROLES:
            raise ErrorCuenta("Rol no válido.")
        db.ejecutar("UPDATE usuarios SET rol = ? WHERE id = ?", (rol, uid))
    if activo is not None:
        db.ejecutar("UPDATE usuarios SET activo = ? WHERE id = ?", (1 if activo else 0, uid))
        if not activo:
            db.ejecutar("DELETE FROM sesiones WHERE usuario_id = ?", (uid,))
    if nombre is not None:
        db.ejecutar("UPDATE usuarios SET nombre = ? WHERE id = ?", (nombre.strip()[:120], uid))


def administradores_activos() -> int:
    return db.uno("SELECT COUNT(*) AS n FROM usuarios WHERE rol = 'administrador' AND activo = 1")["n"]


def listar() -> list[dict]:
    return [publico(u) for u in db.todos("SELECT * FROM usuarios ORDER BY creado DESC")]


# ---------- sesiones ----------
def abrir_sesion(u: dict) -> str:
    token = secrets.token_urlsafe(32)
    db.ejecutar("INSERT INTO sesiones (token, usuario_id, expira) VALUES (?, ?, ?)",
                (_hash_token(token), u["id"], _iso(_ahora() + timedelta(days=DIAS_SESION))))
    db.ejecutar("UPDATE usuarios SET ultimo_acceso = ? WHERE id = ?", (db.ahora(), u["id"]))
    db.ejecutar("DELETE FROM sesiones WHERE expira < ?", (db.ahora(),))
    return token


_cache_sesiones: dict[str, tuple[float, dict]] = {}
_SEGUNDOS_CACHE = 30  # evita consultar la base de datos en cada archivo de la página


def olvidar_sesiones():
    _cache_sesiones.clear()


def usuario_de_sesion(token: str | None) -> dict | None:
    if not token:
        return None
    import time
    guardado = _cache_sesiones.get(token)
    if guardado and time.time() - guardado[0] < _SEGUNDOS_CACHE:
        return guardado[1]
    fila = _usuario_de_sesion_bd(token)
    if fila:
        if len(_cache_sesiones) > 5000:
            _cache_sesiones.clear()
        _cache_sesiones[token] = (time.time(), fila)
    return fila


def _usuario_de_sesion_bd(token: str) -> dict | None:
    fila = db.uno("SELECT u.*, s.expira AS sesion_expira FROM sesiones s JOIN usuarios u ON u.id = s.usuario_id "
                  "WHERE s.token = ?", (_hash_token(token),))
    if not fila or _vencido(fila["sesion_expira"]) or not fila["activo"]:
        return None
    return fila


def cerrar_sesion(token: str | None):
    _cache_sesiones.pop(token or "", None)
    if token:
        db.ejecutar("DELETE FROM sesiones WHERE token = ?", (_hash_token(token),))
