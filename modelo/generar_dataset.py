"""
ETAPA 2 — PASO A: CREAR DATOS DE ENTRENAMIENTO
==============================================
Genera preguntas y respuestas a partir de los textos de SUNAT ya indexados,
para reentrenar (fine-tuning) tu modelo.

Ejecuta (con Ollama abierto):
    python modelo/generar_dataset.py --cantidad 300

Resultado: modelo/dataset_tributario.jsonl

MODELO MAESTRO
Por defecto usa tu modelo local (Qwen3 en Ollama). Para mejores datos, usa un
modelo abierto más grande, configurándolo en el archivo .env:
    MAESTRO_URL=https://<servicio compatible con OpenAI>/v1
    MAESTRO_MODELO=<nombre del modelo, p. ej. un Qwen3 grande o DeepSeek-R1>
    MAESTRO_API_KEY=<tu clave de ese servicio>
o con las opciones --url, --modelo y --clave.

IMPORTANTE:
- La LICENCIA del modelo maestro debe permitir usar sus respuestas para
  entrenar otros modelos (Qwen3: Apache 2.0; DeepSeek-R1: MIT). Revisa también
  los términos del servicio en la nube que lo ejecute.
- Claude NO puede ser el maestro: los términos de Anthropic prohíben usar sus
  respuestas para entrenar otros modelos sin permiso escrito. Este script lo bloquea.
- Un contador debe REVISAR el archivo antes de entrenar. Datos malos = modelo malo.
"""
import argparse
import json
import random
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "backend"))

from openai import OpenAI  # noqa: E402

import config  # noqa: E402
from buscador import Buscador  # noqa: E402

INSTRUCCION = """A partir del TEXTO de SUNAT de abajo, crea {n} pares de pregunta y respuesta
que haría un contribuyente peruano común. Reglas:
- La respuesta debe salir SOLO del texto. No agregues datos que no estén ahí.
- Respuestas claras, en español sencillo, de 2 a 6 oraciones.
- Si el texto no sirve para preguntas útiles (menús, avisos), devuelve [].
Devuelve SOLO JSON válido: [{{"pregunta": "...", "respuesta": "..."}}]

TEXTO ({titulo}):
{texto}"""

SISTEMA = ("Eres TributIA, un asistente especializado en el sistema tributario del Perú. "
           "Respondes en español claro, citas la fuente y no inventas datos.")


def es_modelo_prohibido(url: str, modelo: str) -> bool:
    """Bloquea maestros cuyos términos prohíben entrenar otros modelos (Claude)."""
    texto = f"{url} {modelo}".lower()
    return any(marca in texto for marca in ("anthropic", "claude"))


def extraer_json(texto: str):
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.S)
    m = re.search(r"\[.*\]", texto, flags=re.S)
    if not m:
        return []
    try:
        datos = json.loads(m.group(0))
        return [d for d in datos if isinstance(d, dict) and d.get("pregunta") and d.get("respuesta")]
    except json.JSONDecodeError:
        return []


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cantidad", type=int, default=200, help="fragmentos a usar")
    p.add_argument("--por-fragmento", type=int, default=2)
    p.add_argument("--modelo", default=config.MAESTRO_MODELO)
    p.add_argument("--url", default=config.MAESTRO_URL)
    p.add_argument("--clave", default=config.MAESTRO_API_KEY)
    args = p.parse_args()

    if es_modelo_prohibido(args.url, args.modelo):
        sys.exit(
            "Este maestro no está permitido: los términos de Anthropic prohíben usar las\n"
            "respuestas de Claude para entrenar otros modelos sin su permiso escrito.\n"
            "Usa un modelo abierto cuya licencia lo permita (Qwen3, DeepSeek-R1)."
        )
    print(f"Modelo maestro: {args.modelo}  ({args.url})")

    buscador = Buscador.cargar(config.ARCHIVO_INDICE)
    if not buscador.fragmentos:
        sys.exit("No hay índice. Ejecuta antes paso1_recolectar.py y paso2_indexar.py")

    cliente = OpenAI(base_url=args.url, api_key=args.clave)
    elegidos = random.sample(buscador.fragmentos, min(args.cantidad, len(buscador.fragmentos)))
    salida = Path(__file__).parent / "dataset_tributario.jsonl"
    total = 0
    with open(salida, "w", encoding="utf-8") as f:
        for i, frag in enumerate(elegidos, 1):
            try:
                r = cliente.chat.completions.create(
                    model=args.modelo, temperature=0.4,
                    messages=[{"role": "user", "content": INSTRUCCION.format(
                        n=args.por_fragmento, titulo=frag["titulo"], texto=frag["texto"])}],
                )
                pares = extraer_json(r.choices[0].message.content or "")
            except Exception as e:
                print(f"  [{i}] error: {e}")
                continue
            for par in pares:
                ejemplo = {
                    "messages": [
                        {"role": "system", "content": SISTEMA},
                        {"role": "user", "content": par["pregunta"].strip()},
                        {"role": "assistant",
                         "content": par["respuesta"].strip() + f"\n\nFuente: {frag['url']}"},
                    ],
                    "fuente": frag["url"],
                    "maestro": args.modelo,
                    "revisado": False,
                }
                f.write(json.dumps(ejemplo, ensure_ascii=False) + "\n")
                total += 1
            print(f"  [{i}/{len(elegidos)}] {len(pares)} ejemplos · total {total}")

    print(f"\nListo: {total} ejemplos en {salida}")
    print("Pide a un contador que los revise y luego súbelos a Google Colab (entrenar_en_colab.ipynb).")


if __name__ == "__main__":
    main()
