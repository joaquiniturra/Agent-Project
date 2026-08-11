"""
Motor de reglas determinístico: la mitad "arithmetic" de la capa de decisión.

Idea central (ver conversación del día 3): la mayoría de las condiciones
escritas en data/politicas/ son comparaciones numéricas o booleanas sobre
campos que ya están estructurados en una transacción -- "monto > 5x
promedio", "dispositivo no reconocido + cambio de contraseña <24h", etc.
Evaluar eso con un LLM sería usar una herramienta cara y probabilística
para algo que un `if` resuelve gratis y con 100% de determinismo.

Lo que SÍ queda fuera de este archivo, a propósito:
  - "Imposible travel" (política 02): requiere juicio geográfico
    (¿la distancia entre estos dos países hace imposible viajar en N horas?)
    que no está reducible a un campo estructurado en nuestro dataset.
  - Lectura del campo `descripcion` libre por si hay contexto no capturado.
  - La redacción de la justificación final en lenguaje natural.
Esas tres cosas si las resuelve el LLM, en razonamiento_llm.py.

Cada regla es una tupla (id, política_fuente, condición, acción). La
"condición" es una función que recibe el dict de la transacción y devuelve
True/False. Mantenerlas como funciones puras y chicas es lo que las hace
testeables una por una.
"""

from datetime import datetime
from typing import Callable, NamedTuple, Optional

# Mismo orden de severidad acordado con el usuario: la señal más grave gana,
# nunca se promedia. Lo usa tanto este módulo (para debug) como decision.py.
SEVERIDAD = {"aprobar": 0, "marcar_revision": 1, "verificar": 2, "bloquear": 3}

CATEGORIAS_ALTO_RIESGO = {
    "casas_cambio_remesas",
    "casino_apuestas",
    "criptomonedas",
    "electronica_alto_valor",
    "joyeria",
}


class Regla(NamedTuple):
    id: str
    politica_fuente: str
    descripcion: str
    condicion: Callable[[dict], bool]
    accion: str


def _hora_local(fecha_hora_iso: str) -> int:
    return datetime.fromisoformat(fecha_hora_iso).hour


# --- 01_montos_altos.md --------------------------------------------------
# Guardia explícita del documento: "Transacciones bajo CLP 50.000 nunca se
# bloquean solo por el criterio de monto". La codifico como condición extra
# en R1/R2 en vez de como una regla aparte, porque es una excepción a esas
# dos reglas, no una señal propia.

def _r1_monto_5x(tx: dict) -> bool:
    return tx["monto"] >= 50_000 and tx["monto"] > 5 * tx["monto_promedio_historico_cliente"]


def _r2_monto_10x(tx: dict) -> bool:
    # Simplificación: no tenemos el historial completo de transacciones del
    # cliente, solo un promedio. Uso >10x el promedio como proxy de "sin
    # transacciones previas de magnitud similar" -- si el promedio es
    # representativo, un monto 10x por encima difícilmente tiene precedente.
    return tx["monto"] >= 50_000 and tx["monto"] > 10 * tx["monto_promedio_historico_cliente"]


def _r3_monto_absoluto(tx: dict) -> bool:
    return tx["moneda"] == "CLP" and tx["monto"] > 5_000_000


# --- 02_geolocalizacion.md ------------------------------------------------
# La regla de "imposible travel" NO está acá -- ver razonamiento_llm.py.

def _r5_pais_sin_historial(tx: dict) -> bool:
    return (
        tx.get("canal") == "presencial"
        and tx.get("pais_con_historial_previo") is False
        and tx["monto"] > tx["monto_promedio_historico_cliente"]
    )


# --- 03_velocidad_transacciones.md ---------------------------------------

def _r6_velocidad(tx: dict) -> bool:
    return tx.get("transacciones_ultimos_10min", 0) >= 4


def _r7_rechazos_seguidos_de_aprobada(tx: dict) -> bool:
    return tx.get("intentos_rechazados_recientes", 0) >= 3


# --- 04_dispositivo_ubicacion_desconocidos.md -----------------------------

def _r9_dispositivo_no_reconocido_monto_alto(tx: dict) -> bool:
    # Excepción explícita del documento: ubicación habitual + monto "dentro
    # de rango normal" (tolerancia de 20% sobre el promedio) es señal débil
    # y no dispara fricción, aunque el dispositivo no sea reconocido.
    monto_normal_en_ubicacion_habitual = (
        tx.get("ubicacion_reconocida") is True
        and tx["monto"] <= 1.2 * tx["monto_promedio_historico_cliente"]
    )
    if monto_normal_en_ubicacion_habitual:
        return False
    return tx["dispositivo_reconocido"] is False and tx["monto"] > tx["monto_promedio_historico_cliente"]


def _r10_dispositivo_no_reconocido_credenciales(tx: dict) -> bool:
    horas = tx.get("cambio_credenciales_reciente_horas")
    return tx["dispositivo_reconocido"] is False and horas is not None and horas <= 24


# --- 05_comercios_alto_riesgo.md ------------------------------------------

def _r11_categoria_riesgo_sin_historial(tx: dict) -> bool:
    return (
        tx.get("categoria_comercio") in CATEGORIAS_ALTO_RIESGO
        and tx.get("cliente_tiene_historial_en_categoria") is False
    )


