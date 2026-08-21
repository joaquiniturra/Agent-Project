"""
=========================================================================
batch.py — el mismo agente, pero SIN NADIE MIRANDO
=========================================================================

`chat_strands.py` es interactivo: vos escribís, el agente contesta, vos
juzgás si la respuesta sirve. Este archivo saca al humano del medio:
procesa todos los casos del dataset de una, y **persiste el veredicto**.

Ese cambio parece chico y no lo es. Un chat interactivo tiene un humano
como red de seguridad — si el agente dice algo raro, vos lo ves. Un job
desatendido no tiene esa red: lo único que queda de la corrida es lo que
el código haya escrito en disco.

EN QUÉ SE DIFERENCIA DE eval_pipeline.py
----------------------------------------
Los dos recorren los 18 casos sin humano, pero no son lo mismo:

                    eval_pipeline.py         batch.py
  Para qué          medir contra etiquetas   producir el veredicto
  Qué invoca        el PIPELINE directo      el AGENTE (Strands + tools)
  El resultado      se tira, queda el N/M    se persiste y se usa
  Ve la etiqueta    sí (para comparar)       NO

El eval mide la capa de abajo (reglas + LLM + decisión). Batch corre el
agente completo, que es la capa que de verdad se despliega. Pueden
discrepar: el agente podría no llamar la herramienta, llamarla con el ID
equivocado, o reportar una acción distinta de la que devolvió la tool.
Nada de eso lo detecta el eval, porque el eval no pasa por el agente.

LOS TRES PROBLEMAS QUE SOLO APARECEN EN BATCH
---------------------------------------------

1) UN AGENTE POR CASO, NO UNO COMPARTIDO.
   El `Agent` de Strands guarda el historial adentro (`agent.messages`).
   Si reusáramos el mismo para los 18, el caso 12 razonaría viendo los 11
   anteriores: contaminación cruzada, contexto que crece sin techo, y
   costo que sube caso a caso. Se construye uno nuevo por caso y se tira.

2) IDEMPOTENCIA: correrlo dos veces no debe rehacer lo ya hecho.
   Si truena en el caso 12, no querés pagar de nuevo los 11 primeros. Al
   arrancar se lee lo ya persistido y se saltan los casos con estado "ok".
   `--reprocesar` fuerza todo de nuevo.

3) UN ERROR NO PUEDE MATAR LA CORRIDA.
   Si un caso explota, se registra con estado "error" y se sigue. 17 de 18
   procesados y uno anotado es infinitamente mejor que un traceback en el
   caso 3 y quince casos que nunca se intentaron.

DE DÓNDE SALE EL VEREDICTO QUE SE GUARDA
----------------------------------------
Del **resultado de la herramienta**, no del texto del modelo. Es la misma
regla de siempre (la acción la decide código), pero acá se vuelve crítica:
en el chat vos leías el recuadro que imprimía `_render_accion`; acá no hay
nadie leyendo, así que si guardáramos lo que el modelo *dice*, estaríamos
persistiendo una paráfrasis.

Por eso las tools se construyen por caso, con una lista donde depositan lo
que devolvieron. Si esa lista queda vacía, el agente contestó sin usar la
herramienta: eso es un fallo, y se registra como tal.

QUÉ MÁS SE GUARDA Y POR QUÉ
---------------------------
  - `prompt_sha`: hash del system prompt. Dentro de seis meses, para
    reconstruir por qué un caso salió como salió, no alcanza con saber el
    modelo: hay que saber con qué instrucciones corría.
  - `modelo`, `duracion_s`, `stop_reason`: lo mínimo para diagnosticar sin
    volver a correr.
  - `texto_coherente`: si la acción que devolvió la tool aparece en la
    respuesta del modelo. Detecta que el modelo suavice un "bloquear" a un
    "convendría revisar", que es justo lo que prohíbe la regla 3 del
    system prompt. Nadie lo iba a notar sin esto.

NOTA SOBRE PARALELISMO
----------------------
Se procesa en serie a propósito. Paralelizar es fácil y acá sería
prematuro: con 18 casos no compensa, y en serie los logs se leen en orden.
Cuando el volumen lo justifique, el cambio es acotado porque cada caso ya
es independiente (agente propio, sin estado compartido).

USO
---
    ./.venv/bin/python batch.py                  # solo lo pendiente
    ./.venv/bin/python batch.py --reprocesar     # todo de nuevo
    ./.venv/bin/python batch.py --caso TXN-008   # uno solo
=========================================================================
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from strands import Agent, tool
from strands.models import BedrockModel
from strands.types.agent import Limits

from agente import herramientas
from ingestion.store import AWS_REGION, BOTO_CONFIG, CHAT_MODEL_ID

# En un job desatendido el log es la única interfaz, así que se baja el
# ruido de las librerías para que lo que quede sea nuestro.
for _ruidoso in ("botocore", "boto3", "urllib3", "strands", "opentelemetry", "langchain_aws"):
    logging.getLogger(_ruidoso).setLevel(logging.WARNING)

RAIZ = Path(__file__).resolve().parent
CASOS_PATH = RAIZ / "data" / "casos_fraude.json"
SALIDA = RAIZ / "salidas" / "veredictos.jsonl"

MAX_VUELTAS = 8

# Versión de las instrucciones con las que corrió cada veredicto. Corto a
# 12 caracteres: alcanza para distinguir versiones, no es una firma.
PROMPT_SHA = hashlib.sha256(herramientas.SYSTEM_PROMPT.encode()).hexdigest()[:12]

GRIS, VERDE, ROJO, AMARILLO, NEGRITA, FIN = (
    "\033[90m", "\033[32m", "\033[31m", "\033[33m", "\033[1m", "\033[0m",
)


# =====================================================================
# TOOLS POR CASO — para poder capturar lo que devolvieron
# =====================================================================


def _construir_tools(deposito: list[dict], fallos: list[dict]):
    """Arma las tools de este caso, con dos listas donde depositan.

    En `chat_strands.py` el envoltorio imprimía el resultado en pantalla.
    Acá lo guarda en `deposito`. Es el mismo enganche con otro destino:
    cuando el loop es de un framework, el envoltorio de la tool es tu
    último punto de contacto con el dato crudo.

    `fallos` existe porque Strands atrapa las excepciones de las tools y se
    las entrega al modelo. O sea: el agente se entera del error, nosotros
    no. Sin esta lista, un fallo de herramienta llega al registro
    convertido en la frase que el modelo decidió escribir sobre él -- que
    en la práctica fue un diagnóstico inventado.
    """

    def _fallo(nombre: str, args: dict, exc: Exception) -> dict:
        detalle = f"{type(exc).__name__}: {exc}"
        fallos.append({"tool": nombre, "args": args, "error": detalle})
        return {
            "estado": "fallo",
            "error": detalle,
            "advertencia": (
                "Esta herramienta falló. No hay resultado. No inventes uno "
                "ni supongas la causa del fallo."
            ),
        }

    @tool(description=herramientas.DESC_CONSULTAR_POLITICA)
    def consultar_politica(pregunta: str, k: int = 4) -> dict:
        try:
            return herramientas.consultar_politica(pregunta, k)
        except Exception as exc:  # noqa: BLE001
            return _fallo("consultar_politica", {"pregunta": pregunta, "k": k}, exc)

    @tool(description=herramientas.DESC_EVALUAR_TRANSACCION)
    def evaluar_transaccion(id_transaccion: str) -> dict:
        try:
            resultado = herramientas.evaluar_transaccion(id_transaccion)
        except Exception as exc:  # noqa: BLE001
            return _fallo("evaluar_transaccion", {"id_transaccion": id_transaccion}, exc)
        deposito.append(resultado)
        return resultado

    return [consultar_politica, evaluar_transaccion]


def _construir_agente(deposito: list[dict], fallos: list[dict]) -> Agent:
    """Un agente nuevo, sin historial, para un solo caso.

    Sin `callback_handler`: no hay nadie mirando la pantalla. Lo que
    importa queda en el registro que escribe `_persistir`.
    """
    return Agent(
        model=BedrockModel(
            model_id=CHAT_MODEL_ID,
            region_name=AWS_REGION,
            temperature=0,
            boto_client_config=BOTO_CONFIG,
        ),
        tools=_construir_tools(deposito, fallos),
        system_prompt=herramientas.SYSTEM_PROMPT,
        callback_handler=None,
    )


# =====================================================================
# PERSISTENCIA
# =====================================================================


def _persistir(registro: dict) -> None:
    """Una línea JSON por veredicto, appendeada.

    JSONL y no un JSON grande: se escribe caso a caso, así que si el
    proceso muere en el 12 los 11 anteriores ya están en disco. Un array
    JSON habría que reescribirlo entero cada vez.
    """
    SALIDA.parent.mkdir(exist_ok=True)
    with SALIDA.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")


def _ya_procesados() -> set[str]:
    """IDs con un veredicto exitoso previo. Base de la idempotencia.

    OJO CON EL CRITERIO: no alcanza con "ya lo evalué". Un veredicto vale
    solo si se produjo con LAS MISMAS instrucciones y EL MISMO modelo. Si
    cambiaste el system prompt, los veredictos viejos son de otro sistema y
    hay que rehacerlos -- justo cuando más tentador es saltearlos, porque
    "ya están".

    Por eso la comparación es contra `PROMPT_SHA` y `CHAT_MODEL_ID`, y por
    eso el hash se guarda en cada registro. Sin eso, "ya procesado" es una
    afirmación sobre el pasado que se sigue usando como si fuera del
    presente.
    """
    if not SALIDA.exists():
        return set()
    hechos = set()
    for linea in SALIDA.read_text(encoding="utf-8").splitlines():
        if not linea.strip():
            continue
        try:
            reg = json.loads(linea)
        except json.JSONDecodeError:
            continue  # línea truncada por una corrida que murió escribiendo
        vigente = (
            reg.get("prompt_sha") == PROMPT_SHA
            and reg.get("modelo") == CHAT_MODEL_ID
        )
        if vigente and reg.get("estado") == "ok" and reg.get("id_transaccion"):
            hechos.add(reg["id_transaccion"])
    return hechos


# =====================================================================
# EL PROCESAMIENTO DE UN CASO
# =====================================================================

PEDIDO = (
    "Evaluá la transacción {tx} y reportá la acción recomendada "
    "junto con las señales que se dispararon."
)


def procesar_caso(tx_id: str, run_id: str) -> dict:
    """Corre el agente sobre un caso y devuelve el registro a persistir.

    No levanta excepciones: cualquier fallo vuelve como estado "error".
    En batch, una excepción que se propaga se lleva puesta la corrida
    entera; acá el fallo es un dato más del registro.
    """
    base = {
        "run_id": run_id,
        "id_transaccion": tx_id,
        "procesado_en": datetime.now(timezone.utc).isoformat(),
        "modelo": CHAT_MODEL_ID,
        "prompt_sha": PROMPT_SHA,
    }
    arranque = time.perf_counter()
    deposito: list[dict] = []
    fallos: list[dict] = []

    try:
        agente = _construir_agente(deposito, fallos)
        resultado = agente(PEDIDO.format(tx=tx_id), limits=Limits(turns=MAX_VUELTAS))
        texto = str(resultado)
        stop_reason = resultado.stop_reason
    except Exception as exc:  # noqa: BLE001
        return base | {
            "estado": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "fallos_de_tool": fallos,
            "duracion_s": round(time.perf_counter() - arranque, 2),
        }

    duracion = round(time.perf_counter() - arranque, 2)

    # El agente contestó, pero ¿usó la herramienta? Si no, contestó de
    # memoria: no hay veredicto que persistir, hay un fallo que registrar.
    if not deposito:
        # Dos causas muy distintas con el mismo síntoma: o la herramienta
        # falló, o el modelo ni la intentó. Se distinguen en el registro,
        # porque el arreglo de cada una es otro.
        motivo = (
            f"la herramienta falló: {fallos[-1]['error']}" if fallos
            else "el agente respondió sin llamar a evaluar_transaccion"
        )
        return base | {
            "estado": "sin_veredicto",
            "error": motivo,
            "fallos_de_tool": fallos,
            "respuesta_modelo": texto,
            "stop_reason": stop_reason,
            "duracion_s": duracion,
        }

    # Si llamó la tool más de una vez, vale el último: es el que el modelo
    # tenía delante cuando escribió su respuesta.
    veredicto = deposito[-1]
    accion = veredicto["accion_final"]

    return base | {
        "estado": "ok",
        "accion": accion,
        "senales": [s["regla_id"] for s in veredicto["senales_disparadas"]],
        "escalamiento_horario": veredicto["escalamiento_horario_aplicado"],
        "justificacion": veredicto["justificacion"],
        # ¿El modelo repitió la acción tal cual, como manda la regla 3 del
        # system prompt, o la parafraseó? Sin esto, una suavización pasa
        # inadvertida para siempre.
        "texto_coherente": accion.lower() in texto.lower(),
        "llamadas_a_tool": len(deposito),
        "fallos_de_tool": fallos,
        "respuesta_modelo": texto,
        "stop_reason": stop_reason,
        "duracion_s": duracion,
    }


# =====================================================================
# LA CORRIDA
# =====================================================================


def cargar_ids() -> list[str]:
    data = json.loads(CASOS_PATH.read_text(encoding="utf-8"))
    return [c["id_transaccion"] for c in data["casos"]]


def main() -> int:
    parser = argparse.ArgumentParser(description="Procesa casos sin humano.")
    parser.add_argument("--caso", help="procesar un solo ID, ej. TXN-008")
    parser.add_argument(
        "--reprocesar", action="store_true",
        help="ignorar lo ya procesado y correr todo de nuevo",
    )
    args = parser.parse_args()

    run_id = str(uuid.uuid4())[:8]
    ids = [args.caso] if args.caso else cargar_ids()

    hechos = set() if args.reprocesar else _ya_procesados()
    pendientes = [i for i in ids if i not in hechos]
    salteados = len(ids) - len(pendientes)

    print(f"{NEGRITA}Corrida batch {run_id}{FIN} {GRIS}· modelo {CHAT_MODEL_ID} "
          f"· prompt {PROMPT_SHA}{FIN}")
    print(f"{GRIS}{len(pendientes)} por procesar"
          + (f", {salteados} ya hechos (--reprocesar para rehacerlos)" if salteados else "")
          + f" · salida: {SALIDA.relative_to(RAIZ)}{FIN}\n")

    if not pendientes:
        print(f"{GRIS}Nada que hacer.{FIN}")
        return 0

    conteo = {"ok": 0, "error": 0, "sin_veredicto": 0}
    incoherentes: list[str] = []
    arranque = time.perf_counter()

    for n, tx_id in enumerate(pendientes, 1):
        registro = procesar_caso(tx_id, run_id)
        _persistir(registro)

        estado = registro["estado"]
        conteo[estado] = conteo.get(estado, 0) + 1

        if estado == "ok":
            marca, detalle = f"{VERDE}ok{FIN}", registro["accion"]
            if not registro["texto_coherente"]:
                incoherentes.append(tx_id)
                detalle += f"  {AMARILLO}(el texto no repite la acción){FIN}"
        else:
            marca = f"{ROJO}{estado}{FIN}"
            detalle = registro["error"]

        print(f"{GRIS}[{n:>2}/{len(pendientes)}]{FIN} {tx_id}  {marca}  {detalle}"
              f"  {GRIS}{registro['duracion_s']}s{FIN}")

    total = round(time.perf_counter() - arranque, 1)
    print(f"\n{NEGRITA}{conteo['ok']}/{len(pendientes)} con veredicto{FIN} "
          f"{GRIS}· {total}s · {round(total / len(pendientes), 1)}s por caso{FIN}")

    if conteo["error"] or conteo["sin_veredicto"]:
        print(f"{ROJO}fallos: {conteo['error']} error, "
              f"{conteo['sin_veredicto']} sin veredicto{FIN}")
    if incoherentes:
        print(f"{AMARILLO}el texto del modelo no repite la acción en: "
              f"{', '.join(incoherentes)}{FIN}")

    # Código de salida distinto de 0 si algo falló: es lo que mira un cron,
    # una Lambda o un CI para saber si la corrida hay que revisarla.
    return 1 if (conteo["error"] or conteo["sin_veredicto"]) else 0


if __name__ == "__main__":
    sys.exit(main())
