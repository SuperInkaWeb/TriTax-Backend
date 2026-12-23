"""
BASE DE DATOS
=============
Guarda usuarios, sesiones, fuentes subidas por especialistas, consultas,
las dos respuestas (Claude y modelo propio) y las evaluaciones.

- En la nube: PostgreSQL de Neon o Supabase (variable DATABASE_URL).
- En tu computadora (sin DATABASE_URL): un archivo SQLite en datos/tributia.db.

Las consultas SQL se escriben con "?" y se adaptan solas a cada motor.
"""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import config

URL = config.DATABASE_URL
ES_POSTGRES = URL.startswith(("postgres://", "postgresql://"))
_bloqueo_sqlite = threading.Lock()


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conexion():
    if ES_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row
        # prepare_threshold=None: compatible con los "poolers" de Neon y Supabase
        con = psycopg.connect(URL, row_factory=dict_row, prepare_threshold=None, connect_timeout=15)
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()
    else:
        with _bloqueo_sqlite:
            config.CARPETA_DATOS.mkdir(exist_ok=True)
            con = sqlite3.connect(config.CARPETA_DATOS / "tributia.db")
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
            try:
                yield con
                con.commit()
            except Exception:
                con.rollback()
                raise
            finally:
                con.close()


def _sql(texto: str) -> str:
    return texto.replace("?", "%s") if ES_POSTGRES else texto


def _fila(f):
    if f is None:
        return None
    return dict(f)


def uno(sql: str, params=()) -> dict | None:
    with _conexion() as con:
        cur = con.execute(_sql(sql), params)
        return _fila(cur.fetchone())


def todos(sql: str, params=()) -> list[dict]:
    with _conexion() as con:
        cur = con.execute(_sql(sql), params)
        return [_fila(f) for f in cur.fetchall()]


def ejecutar(sql: str, params=()) -> int:
    """Ejecuta un INSERT/UPDATE/DELETE. Si la consulta termina en RETURNING id, devuelve ese id."""
    with _conexion() as con:
        cur = con.execute(_sql(sql), params)
        if "returning" in sql.lower():
            fila = cur.fetchone()
            return dict(fila)["id"] if fila else 0
        return cur.rowcount


# ---------------------------------------------------------------------------
#  Tablas
# ---------------------------------------------------------------------------
def _esquema() -> list[str]:
    ident = "BIGSERIAL PRIMARY KEY" if ES_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    binario = "BYTEA" if ES_POSTGRES else "BLOB"
    entero = "BIGINT" if ES_POSTGRES else "INTEGER"
    return [
        f"""CREATE TABLE IF NOT EXISTS usuarios (
            id {ident},
            correo TEXT NOT NULL UNIQUE,
            nombre TEXT NOT NULL DEFAULT '',
            rol TEXT NOT NULL DEFAULT 'usuario',
            clave_hash TEXT NOT NULL DEFAULT '',
            activo INTEGER NOT NULL DEFAULT 1,
            token_activacion TEXT,
            token_expira TEXT,
            creado TEXT NOT NULL,
            ultimo_acceso TEXT)""",
        f"""CREATE TABLE IF NOT EXISTS sesiones (
            token TEXT PRIMARY KEY,
            usuario_id {entero} NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
            expira TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS fuentes (
            id {ident},
            origen TEXT NOT NULL,
            url TEXT NOT NULL DEFAULT '',
            titulo TEXT NOT NULL,
            tipo_fuente TEXT NOT NULL,
            fecha_norma TEXT NOT NULL DEFAULT '',
            nombre_archivo TEXT NOT NULL DEFAULT '',
            mime TEXT NOT NULL DEFAULT '',
            contenido {binario},
            texto TEXT NOT NULL,
            fragmentos INTEGER NOT NULL DEFAULT 0,
            estado TEXT NOT NULL DEFAULT 'publicada',
            nota TEXT NOT NULL DEFAULT '',
            subido_por {entero} REFERENCES usuarios(id) ON DELETE SET NULL,
            creado TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS consultas (
            id {ident},
            usuario_id {entero} REFERENCES usuarios(id) ON DELETE SET NULL,
            pregunta TEXT NOT NULL,
            historial TEXT NOT NULL DEFAULT '[]',
            modo TEXT NOT NULL,
            fuentes TEXT NOT NULL DEFAULT '[]',
            creado TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS respuestas (
            id {ident},
            clave TEXT NOT NULL UNIQUE,
            consulta_id {entero} NOT NULL REFERENCES consultas(id) ON DELETE CASCADE,
            motor TEXT NOT NULL,
            modelo TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '',
            texto TEXT NOT NULL DEFAULT '',
            estado TEXT NOT NULL DEFAULT 'ok',
            detalle_error TEXT NOT NULL DEFAULT '',
            segundos REAL NOT NULL DEFAULT 0,
            creado TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS evaluaciones (
            id {ident},
            consulta_id {entero} NOT NULL REFERENCES consultas(id) ON DELETE CASCADE,
            especialista_id {entero} REFERENCES usuarios(id) ON DELETE SET NULL,
            calif_claude TEXT NOT NULL,
            calif_propio TEXT NOT NULL,
            cita_claude INTEGER NOT NULL DEFAULT 0,
            cita_propio INTEGER NOT NULL DEFAULT 0,
            preferida TEXT NOT NULL,
            version_propio TEXT NOT NULL DEFAULT '',
            nota TEXT NOT NULL DEFAULT '',
            correccion TEXT NOT NULL DEFAULT '',
            creado TEXT NOT NULL,
            UNIQUE (consulta_id, especialista_id))""",
        f"""CREATE TABLE IF NOT EXISTS reportes (
            id {ident},
            usuario_id {entero} REFERENCES usuarios(id) ON DELETE SET NULL,
            pregunta TEXT NOT NULL,
            respuesta TEXT NOT NULL,
            comentario TEXT NOT NULL DEFAULT '',
            modo TEXT NOT NULL DEFAULT '',
            creado TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS idx_respuestas_consulta ON respuestas (consulta_id)",
        "CREATE INDEX IF NOT EXISTS idx_evaluaciones_consulta ON evaluaciones (consulta_id)",
        "CREATE INDEX IF NOT EXISTS idx_sesiones_usuario ON sesiones (usuario_id)",
    ]


def crear_tablas():
    with _conexion() as con:
        for sentencia in _esquema():
            con.execute(sentencia)


def proveedor() -> str:
    """Nombre del proveedor de la base de datos, para informarlo en la política de privacidad."""
    if "neon.tech" in URL:
        return "Neon"
    if "supabase" in URL:
        return "Supabase"
    return "PostgreSQL" if ES_POSTGRES else ""


def descripcion() -> str:
    return f"PostgreSQL ({proveedor()})" if ES_POSTGRES else "SQLite local (datos/tributia.db)"
