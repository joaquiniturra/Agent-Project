"""
=========================================================================
¿Este caso hay que mirarlo en profundidad? — la versión de código
=========================================================================

POR QUÉ EXISTE ESTE ARCHIVO
---------------------------
En el diseño, el triage (un LLM) emite un flag `requiere_profundizacion`.
Un council de diseño levantó la objeción, en los cinco mandatos a la vez:
eso es un `if` sobre campos que ya están estructurados, y meterlo en un
prompt lo saca de `git diff` y lo deja sin test posible.

La objeción es correcta y la respuesta NO es elegir uno de los dos.
Corren **los dos**, y se registran los dos. El código es el que manda; el
del LLM se guarda al lado para poder contestar una pregunta que hoy nadie
puede contestar:

    ¿En cuántos de 18 casos el LLM escala distinto que un `if`?

Si la respuesta es "en ninguno", el triage no está aportando y el sistema
puede ser más barato y más auditable sin él. Si es "en varios", hay que
mirar cuáles y por qué: ahí está el valor que las reglas no capturan.

Esa medición es la misma que ya hiciste con el pipeline (el LLM movía 1 de
18 veredictos), aplicada a la capa nueva. Es barata de hacer ahora y
carísima de hacer después, cuando el flag ya esté en producción y nadie
recuerde que hubo alternativa.

QUÉ SIGNIFICA "PROFUNDIZAR" ACÁ
-------------------------------
Ojo con la intuición fácil: profundizar NO es "los casos más graves".
Es **los casos que no se resuelven solos**. Un bloqueo con tres señales
convergentes está resuelto; no hay nada que investigar. Una aprobación
limpia tampoco. Lo que hay que mirar es la zona gris: los casos donde la
evidencia disponible no alcanza para cerrar.

Por eso la regla excluye los dos extremos y deja pasar el medio. Un
diseño que escalara "los graves" gastaría la capacidad cara justo donde
menos falta hace.

LA REGLA, EN UNA FRASE
----------------------
No se profundiza si el caso está resuelto por los dos extremos -- limpio
sin señales, o bloqueado con evidencia convergente. Todo lo demás sí.
=========================================================================
"""

from __future__ import annotations

from razonamiento.decision import ORDEN_SEVERIDAD
from razonamiento.reglas import SenalDisparada

# Versión de este criterio. Se registra en la traza junto a cada decisión,
# igual que el `prompt_sha` del lado del LLM: si el criterio cambia, los
# resultados viejos son de otro sistema y hay que poder distinguirlos.
VERSION_REGLA = "escalamiento-v1"

# Cuántas señales convergentes alcanzan para considerar un bloqueo
# resuelto. Vive acá, como constante con nombre, y no como un `2` suelto
# adentro de un `if`: así cambiarlo es un diff de una línea que se ve en
# una revisión.
SENALES_PARA_BLOQUEO_RESUELTO = 2


def requiere_profundizacion(
    accion_preliminar: str, senales: list[SenalDisparada]
) -> tuple[bool, str]:
    """Devuelve (si_profundizar, motivo).

    El motivo se devuelve siempre, incluso cuando la respuesta es "no".
    Un "no" sin motivo es indistinguible de un caso que nunca se evaluó, y
    esa ambigüedad es exactamente la que hace imposible auditar después
    por qué un caso no se miró.
    """
    if accion_preliminar == "aprobar" and not senales:
        return False, "caso limpio: ninguna señal disparada, nada que investigar"

    if (
        accion_preliminar == "bloquear"
        and len(senales) >= SENALES_PARA_BLOQUEO_RESUELTO
    ):
        return False, (
            f"bloqueo con {len(senales)} señales convergentes: la evidencia "
            "ya alcanza, profundizar no cambiaría la acción"
        )

    return True, (
        f"zona gris: acción preliminar '{accion_preliminar}' con "
        f"{len(senales)} señal(es); la evidencia disponible no cierra el caso"
    )


def severidad_de_hallazgo(accion_preliminar: str) -> str:
    """Cuánto vale una señal que encontró el investigador. LA ASIGNA EL CÓDIGO.

    Por qué existe esta función y no un campo en el schema del modelo: la
    primera versión dejaba que el investigador eligiera la severidad de su
    propio hallazgo. El mismo caso salía `verificar` en una corrida y
    `bloquear` en otra -- o sea, el LLM fijaba la acción final por la puerta
    de atrás, y encima de forma inestable.

    El criterio: **un hallazgo sube exactamente un nivel.** El modelo aporta
    el hecho de que hay algo nuevo; cuánto pesa ese algo lo decide este
    archivo, que está en git y se puede revisar en un diff.

    Es el mismo mecanismo que ya usa `decision.py` para el escalamiento por
    horario inusual, y la misma división que usa `razonamiento_llm.py`, donde
    el modelo devuelve un booleano y el `accion="bloquear"` está escrito en
    Python.

    LIMITACIÓN CONOCIDA: un hallazgo que en rigor justificara subir dos
    niveles se queda corto. En este dataset no aparece ninguno. Si aparece,
    el arreglo es acá, en una línea, y queda en el historial -- que es
    exactamente la propiedad que se compra al sacar el criterio del prompt.
    """
    idx = ORDEN_SEVERIDAD.index(accion_preliminar)
    return ORDEN_SEVERIDAD[min(idx + 1, len(ORDEN_SEVERIDAD) - 1)]
