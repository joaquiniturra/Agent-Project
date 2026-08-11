"""
Capa de decisión: toma las señales disparadas (del motor de reglas y,
eventualmente, del LLM) y calcula la acción final. Determinística a
propósito -- ver la discusión del día 3 sobre por qué esto no puede vivir
dentro de un prompt.

Regla de combinación acordada: "la señal más grave gana" -- se toma la
acción de mayor severidad entre todas las señales disparadas, sin
promediar. Encima de eso se aplica el único escalamiento explícito que
describen las políticas (06_horarios_inusuales.md): horario inusual +
dispositivo/ubicación no reconocidos sube el resultado un nivel.
"""

from __future__ import annotations

from razonamiento.reglas import SEVERIDAD, SenalDisparada, evaluar

ORDEN_SEVERIDAD = ["aprobar", "marcar_revision", "verificar", "bloquear"]


def _escalar_un_nivel(accion: str) -> str:
    idx = ORDEN_SEVERIDAD.index(accion)
    return ORDEN_SEVERIDAD[min(idx + 1, len(ORDEN_SEVERIDAD) - 1)]


def decidir(transaccion: dict, senales_llm: list[SenalDisparada] | None = None) -> dict:
    """
    senales_llm: señales adicionales que no vienen del motor de reglas
    (hoy: la evaluación de "imposible travel" que hace el LLM). Se
    combinan con las mismas reglas de severidad que las señales de código.
    """
    senales = evaluar(transaccion) + (senales_llm or [])

    if not senales:
        accion_final = "aprobar"
    else:
        accion_final = max(senales, key=lambda s: SEVERIDAD[s.accion]).accion

    ids_disparadas = {s.regla_id for s in senales}
    escalada = False
    if "R14_horario_inusual" in ids_disparadas and (
        transaccion.get("dispositivo_reconocido") is False
        or transaccion.get("ubicacion_reconocida") is False
    ):
        nueva_accion = _escalar_un_nivel(accion_final)
        escalada = nueva_accion != accion_final
        accion_final = nueva_accion

    return {
        "accion_final": accion_final,
        "senales_disparadas": senales,
        "escalamiento_horario_aplicado": escalada,
    }
