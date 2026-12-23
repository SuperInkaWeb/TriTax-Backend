"""
BUSCADOR (la "memoria" del agente)
==================================
Divide los textos recolectados en fragmentos y los busca con BM25,
el mismo algoritmo clásico que usan muchos buscadores.
No necesita internet ni tarjeta gráfica.
"""
import json
import math
import re
import unicodedata
from collections import Counter

_STOP = set("""
a al algo algun alguna algunas alguno algunos ante antes como con contra cual cuales cuando de del
desde donde dos el ella ellas ellos en entre era es esa esas ese eso esos esta estas este esto estos
fue ha han hasta hay la las le les lo los mas me mi mientras muy nada ni no nos o otra otro para pero
poco por porque que quien se sea segun ser si sin sobre su sus tambien te tiene tienen todo todos
tu un una uno unos usted y ya yo cual cuanto cuanta debo puedo hacer hago tengo
""".split())


def normalizar(texto: str) -> list[str]:
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    palabras = re.findall(r"[a-zñ0-9]+", texto)
    salida = []
    for p in palabras:
        if p in _STOP or len(p) < 2:
            continue
        # raíz muy simple: quita plurales comunes
        if len(p) > 4 and p.endswith("es"):
            p = p[:-2]
        elif len(p) > 3 and p.endswith("s"):
            p = p[:-1]
        salida.append(p)
    return salida


def fragmentar(texto: str, tam: int = 1200, solape: int = 200) -> list[str]:
    """Corta el texto en trozos de ~tam caracteres respetando párrafos."""
    parrafos = [p.strip() for p in re.split(r"\n\s*\n|\n(?=## )", texto) if p.strip()]
    trozos, actual = [], ""
    for p in parrafos:
        if len(actual) + len(p) + 1 <= tam:
            actual = f"{actual}\n{p}".strip()
            continue
        if actual:
            trozos.append(actual)
        while len(p) > tam:  # párrafo gigante
            trozos.append(p[:tam])
            p = p[tam - solape:]
        actual = (actual[-solape:] + "\n" + p).strip() if actual and solape else p
    if actual:
        trozos.append(actual)
    return [t for t in trozos if len(t) > 80]


class Buscador:
    def __init__(self, fragmentos: list[dict], k1: float = 1.5, b: float = 0.75):
        self.fragmentos = fragmentos
        self.k1, self.b = k1, b
        self.tf = [Counter(normalizar(f["titulo"] + " " + f["texto"])) for f in fragmentos]
        self.largos = [sum(c.values()) for c in self.tf]
        self.promedio = (sum(self.largos) / len(self.largos)) if self.largos else 1
        df = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(fragmentos)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def buscar(self, consulta: str, k: int = 5) -> list[dict]:
        terminos = normalizar(consulta)
        if not terminos:
            return []
        puntajes = []
        for i, tf in enumerate(self.tf):
            s = 0.0
            for t in terminos:
                f = tf.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * self.largos[i] / self.promedio))
            if s > 0:
                puntajes.append((s, i))
        puntajes.sort(reverse=True)
        resultados, urls_vistas = [], Counter()
        for s, i in puntajes:
            frag = self.fragmentos[i]
            if urls_vistas[frag["url"]] >= 2:  # máximo 2 fragmentos por página
                continue
            urls_vistas[frag["url"]] += 1
            resultados.append({**frag, "puntaje": round(s, 2)})
            if len(resultados) >= k:
                break
        return resultados

    # ---- guardar / cargar ----
    def guardar(self, ruta):
        ruta.write_text(json.dumps({"fragmentos": self.fragmentos}, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def cargar(cls, ruta) -> "Buscador":
        if not ruta.exists():
            return cls([])
        return cls(json.loads(ruta.read_text(encoding="utf-8"))["fragmentos"])