def _r12_categoria_riesgo_monto_200(tx: dict) -> bool:
    return (
        tx.get("categoria_comercio") in CATEGORIAS_ALTO_RIESGO
        and tx["monto"] > 2 * tx["monto_promedio_historico_cliente"]
    )


def _r13_cripto_80_cupo(tx: dict) -> bool:
    cupo = tx.get("cupo_disponible_tarjeta")
    return (
        tx.get("categoria_comercio") == "criptomonedas"
        and cupo is not None
        and tx["monto"] > 0.8 * cupo
    )


# --- 06_horarios_inusuales.md ---------------------------------------------
# La regla de escalamiento ("combinado con dispositivo/ubicación no
# reconocidos, sube un nivel") vive en decision.py, no acá -- no es una
# señal más, es una modificación sobre el resultado final.

def _r14_horario_inusual(tx: dict) -> bool:
    hora = _hora_local(tx["fecha_hora"])
    return (
        2 <= hora < 5
        and tx.get("canal") == "presencial"
        and tx["monto"] > tx["monto_promedio_historico_cliente"]
    )


# --- 07_nuevos_beneficiarios.md -------------------------------------------

def _r15_beneficiario_nuevo_monto_alto(tx: dict) -> bool:
    saldo = tx.get("saldo_disponible_cliente")
    return (
        tx.get("beneficiario_nuevo") is True
        and saldo is not None
        and tx["monto"] > 0.30 * saldo
    )


def _r16_beneficiario_nuevo_credenciales(tx: dict) -> bool:
    horas = tx.get("cambio_credenciales_reciente_horas")
    return tx.get("beneficiario_nuevo") is True and horas is not None and horas <= 48


def _r17_multiples_beneficiarios_nuevos(tx: dict) -> bool:
    return tx.get("beneficiarios_nuevos_hoy", 0) >= 3


CATALOGO: list[Regla] = [
    Regla("R1_monto_5x_promedio", "01_montos_altos", "Monto > 5x promedio histórico", _r1_monto_5x, "marcar_revision"),
    Regla("R2_monto_10x_sin_precedente", "01_montos_altos", "Monto > 10x promedio, sin precedente", _r2_monto_10x, "bloquear"),
    Regla("R3_monto_absoluto_alto", "01_montos_altos", "Monto > CLP 5.000.000", _r3_monto_absoluto, "verificar"),
    Regla("R5_pais_sin_historial", "02_geolocalizacion", "País sin historial + monto sobre promedio (presencial)", _r5_pais_sin_historial, "verificar"),
    Regla("R6_velocidad_alta", "03_velocidad_transacciones", ">=4 transacciones en <10 min", _r6_velocidad, "marcar_revision"),
    Regla("R7_rechazos_seguidos", "03_velocidad_transacciones", ">=3 rechazos por fondos seguidos de aprobada", _r7_rechazos_seguidos_de_aprobada, "bloquear"),
    Regla("R9_dispositivo_no_reconocido_monto", "04_dispositivo_ubicacion_desconocidos", "Dispositivo no reconocido + monto alto", _r9_dispositivo_no_reconocido_monto_alto, "verificar"),
    Regla("R10_dispositivo_no_reconocido_credenciales", "04_dispositivo_ubicacion_desconocidos", "Dispositivo no reconocido + cambio credenciales <24h", _r10_dispositivo_no_reconocido_credenciales, "bloquear"),
    Regla("R11_categoria_riesgo_sin_historial", "05_comercios_alto_riesgo", "Categoría alto riesgo sin historial del cliente", _r11_categoria_riesgo_sin_historial, "marcar_revision"),
    Regla("R12_categoria_riesgo_monto_200", "05_comercios_alto_riesgo", "Categoría alto riesgo + monto > 200% promedio", _r12_categoria_riesgo_monto_200, "verificar"),
    Regla("R13_cripto_80_cupo", "05_comercios_alto_riesgo", "Compra cripto > 80% del cupo disponible", _r13_cripto_80_cupo, "bloquear"),
    Regla("R14_horario_inusual", "06_horarios_inusuales", "Horario 02:00-05:00, presencial, monto sobre promedio", _r14_horario_inusual, "marcar_revision"),
    Regla("R15_beneficiario_nuevo_monto_alto", "07_nuevos_beneficiarios", "Beneficiario nuevo + monto > 30% del saldo", _r15_beneficiario_nuevo_monto_alto, "verificar"),
    Regla("R16_beneficiario_nuevo_credenciales", "07_nuevos_beneficiarios", "Beneficiario nuevo + cambio credenciales <48h", _r16_beneficiario_nuevo_credenciales, "bloquear"),
    Regla("R17_multiples_beneficiarios_nuevos", "07_nuevos_beneficiarios", ">=3 beneficiarios nuevos en el mismo día", _r17_multiples_beneficiarios_nuevos, "marcar_revision"),
]


class SenalDisparada(NamedTuple):
    regla_id: str
    politica_fuente: str
    descripcion: str
    accion: str


def evaluar(transaccion: dict) -> list[SenalDisparada]:
    """Corre el catálogo completo contra una transacción y devuelve las
    señales que dispararon (condición == True)."""
    disparadas = []
    for regla in CATALOGO:
        if regla.condicion(transaccion):
            disparadas.append(
                SenalDisparada(regla.id, regla.politica_fuente, regla.descripcion, regla.accion)
            )
    return disparadas
