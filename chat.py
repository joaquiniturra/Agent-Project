"""
=========================================================================
chat.py — la puerta de entrada: el loop del agente
=========================================================================

QUÉ HACE UN AGENTE QUE NO HAGA UN SCRIPT
----------------------------------------
Hasta ahora usabas el sistema llamando funciones: le pasabas TXN-003 a
`evaluar_caso` y terminaba. Vos decidías qué función llamar.

Un agente hace esto en cambio:

    escribís algo
        -> el modelo decide QUÉ herramienta usar (o ninguna)
        -> vos ejecutás esa herramienta
        -> le devolvés el resultado al modelo
        -> el modelo decide si necesita otra, o si ya puede contestar
        -> recién ahí te contesta

Ese ciclo es un `while`. Nada más. Y es lo único que separa un agente de
un script: **quién decide la secuencia**. En un script la decidiste vos al
escribirlo; acá la decide el modelo en tiempo real.

EL PUNTO QUE MÁS CUESTA VER
---------------------------
El modelo NO ejecuta nada. Nunca. Cuando "usa una herramienta", lo que
hace es devolver un mensaje que dice "quiero llamar a consultar_politica
con estos argumentos". Es un pedido, no una acción. El que ejecuta sos
vos, en Python, en el loop de abajo. Por eso un agente no puede hacer
nada que vos no le hayas escrito una función para hacer.

QUÉ DECIDE EL MODELO Y QUÉ DECIDE EL CÓDIGO
-------------------------------------------
Esto es lo que el council marcó como el riesgo central de meter un chat
encima de un sistema de decisión, y vale la pena tenerlo explícito:

  - El modelo decide el ENRUTAMIENTO: qué tool llamar y cuántas veces.
  - El código decide la ACCIÓN: `decidir()` calcula bloquear/verificar/
    marcar_revision/aprobar y el modelo no puede tocar eso.

El peligro es la costura entre las dos: el modelo REDACTA en prosa lo que
la tool devolvió, y podría suavizarlo ("presenta señales que ameritan
revisión" donde el código dijo `bloquear`). Nadie se enteraría nunca.

Por eso `_render_accion()` imprime la acción y las señales DESDE EL
RESULTADO DE LA TOOL, con código Python, en su propio bloque. El texto
del modelo va abajo, como explicación. Si un turno no tuvo tool call, no
aparece ningún bloque de acción — y eso se ve a simple vista.

LAS TRES DEFENSAS DEL LOOP
--------------------------
1. `MAX_VUELTAS`: un `while` sin cota es una factura de Bedrock sin cota.
   Si el modelo nunca dice "terminé", cortamos y lo decimos.
2. Todo `tool_use` produce un `tool_result`, INCLUSO si la tool explotó.
   Si una tool tira excepción y no le devolvés nada, Bedrock rechaza el
   mensaje en la vuelta SIGUIENTE con un error que no menciona la tool.
   Es el modo de falla más confuso que tiene esta arquitectura.
3. El historial de conversación nunca cruza el borde de la tool. Las
   tools reciben un `tx_id` o una pregunta, jamás lo que se habló antes.
   Así el mismo caso da el mismo resultado en el turno 1 y en el turno 40.

LA COSTURA PARA EL PASO 3
-------------------------
`catalogo()` y `ejecutar_tool()` son el único lugar donde este archivo
sabe de dónde salen las herramientas. Hoy las importa de Python. Cuando
el servidor MCP esté desplegado, se reemplaza el interior de esas dos
funciones por un cliente MCP y el loop no se toca ni una línea.

USO
---
    ./.venv/bin/python chat.py
=========================================================================
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool

from agente import herramientas
from ingestion.store import obtener_llm

# botocore y langchain_aws loguean a nivel INFO en cada llamada ("Found
# credentials...", "Using Bedrock Converse API..."). En un script está bien;
# en un chat interactivo tapa la conversación. Se silencian acá, en el punto
# de entrada, y no dentro de las librerías: quien decide cuánto ruido quiere
# es el programa que se ejecuta, no el módulo importado.
for _ruidoso in ("botocore", "boto3", "urllib3", "langchain_aws"):
    logging.getLogger(_ruidoso).setLevel(logging.WARNING)

RAIZ = Path(__file__).resolve().parent
TRAZA = RAIZ / "logs" / "traza_chat.jsonl"

# Tope de vueltas del loop por turno. 8 es holgado: un turno complejo usa 3
# o 4 (consultar política + evaluar + redactar). Si se llega a 8, algo anda
# mal y es mejor cortar que seguir facturando.
MAX_VUELTAS = 8

VERDE = "\033[32m"
CYAN = "\033[36m"
GRIS = "\033[90m"
AMARILLO = "\033[33m"
ROJO = "\033[31m"
NEGRITA = "\033[1m"
FIN = "\033[0m"

# El system prompt y el cuerpo de las herramientas viven en
# agente/herramientas.py, compartidos con chat_strands.py: una misma
# herramienta expuesta por dos frameworks no puede tener dos cuerpos.
SYSTEM_PROMPT = herramientas.SYSTEM_PROMPT


# =====================================================================
# LAS HERRAMIENTAS
# =====================================================================
# El decorador @tool convierte una función Python en algo que el modelo
# puede "ver": toma el nombre, el docstring y los type hints y arma el
# JSON Schema que viaja en cada llamada. El docstring NO es documentación
# para vos -- es lo que el modelo lee para decidir si esta es la
# herramienta que necesita. Un docstring vago = el modelo elige mal.


@tool
def consultar_politica(pregunta: str, k: int = 4) -> dict:
    """Busca en las políticas internas de fraude por significado y devuelve
    los fragmentos más relevantes, con el archivo del que salió cada uno.

    Usala para responder qué dice la normativa interna sobre un criterio
    (montos, geolocalización, horarios, comercios de alto riesgo, etc.).
    NO evalúa transacciones: para eso está evaluar_transaccion.
    """
    return herramientas.consultar_politica(pregunta, k)


@tool
def evaluar_transaccion(id_transaccion: str) -> dict:
    """Evalúa el riesgo de fraude de una transacción del dataset sintético y
    recomienda una acción: aprobar, marcar_revision, verificar o bloquear.

    Corre el pipeline completo: motor de reglas determinístico + razonamiento
    con LLM sobre las políticas recuperadas + capa de decisión. Devuelve la
    acción junto con cada señal que se disparó y su política de origen.

    id_transaccion: ID de un caso del dataset, de TXN-001 a TXN-018.

    La acción devuelta es una RECOMENDACIÓN. Esta herramienta no bloquea nada.
    """
    return herramientas.evaluar_transaccion(id_transaccion)


# =====================================================================
# LA COSTURA — el único lugar que sabe de dónde salen las herramientas
# =====================================================================

_TOOLS = [consultar_politica, evaluar_transaccion]


def catalogo() -> list:
    """Las herramientas disponibles, en el formato que espera bind_tools."""
    return _TOOLS


def ejecutar_tool(nombre: str, argumentos: dict) -> dict:
    """Ejecuta una herramienta por nombre. Punto único de sustitución.

    Cuando el servidor MCP esté desplegado, el cuerpo de esta función pasa a
    ser una llamada `session.call_tool(nombre, argumentos)` y el resto del
    archivo no cambia.
    """
    for t in _TOOLS:
        if t.name == nombre:
            return t.invoke(argumentos)
    raise ValueError(f"No existe la herramienta '{nombre}'. Disponibles: "
                     f"{', '.join(t.name for t in _TOOLS)}")


# =====================================================================
# TRAZA
# =====================================================================


def _trazar(evento: dict) -> None:
    """Una línea JSON por vuelta del loop, append-only.

    Guardamos lo mínimo que responde las tres preguntas cuando algo sale
    mal: por qué el loop siguió (`stop_reason`), de dónde salió la
    recomendación (tool + argumentos + señales), y por qué costó (`usage`).
    """
    TRAZA.parent.mkdir(exist_ok=True)
    evento["ts"] = datetime.now(timezone.utc).isoformat()
    with TRAZA.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(evento, ensure_ascii=False) + "\n")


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
# EL LOOP
# =====================================================================


def responder(mensaje: str, historial: list, sesion_id: str, verboso: bool = True) -> tuple[str, list]:
    """Procesa un mensaje del usuario y devuelve (texto_de_respuesta, historial).

    Esta función NO sabe que existe una terminal: no llama a input() y solo
    imprime si `verboso`. Es la parte que se reusa cuando esto deje de ser
    un REPL -- por eso el historial entra y sale como parámetro en vez de
    vivir en una variable global.
    """
    llm = obtener_llm().bind_tools(catalogo())
    mensajes = historial + [HumanMessage(content=mensaje)]
    turno_id = str(uuid.uuid4())[:8]

    for vuelta in range(1, MAX_VUELTAS + 1):
        respuesta: AIMessage = llm.invoke([SystemMessage(content=SYSTEM_PROMPT)] + mensajes)
        mensajes.append(respuesta)

        stop_reason = respuesta.response_metadata.get("stopReason")
        _trazar({
            "sesion_id": sesion_id, "turno_id": turno_id, "vuelta": vuelta,
            "stop_reason": stop_reason,
            "tool_calls": [{"name": tc["name"], "args": tc["args"]} for tc in respuesta.tool_calls],
            "usage": respuesta.usage_metadata,
        })

        # Sin pedidos de herramienta, el modelo ya tiene todo y contestó.
        if not respuesta.tool_calls:
            texto = respuesta.content if isinstance(respuesta.content, str) else str(respuesta.content)
            return texto, mensajes

        for tc in respuesta.tool_calls:
            if verboso:
                args = ", ".join(f"{k}={v!r}" for k, v in tc["args"].items())
                print(f"{GRIS}  · usando {tc['name']}({args}){FIN}")

            # Cada tool_use DEBE producir un tool_result, incluso si falló.
            # Si una excepción escapa de acá, la vuelta siguiente muere con
            # un ValidationException de Bedrock que no menciona la tool.
            try:
                resultado = ejecutar_tool(tc["name"], tc["args"])
                contenido = json.dumps(resultado, ensure_ascii=False)
                if tc["name"] == "evaluar_transaccion" and verboso:
                    _render_accion(resultado)
            except Exception as exc:  # noqa: BLE001
                contenido = json.dumps(
                    {"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False
                )
                if verboso:
                    print(f"{ROJO}  · la herramienta falló: {exc}{FIN}")
                _trazar({
                    "sesion_id": sesion_id, "turno_id": turno_id, "vuelta": vuelta,
                    "tool_error": f"{type(exc).__name__}: {exc}", "tool": tc["name"],
                })

            mensajes.append(ToolMessage(content=contenido, tool_call_id=tc["id"]))

    _trazar({"sesion_id": sesion_id, "turno_id": turno_id, "motivo_fin": "max_vueltas"})
    return (f"[corté después de {MAX_VUELTAS} vueltas sin que el modelo llegara a una "
            f"respuesta. Revisá logs/traza_chat.jsonl para ver qué estuvo pidiendo.]"), mensajes


# =====================================================================
# LA CÁSCARA DE TERMINAL — descartable, no sabe nada del agente
# =====================================================================


def main() -> None:
    sesion_id = str(uuid.uuid4())[:8]
    historial: list = []

    print(f"{NEGRITA}Agente de fraude{FIN} {GRIS}(sesión {sesion_id}){FIN}")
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
            print(f"{GRIS}chau.{FIN}")
            return

        try:
            texto, historial = responder(mensaje, historial, sesion_id)
        except Exception as exc:  # noqa: BLE001
            # Una falla de red o de credenciales no debería matar la sesión.
            print(f"{ROJO}Error: {type(exc).__name__}: {exc}{FIN}")
            print(f"{GRIS}(el historial se conserva, podés seguir){FIN}\n")
            continue

        print(f"\n{NEGRITA}agente ›{FIN} {texto}\n")


if __name__ == "__main__":
    sys.exit(main())
