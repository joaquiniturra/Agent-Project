"""
=========================================================================
ORQUESTADOR — el que decide a quién llamar. Y NO es un LLM.
=========================================================================

Este archivo es la respuesta a la objeción que los cinco mandatos del
council levantaron por separado: "¿este caso requiere profundización?" es
un booleano sobre campos ya estructurados, y meterlo adentro de un prompt
lo saca de `git diff` y lo deja sin test posible.

Acá el orquestador es una función de Python. Lee, decide y registra. No
hay ninguna llamada a Bedrock en este archivo.

EL FLUJO
--------
    reglas (código)      -> señales + acción preliminar
    triage (LLM)         -> nivel percibido + flag, SIN herramientas
    escalamiento (código)-> el mismo flag, calculado con un `if`
    orquestador (código) -> decide si delegar
    investigador (LLM)   -> señales nuevas, solo si lo delegaron
    decidir (código)     -> acción final, recalculada con todas las señales

Fijate que un LLM aparece dos veces y en ninguna de las dos decide una
acción. La primera opina; la segunda aporta evidencia. La acción sale
siempre del mismo lugar que salía antes: `decidir()`.

LA POLÍTICA DE ESCALAMIENTO, DECLARADA
--------------------------------------
Se profundiza si **el LLM lo pide O la regla lo pide**. No es un empate
que hay que romper: es un OR deliberado, y conviene entender qué compra.

  - Si el triage falla o se cuelga, la regla sigue decidiendo. El sistema
    nunca omite un caso en silencio por una falla de modelo.
  - Si la regla es demasiado gruesa y deja pasar algo, el LLM puede
    rescatarlo.
  - El costo de un falso positivo acá es una invocación de más. El de un
    falso negativo es un caso que nadie miró. No son simétricos, y el
    diseño se inclina hacia el lado barato de equivocarse.

Durante el council, dos mandatos usaron "fail-closed" con significados
opuestos (uno: "marcar no evaluado"; otro: "no escalar"). Por eso esto
está escrito acá y no queda implícito: **el default silencioso, el que
sale cuando nadie decide, siempre es el peligroso.**

LO QUE SE MIDE GRATIS
---------------------
Los dos flags se registran siempre, aunque coincidan. Al final de una
corrida se puede contestar: ¿en cuántos de 18 el LLM escaló distinto que
el `if`? Si la respuesta es "en ninguno", el triage no está aportando y el
sistema puede ser más barato y más auditable sin él.
=========================================================================
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agente import investigador, triage
from agente.contratos import (
    HallazgoInvestigador,
    PayloadTriage,
    PedidoInvestigacion,
    TrazaHop,
    VeredictoTriage,
)
from ingestion.store import CHAT_MODEL_ID
from razonamiento.decision import decidir
from razonamiento.escalamiento import (
    VERSION_REGLA,
    requiere_profundizacion,
    severidad_de_hallazgo,
)
from razonamiento.evaluar_caso import cargar_caso
from razonamiento.reglas import SenalDisparada

RAIZ = Path(__file__).resolve().parent.parent
TRAZAS = RAIZ / "salidas" / "trazas_multiagente.jsonl"


def _escribir(traza: TrazaHop) -> None:
    """Un renglón por hop. Ver `TrazaHop` en contratos.py para el porqué."""
    TRAZAS.parent.mkdir(exist_ok=True)
    traza.ts = datetime.now(timezone.utc).isoformat()
    with TRAZAS.open("a", encoding="utf-8") as fh:
        fh.write(traza.model_dump_json() + "\n")


def procesar(id_transaccion: str, id_correlacion: str | None = None) -> dict:
    """Corre un caso por el pipeline de tres agentes.

    No levanta excepciones por fallas de los agentes: una falla de triage
    o de investigador queda registrada y el pipeline sigue con lo que
    tiene. Un caso a medio procesar y anotado como tal es útil; un
    traceback que mata el lote no.
    """
    cid = id_correlacion or str(uuid.uuid4())[:8]
    caso = {k: v for k, v in cargar_caso(id_transaccion).items()
            if k != "etiqueta_referencia"}

    def traza(hop, **kw):
        _escribir(TrazaHop(id_correlacion=cid, id_transaccion=id_transaccion,
                           hop=hop, **kw))

    # --- HOP 1: reglas (código) --------------------------------------
    t0 = time.perf_counter()
    base = decidir(caso)
    senales_reglas: list[SenalDisparada] = base["senales_disparadas"]
    accion_preliminar = base["accion_final"]
    traza("reglas",
          salida={"accion_preliminar": accion_preliminar,
                  "senales": [s.regla_id for s in senales_reglas]},
          duracion_s=round(time.perf_counter() - t0, 2))

    # --- HOP 2: triage (LLM, sin herramientas) -----------------------
    payload = PayloadTriage(
        id_transaccion=id_transaccion,
        campos_caso=caso,
        senales_de_reglas=[s._asdict() for s in senales_reglas],
        accion_preliminar=accion_preliminar,
    )
    t0 = time.perf_counter()
    veredicto: VeredictoTriage | None = None
    try:
        veredicto = triage.evaluar(payload)
        traza("triage", prompt_sha=triage.PROMPT_SHA, modelo=CHAT_MODEL_ID,
              salida=veredicto.model_dump(),
              duracion_s=round(time.perf_counter() - t0, 2))
    except Exception as exc:  # noqa: BLE001
        traza("triage", prompt_sha=triage.PROMPT_SHA, modelo=CHAT_MODEL_ID,
              estado="error", error=f"{type(exc).__name__}: {exc}",
              duracion_s=round(time.perf_counter() - t0, 2))

    # --- HOP 3: la decisión de escalar (código) ----------------------
    flag_regla, motivo_regla = requiere_profundizacion(accion_preliminar, senales_reglas)
    flag_llm = veredicto.requiere_profundizacion if veredicto else None
    escalar = bool(flag_llm) or flag_regla

    # `impulsor` es lo que hace medible al triage: dice quién pidió esta
    # profundización. Si nunca dice "solo_llm", el triage no aporta.
    if flag_llm is None:
        impulsor = "solo_regla (triage falló)"
    elif flag_llm and flag_regla:
        impulsor = "ambos"
    elif flag_llm:
        impulsor = "solo_llm"
    elif flag_regla:
        impulsor = "solo_regla"
    else:
        impulsor = "ninguno"

    traza("orquestador", salida={
        "flag_llm": flag_llm,
        "flag_regla": flag_regla,
        "version_regla": VERSION_REGLA,
        "motivo_regla": motivo_regla,
        "motivo_llm": veredicto.motivo if veredicto else None,
        "coinciden": flag_llm == flag_regla,
        "impulsor": impulsor,
        "escalar": escalar,
    })

    # --- HOP 4: investigador (LLM, con herramientas acotadas) --------
    hallazgo: HallazgoInvestigador | None = None
    senales_nuevas: list[SenalDisparada] = []
    if escalar:
        motivo = (veredicto.motivo if veredicto else motivo_regla)
        t0 = time.perf_counter()
        try:
            hallazgo = investigador.investigar(PedidoInvestigacion(
                id_transaccion=id_transaccion,
                motivo_del_pedido=motivo,
                accion_preliminar=accion_preliminar,
                # Sin esto, al investigador se le pide encontrar lo que las
                # reglas no vieron sin decirle qué vieron.
                senales_ya_disparadas=[s._asdict() for s in senales_reglas],
            ))
            # Las señales del investigador se convierten al mismo tipo que
            # usan las reglas. `decidir()` no distingue el origen de una
            # señal, solo su severidad -- y eso es lo que la hace auditable.
            # La severidad NO viene del modelo: la calcula el código. Ver
            # `severidad_de_hallazgo` para por qué.
            severidad = severidad_de_hallazgo(accion_preliminar)
            senales_nuevas = [
                SenalDisparada(s.regla_id, s.politica_fuente, s.descripcion, severidad)
                for s in hallazgo.senales_nuevas
            ]
            traza("investigador", prompt_sha=investigador.PROMPT_SHA,
                  modelo=CHAT_MODEL_ID, entrada={"motivo": motivo},
                  salida=hallazgo.model_dump(),
                  duracion_s=round(time.perf_counter() - t0, 2))
        except Exception as exc:  # noqa: BLE001
            traza("investigador", prompt_sha=investigador.PROMPT_SHA,
                  modelo=CHAT_MODEL_ID, estado="error",
                  error=f"{type(exc).__name__}: {exc}",
                  duracion_s=round(time.perf_counter() - t0, 2))
    else:
        # Un "no se investigó" explícito. Sin este renglón, un caso no
        # escalado y un caso donde el investigador falló se ven igual en
        # el log, y tienen arreglos opuestos.
        traza("investigador", estado="omitido",
              salida={"motivo": "el orquestador no escaló este caso"})

    # --- HOP 5: decisión final (código) ------------------------------
    final = decidir(caso, senales_llm=senales_nuevas or None)
    traza("decision", salida={
        "accion_final": final["accion_final"],
        "senales": [s.regla_id for s in final["senales_disparadas"]],
        "cambio_por_investigacion": final["accion_final"] != accion_preliminar,
    })

    return {
        "id_correlacion": cid,
        "id_transaccion": id_transaccion,
        "accion_preliminar": accion_preliminar,
        "accion_final": final["accion_final"],
        "escalado": escalar,
        "impulsor": impulsor,
        "flag_llm": flag_llm,
        "flag_regla": flag_regla,
        "nivel_percibido": veredicto.nivel_percibido if veredicto else None,
        "senales_finales": [s.regla_id for s in final["senales_disparadas"]],
        "resumen_investigacion": hallazgo.resumen if hallazgo else None,
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Uso: python -m agente.orquestador TXN-003")
        sys.exit(1)
    print(json.dumps(procesar(sys.argv[1]), ensure_ascii=False, indent=2))
