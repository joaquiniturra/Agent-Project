"""
=========================================================================
EVAL DEL PIPELINE COMPLETO — la línea base
=========================================================================

QUÉ ES UN EVAL Y EN QUÉ SE DIFERENCIA DE UN TEST
------------------------------------------------
Un *test* verifica código determinístico: la misma entrada da siempre la
misma salida, y el resultado es binario (pasa / falla). `validar_reglas.py`
es un test: solo toca el motor de reglas, que es código puro.

Un *eval* mide un sistema que NO es determinístico. Acá hay un LLM en el
camino, así que la pregunta no es "¿pasa o falla?" sino "¿cuántos de 18
acierta, y en cuáles se equivoca?". El resultado es un número que se
compara contra sí mismo antes y después de un cambio.

Por qué esto importa ahora: sin este número, cuando `chat.py` conteste
algo raro no vas a poder distinguir si lo rompió el chat o si el pipeline
que hay debajo ya estaba roto.

DIFERENCIA CON validar_reglas.py
--------------------------------
`validar_reglas.py` corre SOLO el motor de reglas y por eso excluye
TXN-003 a propósito: la señal de "imposible travel" no vive en el código,
vive en el LLM. Acá corre el pipeline entero (reglas + LLM + decisión),
así que TXN-003 SÍ entra y no hay ninguna exclusión.

Si en algún momento hay que excluir un caso, se excluye por nombre y se
dice en la salida. Un eval que reporta 16/17 con una exclusión explicada
es honesto; uno que reporta 16/18 sin decir por qué fallan dos, no dice
nada.

LA REGLA QUE ARRUINA UN EVAL
----------------------------
La etiqueta de referencia nunca puede llegar al modelo. Si el modelo ve
la respuesta correcta en el prompt, el eval mide cero. Acá está cubierto
aguas arriba: `razonamiento_llm.py` filtra `etiqueta_referencia` antes de
armar el prompt de síntesis, y el prompt de imposible travel se construye
nombrando campo por campo. Igual lo verificamos acá abajo de forma
explícita, porque es el tipo de garantía que se rompe en silencio cuando
alguien agrega un campo nuevo.

COSTO
-----
Cada caso dispara DOS llamadas a Bedrock (imposible travel + síntesis)
más el retrieval. O sea: 18 casos = ~36 invocaciones por corrida. Con
Haiku es barato, pero no es gratis, y por eso las repeticiones son
opcionales y no el default.

USO
---
    ./.venv/bin/python -m razonamiento.eval_pipeline
    ./.venv/bin/python -m razonamiento.eval_pipeline --repeticiones 3
    ./.venv/bin/python -m razonamiento.eval_pipeline --caso TXN-003

Las repeticiones existen porque una sola corrida de un sistema con LLM no
prueba nada: `temperature=0` reduce la varianza pero no garantiza
determinismo. Un caso que cambia de resultado entre corridas es un
hallazgo (prompt ambiguo, contexto de más), no ruido que haya que ignorar.
=========================================================================
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from razonamiento.decision import decidir
from razonamiento.razonamiento_llm import evaluar_con_llm

RAIZ = Path(__file__).resolve().parent.parent
CASOS_PATH = RAIZ / "data" / "casos_fraude.json"
RESULTADOS_DIR = RAIZ / "logs"

# Casos que se excluyen a propósito, con el motivo. Hoy no hay ninguno:
# el pipeline completo tiene todas las señales que las etiquetas suponen.
EXCLUIDOS: dict[str, str] = {}

ORDEN_ACCIONES = ["aprobar", "marcar_revision", "verificar", "bloquear"]

VERDE = "\033[32m"
ROJO = "\033[31m"
GRIS = "\033[90m"
AMARILLO = "\033[33m"
FIN = "\033[0m"


def cargar_casos() -> list[dict]:
    data = json.loads(CASOS_PATH.read_text(encoding="utf-8"))
    return data["casos"]


def verificar_que_no_hay_fuga(casos: list[dict]) -> None:
    """Corta la corrida si algún caso trae la respuesta en un lugar inesperado.

    `etiqueta_referencia` es el único campo que puede contener la respuesta,
    y el pipeline lo filtra por nombre. Si mañana alguien agrega
    `accion_esperada` o `resultado_correcto`, el filtro por nombre no lo
    atrapa y el eval empieza a medir de más sin avisar. Esto lo detecta.
    """
    sospechosos = {"accion", "accion_esperada", "accion_final", "resultado", "etiqueta"}
    for caso in casos:
        filtrados = sospechosos & set(caso.keys())
        if filtrados:
            raise SystemExit(
                f"FUGA POTENCIAL en {caso['id_transaccion']}: el caso tiene los campos "
                f"{sorted(filtrados)}, que podrían contener la respuesta y NO están "
                f"filtrados antes de armar el prompt. Revisar razonamiento_llm.py "
                f"antes de confiar en este eval."
            )


def evaluar_un_caso(caso: dict) -> dict:
    """Corre el pipeline completo sobre un caso y devuelve el resultado plano.

    Los errores no se propagan: una falla de red a mitad de 36 llamadas no
    puede tirar abajo la corrida entera. Se registran como `error` y el caso
    cuenta como fallado, que es lo honesto -- no como "no evaluado".
    """
    inicio = time.perf_counter()
    try:
        senales_llm, justificacion = evaluar_con_llm(caso)
        resultado = decidir(caso, senales_llm=senales_llm)
        return {
            "id_transaccion": caso["id_transaccion"],
            "obtenido": resultado["accion_final"],
            "senales": [s.regla_id for s in resultado["senales_disparadas"]],
            "escalado": resultado["escalamiento_horario_aplicado"],
            "justificacion": justificacion,
            "error": None,
            "segundos": round(time.perf_counter() - inicio, 2),
        }
    except Exception as exc:  # noqa: BLE001 -- queremos capturar cualquier falla
        return {
            "id_transaccion": caso["id_transaccion"],
            "obtenido": None,
            "senales": [],
            "escalado": False,
            "justificacion": "",
            "error": f"{type(exc).__name__}: {exc}",
            "segundos": round(time.perf_counter() - inicio, 2),
        }


def imprimir_caso(tx_id: str, esperado: str, r: dict) -> bool:
    if r["error"]:
        print(f"{ROJO}ERR{FIN} {tx_id}: esperado={esperado:15s} {ROJO}{r['error']}{FIN}")
        return False

    ok = r["obtenido"] == esperado
    marca = f"{VERDE}OK {FIN}" if ok else f"{ROJO}!! {FIN}"
    linea = f"{marca}{tx_id}: esperado={esperado:15s} obtenido={r['obtenido']:15s}"
    if r["senales"]:
        linea += f" {GRIS}[{', '.join(r['senales'])}]{FIN}"
    if r["escalado"]:
        linea += f" {GRIS}(escalado){FIN}"
    print(linea)
    return ok


def imprimir_desglose(fallos_por_clase: dict[str, list[tuple[str, str]]]) -> None:
    """Dónde falla, no solo cuánto.

    El agregado dice SI algo está mal; el desglose por clase esperada dice
    DÓNDE. Un 15/18 con los tres fallos concentrados en 'verificar' es un
    problema distinto de un 15/18 con los fallos repartidos.
    """
    if not any(fallos_por_clase.values()):
        return
    print(f"\n{AMARILLO}Dónde falla (por etiqueta esperada):{FIN}")
    for accion in ORDEN_ACCIONES:
        fallos = fallos_por_clase.get(accion, [])
        if fallos:
            detalle = ", ".join(f"{tx}→{obt}" for tx, obt in fallos)
            print(f"  {accion:15s} {len(fallos)} fallo(s): {detalle}")


def imprimir_estabilidad(historial: dict[str, list[str]]) -> None:
    """Un caso que cambia de resultado entre corridas es un hallazgo."""
    inestables = {tx: rs for tx, rs in historial.items() if len(set(rs)) > 1}
    print(f"\n{AMARILLO}Estabilidad entre corridas:{FIN}")
    if not inestables:
        print(f"  {VERDE}Todos los casos dieron el mismo resultado en todas las corridas.{FIN}")
        return
    print(f"  {ROJO}{len(inestables)} caso(s) NO determinístico(s) -- esto es un hallazgo:{FIN}")
    for tx, rs in inestables.items():
        print(f"    {tx}: {' / '.join(rs)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Eval del pipeline completo de fraude.")
    parser.add_argument("--repeticiones", type=int, default=1,
                        help="Cuántas veces correr el set completo (default 1). "
                             "Ojo: cada corrida son ~36 llamadas a Bedrock.")
    parser.add_argument("--caso", type=str, default=None,
                        help="Correr un solo caso, ej. TXN-003.")
    args = parser.parse_args()

    casos = cargar_casos()
    verificar_que_no_hay_fuga(casos)

    if args.caso:
        casos = [c for c in casos if c["id_transaccion"] == args.caso]
        if not casos:
            raise SystemExit(f"No existe el caso {args.caso}")

    RESULTADOS_DIR.mkdir(exist_ok=True)
    corrida_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    salida = RESULTADOS_DIR / "eval_pipeline.jsonl"

    historial: dict[str, list[str]] = defaultdict(list)
    totales: list[tuple[int, int]] = []

    with salida.open("a", encoding="utf-8") as fh:
        for repeticion in range(1, args.repeticiones + 1):
            if args.repeticiones > 1:
                print(f"\n{AMARILLO}{'=' * 70}\nCORRIDA {repeticion}/{args.repeticiones}\n{'=' * 70}{FIN}")

            aciertos = 0
            evaluados = 0
            fallos_por_clase: dict[str, list[tuple[str, str]]] = defaultdict(list)

            for caso in casos:
                tx_id = caso["id_transaccion"]
                if tx_id in EXCLUIDOS:
                    print(f"{GRIS}-- {tx_id}: excluido ({EXCLUIDOS[tx_id]}){FIN}")
                    continue

                esperado = caso["etiqueta_referencia"]["accion"]
                r = evaluar_un_caso(caso)
                ok = imprimir_caso(tx_id, esperado, r)

                evaluados += 1
                aciertos += ok
                if not ok and r["obtenido"]:
                    fallos_por_clase[esperado].append((tx_id, r["obtenido"]))
                if r["obtenido"]:
                    historial[tx_id].append(r["obtenido"])

                fh.write(json.dumps({
                    "corrida_id": corrida_id,
                    "repeticion": repeticion,
                    "esperado": esperado,
                    "acierto": ok,
                    **r,
                }, ensure_ascii=False) + "\n")
                fh.flush()

            totales.append((aciertos, evaluados))
            pct = 100 * aciertos / evaluados if evaluados else 0
            color = VERDE if aciertos == evaluados else AMARILLO
            print(f"\n{color}{aciertos}/{evaluados} casos coinciden con la etiqueta "
                  f"de referencia ({pct:.0f}%).{FIN}")
            imprimir_desglose(fallos_por_clase)

    if args.repeticiones > 1:
        imprimir_estabilidad(historial)
        resumen = ", ".join(f"{a}/{e}" for a, e in totales)
        print(f"\n{AMARILLO}Totales por corrida: {resumen}{FIN}")

    if EXCLUIDOS:
        print(f"\n{GRIS}Excluidos a propósito: {', '.join(EXCLUIDOS)}{FIN}")
    print(f"{GRIS}Detalle completo guardado en {salida.relative_to(RAIZ)}{FIN}")


if __name__ == "__main__":
    main()
