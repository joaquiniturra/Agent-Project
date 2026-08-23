"""
=========================================================================
Lo que viaja entre agentes. El "A2A" en chico.
=========================================================================

Cuando había un solo agente, no hacía falta este archivo: todo vivía en la
misma conversación y el modelo se acordaba de lo anterior. Con tres, cada
traspaso es una frontera, y en una frontera hay que declarar **qué cruza y
con qué forma**.

POR QUÉ PYDANTIC Y NO UN DICT
-----------------------------
Un dict suelto funciona hasta que alguien escribe `requiere_profundizacio`
sin la n final y el sistema, en vez de fallar, decide que no hay que
profundizar. Un modelo Pydantic falla al construirse, ruidosamente, en el
momento y en el lugar correctos.

Y hay una razón más importante: estos modelos son también el **schema que
ve el LLM** cuando le pedimos salida estructurada. O sea que este archivo
define dos cosas a la vez -- el contrato entre módulos y el formulario que
el modelo tiene que llenar. Que sean el mismo objeto es lo que impide que
se separen con el tiempo.

LA DECISIÓN DE DISEÑO MÁS IMPORTANTE DE ACÁ
-------------------------------------------
Fijate en `VeredictoTriage.nivel_percibido`: usa la escala
bajo/medio/alto, que **no es** la escala de acciones del sistema
(aprobar / marcar_revision / verificar / bloquear).

Eso es a propósito. El triage es un LLM opinando, y su opinión no puede
ser confundible con una acción. Si usara las mismas palabras, tarde o
temprano alguien escribiría `resultado["accion"] = veredicto.nivel` y
nadie lo notaría en la revisión. **Vocabularios distintos para cosas
distintas: es más barato que un test.**

La acción final la sigue produciendo `decidir()` en
`razonamiento/decision.py`, siempre, en los dos caminos.

QUÉ PUEDE Y QUÉ NO PUEDE HACER CADA AGENTE
------------------------------------------
  triage        emite una opinión y un flag. NO emite acciones.
  orquestador   lee el flag y decide si delega. Es código, no un LLM.
  investigador  emite SEÑALES NUEVAS, no un veredicto. `decidir()` las
                recalcula junto con las de las reglas.

Ese último punto es el que permite que profundizar cambie el resultado
final sin que ningún LLM decida una acción: el investigador aporta
evidencia con forma de señal, y el código vuelve a resolver. Es
exactamente el patrón que ya usa `evaluar_con_llm` cuando devuelve
`LLM_imposible_travel`, aplicado un nivel más arriba.
=========================================================================
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

# Las cuatro acciones del sistema. Se importan de un solo lugar para que
# nadie las vuelva a escribir a mano en un cuarto archivo.
Accion = Literal["aprobar", "marcar_revision", "verificar", "bloquear"]

# La escala del triage. Deliberadamente distinta de `Accion` (ver arriba).
Nivel = Literal["bajo", "medio", "alto"]


# =====================================================================
# HOP 1 — orquestador → triage
# =====================================================================


class PayloadTriage(BaseModel):
    """Todo lo que el triage va a ver. Nada más que esto.

    El aislamiento de este agente no es una instrucción en su prompt: es
    que este objeto no contiene ninguna herramienta ni ninguna forma de
    pedir más datos. Lo que no está acá, el triage no lo tiene.

    Incluye los campos del caso porque el triage tiene que poder razonar
    sobre convergencia de señales -- pero no incluye `etiqueta_referencia`,
    que es la respuesta correcta guardada para el eval. Si el modelo la
    viera, dejaría de evaluar y empezaría a copiar.
    """

    id_transaccion: str
    campos_caso: dict = Field(
        description="Campos de la transacción, sin la etiqueta de referencia"
    )
    senales_de_reglas: list[dict] = Field(
        description="Señales que ya disparó el motor determinístico"
    )
    accion_preliminar: Accion = Field(
        description="Lo que decidió el código solo con reglas, antes de cualquier LLM"
    )


class VeredictoTriage(BaseModel):
    """Salida estructurada del triage. Esto es lo que el LLM tiene que llenar.

    Las descripciones de cada campo NO son documentación para nosotros: son
    lo que el modelo lee para saber qué poner. Un texto vago acá produce un
    campo mal llenado, no un error.
    """

    nivel_percibido: Nivel = Field(
        description=(
            "Tu lectura del riesgo. NO es una acción del sistema: es tu opinión "
            "sobre la gravedad, en escala bajo/medio/alto."
        )
    )
    requiere_profundizacion: bool = Field(
        description=(
            "True si este caso necesita que alguien mire los datos crudos y las "
            "políticas para resolverlo. False si con las señales que ya hay alcanza."
        )
    )
    motivo: str = Field(
        description=(
            "Por qué. Si pedís profundización, decí concretamente QUÉ habría que "
            "mirar. Una o dos frases."
        )
    )
    convergencia: list[str] = Field(
        default_factory=list,
        description=(
            "Combinaciones de señales que juntas significan más que por separado. "
            "Vacío si no ves ninguna."
        ),
    )


# =====================================================================
# HOP 2 — orquestador → investigador (solo si el flag lo pide)
# =====================================================================


class PedidoInvestigacion(BaseModel):
    """El encargo. Incluye el motivo del triage para que el investigador
    sepa qué se le pidió mirar y no arranque de cero.

    Fijate que NO viaja el objeto `VeredictoTriage` entero: viaja el
    motivo. Es una decisión chica con consecuencias -- cuanto menos
    contexto cruza la frontera, menos posibilidades hay de que el segundo
    agente se ancle en la conclusión del primero en vez de mirar los datos.

    Pero ojo con aplicar esa idea de más, porque ya me pasó: la primera
    versión de este contrato tampoco mandaba `senales_ya_disparadas`, y el
    investigador -- al que se le pide justamente que encuentre lo que las
    reglas NO vieron -- no tenía forma de saber qué habían visto. Resultado:
    reportaba R12 y R17 como hallazgos propios.

    La distinción que me faltaba: **una conclusión ajena ancla, un dato
    ajeno informa.** El veredicto del triage es lo primero y se recorta; las
    señales de las reglas son lo segundo y tienen que cruzar.
    """

    id_transaccion: str
    motivo_del_pedido: str
    accion_preliminar: Accion
    senales_ya_disparadas: list[dict] = Field(
        default_factory=list,
        description="Lo que el motor de reglas YA detectó. No lo repitas como hallazgo.",
    )


class SenalNueva(BaseModel):
    """Una señal que el investigador encontró y las reglas no podían ver.

    Tiene la misma forma que `SenalDisparada` de `reglas.py` a propósito:
    así `decidir()` la consume sin traducción y sin saber que vino de un
    LLM. La capa de decisión no distingue el origen de una señal, solo su
    severidad -- que es justo lo que la hace auditable.
    """

    regla_id: str = Field(
        description="Identificador corto, en mayúsculas, con prefijo INV_. Ej: INV_beneficiario_reciente"
    )
    politica_fuente: str = Field(
        description="Archivo de política que respalda esta señal. Si no hay ninguno, no inventes la señal."
    )
    descripcion: str = Field(description="Qué encontraste, en una frase, con el dato concreto")

    # NO hay campo de acción ni de severidad, y es a propósito.
    #
    # La primera versión sí lo tenía, y el resultado fue que el mismo caso
    # daba `verificar` en una corrida y `bloquear` en otra: el modelo elegía
    # la severidad de su propio hallazgo y `decidir()` tomaba el máximo, así
    # que el LLM terminaba fijando la acción final por la puerta de atrás.
    #
    # El patrón correcto ya estaba en el repo: en `razonamiento_llm.py` el
    # modelo devuelve un BOOLEANO (`imposible_travel: bool`) y el
    # `accion="bloquear"` está escrito en Python. **El modelo detecta la
    # condición, el código asigna la consecuencia.**
    #
    # Sacar el campo es más fuerte que pedir por prompt que no lo use: no se
    # puede elegir algo que no existe en el schema.


class HallazgoInvestigador(BaseModel):
    """Salida estructurada del investigador.

    NO tiene un campo de acción ni de nivel. Es intencional: el
    investigador aporta evidencia, no conclusiones. Que el nivel final
    suba o no lo resuelve `decidir()` recalculando con estas señales.
    """

    senales_nuevas: list[SenalNueva] = Field(
        default_factory=list,
        description="Vacío si no encontraste nada que las reglas no hubieran visto ya",
    )
    evidencia: list[str] = Field(
        default_factory=list,
        description="Citas textuales de política, con el archivo del que salieron",
    )
    resumen: str = Field(description="Qué mirasteis y qué concluís, en dos o tres frases")

    # Bedrock a veces devuelve `null` en vez de `[]` para una lista vacía, y
    # Pydantic lo rechaza aunque haya default. Normalizar acá es más barato
    # que descubrirlo con un ValidationError a mitad de un lote.
    @field_validator("senales_nuevas", "evidencia", mode="before")
    @classmethod
    def _null_es_lista_vacia(cls, v):
        return v if v is not None else []


# =====================================================================
# EL REGISTRO — un renglón por hop, no uno por caso
# =====================================================================


class TrazaHop(BaseModel):
    """Un paso de un caso a través del sistema.

    Por qué un registro por hop y no uno por caso: con tres agentes, "por
    qué salió esto" deja de ser una pregunta con una sola respuesta. Si
    guardáramos solo el resultado final, no habría forma de distinguir
    "el triage no escaló" de "el investigador corrió y no encontró nada"
    -- dos situaciones con el mismo output y arreglos opuestos.

    `id_correlacion` es lo que vuelve a atar todos los hops de un mismo
    caso. Sin él, tres archivos de log son tres archivos de log.
    """

    id_correlacion: str
    id_transaccion: str
    hop: Literal["reglas", "triage", "orquestador", "investigador", "decision"]
    prompt_sha: str | None = None
    modelo: str | None = None
    entrada: dict | None = None
    salida: dict | None = None
    duracion_s: float | None = None
    estado: Literal["ok", "error", "omitido"] = "ok"
    error: str | None = None
    ts: str | None = None
