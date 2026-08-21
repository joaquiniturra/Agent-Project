"""
=========================================================================
chat_strands.py — el MISMO chat, pero con Strands en vez del loop a mano
=========================================================================

Compará este archivo con `chat.py`. Las herramientas son las mismas (las
dos versiones importan de `agente/herramientas.py`), el system prompt es el
mismo, el comportamiento es el mismo. **Lo único que cambia es quién corre
el loop.**

QUÉ DESAPARECIÓ DE chat.py
--------------------------
Todo esto lo hace Strands por vos y ya no está escrito acá:

  - el `for vuelta in range(1, MAX_VUELTAS+1)`
  - el `if not respuesta.tool_calls: return`
  - buscar la función por nombre y ejecutarla
  - armar el `ToolMessage(content=..., tool_call_id=tc["id"])`
  - acordarte de que TODO tool_use necesita un tool_result aunque la tool
    haya explotado (el bug del ValidationException que aparece una vuelta
    después)
  - mantener la lista `mensajes` y pasarla en cada llamada

Son ~40 líneas menos. Y no son 40 líneas cualquiera: son las que tienen los
bugs sutiles.

QUÉ NO HACE STRANDS POR VOS
---------------------------
  - decidir qué se loguea
  - imprimir la acción final con código en vez de dejársela al modelo
  - decidir el tope de vueltas (te da la herramienta: `Limits`)

O sea: se lleva la plomería, te deja las decisiones. Que es el reparto
correcto — la plomería es igual en todos los agentes del mundo, las
decisiones son tuyas.

LOS TRES CONCEPTOS NUEVOS
-------------------------

1) `Agent` ES UN OBJETO CON ESTADO.
   En chat.py, `responder(mensaje, historial)` era una función pura: el
   historial entraba y salía como parámetro. Acá el historial vive DENTRO
   del agente, en `agent.messages`, y se actualiza solo.

   Más cómodo para un chat. Pero ojo: cuando esto corra en un servidor
   procesando muchos casos, un agente con memoria adentro es un problema —
   o creás uno por pedido, o se te mezclan conversaciones. Esa tensión
   vuelve cuando pasemos a modo batch.

2) EL `callback_handler` ES TU VENTANA AL LOOP AJENO.
   Antes tenías un punto obvio para instrumentar: adentro de tu `for`.
   Ahora el loop es de ellos, así que para ver qué pasa adentro te
   enganchás desde afuera: Strands te va llamando esta función con eventos
   a medida que avanza.

   Esta es LA diferencia práctica de usar un framework. No es que pierdas
   la información -- es que la obtenés por otro lado.

3) `Limits` REEMPLAZA AL CONTADOR A MANO.
   Y es mejor que el mío: además de topar vueltas (`turns`), topa tokens.
   Un agente puede quedarse en pocas vueltas y aun así quemar plata si cada
   vuelta arrastra un contexto gigante.

USO
---
    ./.venv/bin/python chat_strands.py
=========================================================================
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from strands import Agent, tool
from strands.models import BedrockModel
from strands.types.agent import Limits

from agente import herramientas
from ingestion.store import AWS_REGION, BOTO_CONFIG, CHAT_MODEL_ID

for _ruidoso in ("botocore", "boto3", "urllib3", "strands", "opentelemetry"):
    logging.getLogger(_ruidoso).setLevel(logging.WARNING)

RAIZ = Path(__file__).resolve().parent
TRAZA = RAIZ / "logs" / "traza_chat_strands.jsonl"

MAX_VUELTAS = 8

VERDE, CYAN, GRIS, AMARILLO, ROJO = (
    "\033[32m", "\033[36m", "\033[90m", "\033[33m", "\033[31m",
)
NEGRITA, FIN = "\033[1m", "\033[0m"


# =====================================================================
# LAS HERRAMIENTAS — mismo cuerpo, otro envoltorio
# =====================================================================
# El decorador `@tool` de Strands hace lo mismo que el de LangChain: lee la
# firma, los type hints y la descripción, y arma el schema que el modelo va
# a ver. Cambia el import, no la idea.
#
# Fijate que el cuerpo real está en agente/herramientas.py. Acá solo se
# envuelve. Eso es lo que permite que este archivo y chat.py expongan
# exactamente la misma herramienta sin copiarla.


def _registrar_fallo(nombre: str, args: dict, exc: Exception) -> dict:
    """Deja constancia de una tool que explotó, y devuelve el error al modelo.

    Por qué existe: en chat.py el try/except vivía en el loop, que era mío,
    y ahí mismo se trazaba. Al pasar el loop a Strands perdí ese punto sin
    darme cuenta -- Strands atrapa la excepción y se la entrega al modelo,
    así que el agente se entera del fallo pero NOSOTROS no. El resultado es
    que el único registro del error termina siendo la frase que el modelo
    elija escribir sobre él, que puede ser cualquier cosa (una vez dijo
    "throttling" cuando en realidad era el pool de conexiones de boto3).

    Se devuelve un dict en vez de re-lanzar: el modelo recibe un error
    explícito y estructurado, y nosotros nos quedamos con el original.
    """
    detalle = f"{type(exc).__name__}: {exc}"
    print(f"{ROJO}  · falló {nombre}: {detalle}{FIN}")
    _trazar({"tool": nombre, "args": args, "error": detalle})
    return {
        "estado": "fallo",
        "error": detalle,
        "advertencia": (
            "Esta herramienta falló. No hay resultado. No inventes uno ni "
            "supongas la causa del fallo: reportá que falló y seguí."
        ),
    }


@tool(description=herramientas.DESC_CONSULTAR_POLITICA)
def consultar_politica(pregunta: str, k: int = 4) -> dict:
    try:
        return herramientas.consultar_politica(pregunta, k)
    except Exception as exc:  # noqa: BLE001
        return _registrar_fallo("consultar_politica", {"pregunta": pregunta, "k": k}, exc)


@tool(description=herramientas.DESC_EVALUAR_TRANSACCION)
def evaluar_transaccion(id_transaccion: str) -> dict:
    try:
        resultado = herramientas.evaluar_transaccion(id_transaccion)
    except Exception as exc:  # noqa: BLE001
        return _registrar_fallo("evaluar_transaccion", {"id_transaccion": id_transaccion}, exc)
    # El render se mudó acá adentro, y vale la pena entender por qué:
    # en chat.py lo hacía el loop, porque el loop era mío. Ahora el loop es
    # de Strands, así que el último punto que sigue siendo mío y ve el
    # resultado crudo es esta función. Cuando el loop es de otro, los
    # puntos de enganche se mueven.
    _render_accion(resultado)
    return resultado


# =====================================================================
# RENDER — la acción la imprime el CÓDIGO, no el modelo
# =====================================================================


def _render_accion(resultado: dict) -> None:
    color = {
        "aprobar": VERDE,
        "marcar_revision": AMARILLO,
        "verificar": AMARILLO,
        "bloquear": ROJO,
    }.get(resultado["accion_final"], "")

    print(f"\n{GRIS}┌─ resultado calculado por código (no por el modelo) ─{FIN}")
    print(f"{GRIS}│{FIN} {resultado['id_transaccion']}  →  "
          f"{color}{NEGRITA}{resultado['accion_final'].upper()}{FIN}")
    for s in resultado["senales_disparadas"]:
        print(f"{GRIS}│{FIN}   [{s['regla_id']}] ({s['politica_fuente']}) → {s['accion']}")
    if not resultado["senales_disparadas"]:
        print(f"{GRIS}│{FIN}   (ninguna señal disparada)")
    if resultado["escalamiento_horario_aplicado"]:
        print(f"{GRIS}│{FIN}   escalado un nivel por horario inusual")
    print(f"{GRIS}└{'─' * 52}{FIN}")


# =====================================================================
# TRAZA + VENTANA AL LOOP
# =====================================================================


def _trazar(evento: dict) -> None:
    TRAZA.parent.mkdir(exist_ok=True)
    evento["ts"] = datetime.now(timezone.utc).isoformat()
    with TRAZA.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(evento, ensure_ascii=False, default=str) + "\n")


def hacer_observador(sesion_id: str):
    """Devuelve el callback_handler: la función que Strands llama con eventos.

    Strands va invocando esto durante el loop con distintos kwargs según lo
    que esté pasando. No hay que manejarlos todos -- se mira lo que
    interesa y se ignora el resto. Acá solo nos importa cuándo empieza a
    usarse una herramienta, para poder mostrarlo y registrarlo.
    """
    vistas: set[str] = set()

    def observador(**evento):
        uso = evento.get("current_tool_use") or {}
        tool_id = uso.get("toolUseId")
        if not tool_id or tool_id in vistas:
            return

        # OJO CON ESTO: el modelo no manda los argumentos de una vez, los va
        # escribiendo de a pedacitos. Strands nos avisa en cada pedacito, así
        # que `input` puede llegar como '{"pregu' -- un JSON a medio escribir.
        # Esperamos a que parsee antes de reaccionar. Es el precio de mirar
        # un loop ajeno: te llegan estados intermedios que no existían cuando
        # el loop era tuyo.
        crudo = uso.get("input")
        if isinstance(crudo, str):
            try:
                args = json.loads(crudo)
            except json.JSONDecodeError:
                return          # todavía se está escribiendo
        elif isinstance(crudo, dict):
            args = crudo
        else:
            return

        vistas.add(tool_id)
        nombre = uso.get("name")
        legible = ", ".join(f"{k}={v!r}" for k, v in args.items())
        print(f"{GRIS}  · usando {nombre}({legible}){FIN}")
        _trazar({"sesion_id": sesion_id, "tool": nombre, "args": args})

    return observador


# =====================================================================
# EL AGENTE — esto es todo el "loop"
# =====================================================================


def construir_agente(sesion_id: str) -> Agent:
    modelo = BedrockModel(
        model_id=CHAT_MODEL_ID,
        region_name=AWS_REGION,
        temperature=0,
        # El mismo pool ampliado que usa el pipeline: Strands puede
        # ejecutar varias tools en paralelo y el default de boto3 es 10.
        boto_client_config=BOTO_CONFIG,
        # Acá también viven `guardrail_id` / `guardrail_version`: Bedrock
        # Guardrails no es un componente aparte, es configuración del modelo.
    )
    return Agent(
        model=modelo,
        tools=[consultar_politica, evaluar_transaccion],
        system_prompt=herramientas.SYSTEM_PROMPT,
        callback_handler=hacer_observador(sesion_id),
    )


# =====================================================================
# LA CÁSCARA DE TERMINAL
# =====================================================================


def main() -> None:
    sesion_id = str(uuid.uuid4())[:8]
    agente = construir_agente(sesion_id)

    print(f"{NEGRITA}Agente de fraude (Strands){FIN} {GRIS}(sesión {sesion_id}){FIN}")
    print(f"{GRIS}Casos disponibles: TXN-001 a TXN-018. "
          f"Ctrl-C o 'salir' para terminar.{FIN}\n")

    while True:
        try:
            mensaje = input(f"{CYAN}vos ›{FIN} ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{GRIS}chau.{FIN}")
            return

        if not mensaje:
            continue
        if mensaje.lower() in {"salir", "chau", "exit", "quit"}:
            print(f"\n{GRIS}chau.{FIN}")
            return

        try:
            # UNA LÍNEA. Acá adentro pasa todo lo que en chat.py era un for
            # de 30 líneas: pedir, detectar tool_use, ejecutar, devolver el
            # tool_result, repetir, y parar cuando el modelo termina.
            resultado = agente(mensaje, limits=Limits(turns=MAX_VUELTAS))
        except Exception as exc:  # noqa: BLE001
            print(f"{ROJO}Error: {type(exc).__name__}: {exc}{FIN}")
            print(f"{GRIS}(el historial se conserva, podés seguir){FIN}\n")
            continue

        _trazar({
            "sesion_id": sesion_id,
            "stop_reason": resultado.stop_reason,
            "metrics": getattr(resultado, "metrics", None),
        })

        print(f"\n{NEGRITA}agente ›{FIN} {resultado}\n")
        print(f"{GRIS}  [stop_reason={resultado.stop_reason} · "
              f"mensajes en historial={len(agente.messages)}]{FIN}\n")


if __name__ == "__main__":
    sys.exit(main())
