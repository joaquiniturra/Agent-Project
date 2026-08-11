"""
Capa de razonamiento LLM: la parte del análisis que el motor de reglas
(reglas.py) no puede resolver con aritmética.

Son DOS llamadas a Bedrock, separadas a propósito (ver hallazgo del día 3:
en una primera versión de este archivo, una sola llamada mezclaba todo, y
al mostrarle al modelo las señales que el código ya había disparado antes
de pedirle el juicio de "imposible travel", el modelo se dejaba influir
por eso -- efecto ancla -- y en una corrida llegó a decir que un vuelo
Santiago-Ciudad de México "es viable en 2.5 horas", que es falso):

  1. `_evaluar_imposible_travel`: juicio geográfico AISLADO -- no ve las
     señales de código, no ve nada más que la política de geolocalización
     y una referencia de tiempos de vuelo reales, recuperadas por FILTRO
     DE METADATA (no búsqueda semántica: acá sabemos exactamente qué
     archivo necesitamos, así que pedirlo directo es más confiable que
     esperar que el retriever lo encuentre por similitud).
  2. `_generar_contexto_y_justificacion`: la síntesis final -- lee el
     campo `descripcion` por contexto no estructurado y redacta la
     justificación, ahora sí viendo todo (señales de código + resultado
     del paso 1).

Pila usada acá (todo nuevo respecto al día 2):
  - ChatBedrockConverse: wrapper de LangChain sobre la Converse API de
    Bedrock (interfaz unificada de AWS para chat + tool use, independiente
    de qué familia de modelo esté detrás).
  - with_structured_output(): fuerza al modelo a devolver un objeto que
    cumple el schema Pydantic de abajo, vía tool calling -- no confiamos
    en que el modelo "seguirá el formato" en texto libre.
  - El retriever/vectorstore de Chroma del día 2, reutilizado tal cual.
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from langchain_aws import BedrockEmbeddings, ChatBedrockConverse
from langchain_chroma import Chroma
from pydantic import BaseModel, Field

from razonamiento.reglas import SenalDisparada, evaluar

AWS_REGION = "us-east-1"
EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
# Inference profile de Bedrock (no un model id pelado) -- confirmado
# disponible con `aws bedrock list-inference-profiles`. Haiku porque estas
# tareas (leer pocos chunks + un JSON de transacción, devolver un JSON
# chico) no necesitan el modelo más grande.
CHAT_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

CHROMA_DIR = Path(__file__).resolve().parent.parent / "chroma_db"
COLLECTION_NAME = "politicas_fraude"

ARCHIVOS_GEOLOCALIZACION = ["02_geolocalizacion.md", "09_referencia_tiempos_viaje.md"]


class JuicioImposibleTravel(BaseModel):
    imposible_travel: bool = Field(
        description=(
            "True solo si hay una transacción anterior del mismo cliente en "
            "un país distinto, con poco tiempo de diferencia, y el tiempo "
            "mínimo de vuelo + trámites de aeropuerto (según la referencia "
            "de tiempos de viaje) es MAYOR al tiempo realmente transcurrido. "
            "False en cualquier otro caso, incluyendo cuando no hay país "
            "anterior que comparar."
        )
    )
    evidencia: str = Field(
        description=(
            "Cálculo explícito citando el tiempo de vuelo de referencia "
            "usado y el tiempo transcurrido real, para poder auditar el "
            "juicio después."
        )
    )


class ContextoYJustificacion(BaseModel):
    contexto_adicional_relevante: str = Field(
        default="",
        description=(
            "Cualquier señal de riesgo mencionada en el campo 'descripcion' "
            "de la transacción que no esté ya cubierta por las señales que "
            "se te pasaron como contexto (ni las de código ni el juicio de "
            "imposible travel). Dejar vacío si no hay nada adicional."
        ),
    )
    justificacion_global: str = Field(
        description=(
            "Párrafo breve en español que sintetiza el análisis completo: "
            "señales del motor de reglas + el juicio de imposible travel, "
            "citando qué política respalda cada una."
        )
    )


def _cliente() -> tuple[Chroma, ChatBedrockConverse]:
    embeddings = BedrockEmbeddings(model_id=EMBEDDING_MODEL_ID, region_name=AWS_REGION)
    vectorstore = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )
    llm = ChatBedrockConverse(model_id=CHAT_MODEL_ID, region_name=AWS_REGION, temperature=0)
    return vectorstore, llm


def _formatear_chunks(chunks_con_metadata) -> str:
    return "\n\n".join(
        f"### {meta['politica']} ({meta['archivo']})\n{texto}"
        for texto, meta in chunks_con_metadata
    )


def _evaluar_imposible_travel(
    transaccion: dict, vectorstore: Chroma, llm: ChatBedrockConverse
) -> tuple[bool, str]:
    if not transaccion.get("pais_transaccion_anterior"):
        return False, "No hay transacción anterior en otro país para comparar."

    # Filtro de metadata exacto -- no similitud semántica -- porque ya
    # sabemos con certeza qué documentos necesitamos.
    resultado = vectorstore.get(
        where={"archivo": {"$in": ARCHIVOS_GEOLOCALIZACION}},
        include=["documents", "metadatas"],
    )
    chunks = list(zip(resultado["documents"], resultado["metadatas"]))

    llm_estructurado = llm.with_structured_output(JuicioImposibleTravel)
    prompt = f"""Evaluá ÚNICAMENTE si esta transacción viola la política de
"imposible travel". No evalúes ninguna otra cosa, no opines sobre el
riesgo general de la transacción -- solo esta pregunta geográfica puntual.

Usá el tiempo de vuelo de referencia del documento de abajo, no tu propio
conocimiento de geografía -- el documento es la fuente de verdad.

{_formatear_chunks(chunks)}

Datos del caso:
- País de la transacción anterior: {transaccion['pais_transaccion_anterior']}
- País de esta transacción: {transaccion['pais_transaccion']}
- Tiempo transcurrido entre ambas: {transaccion['tiempo_desde_transaccion_anterior_min']} minutos
- Canal de esta transacción: {transaccion.get('canal')}
"""
    juicio: JuicioImposibleTravel = llm_estructurado.invoke(prompt)
    return juicio.imposible_travel, juicio.evidencia


def _generar_contexto_y_justificacion(
    transaccion: dict,
    senales_codigo: list[SenalDisparada],
    imposible_travel: bool,
    evidencia_travel: str,
    vectorstore: Chroma,
    llm: ChatBedrockConverse,
) -> ContextoYJustificacion:
    query = f"{transaccion.get('descripcion', '')} Canal: {transaccion.get('canal')}."
    chunks_docs = vectorstore.as_retriever(search_kwargs={"k": 6}).invoke(query)
    chunks = [(c.page_content, c.metadata) for c in chunks_docs]

    senales_texto = "\n".join(
        f"- [{s.regla_id}] ({s.politica_fuente}): {s.descripcion} -> acción sugerida: {s.accion}"
        for s in senales_codigo
    ) or "(el motor de reglas no disparó ninguna señal para esta transacción)"

    imposible_travel_texto = (
        f"SÍ aplica: {evidencia_travel}" if imposible_travel else f"NO aplica: {evidencia_travel}"
    )

    transaccion_para_prompt = {k: v for k, v in transaccion.items() if k != "etiqueta_referencia"}

    llm_estructurado = llm.with_structured_output(ContextoYJustificacion)
    prompt = f"""Sos un analista de fraude redactando la síntesis final de una
transacción bancaria sintética. Ya se evaluaron todas las señales -- tu
trabajo es (1) revisar si "descripcion" menciona algo que no esté cubierto
abajo, y (2) redactar la justificación final.

Señales del motor de reglas (código, ya decididas):
{senales_texto}

Juicio de imposible travel (ya evaluado por separado): {imposible_travel_texto}

Políticas relevantes recuperadas para el contexto general del caso:

{_formatear_chunks(chunks)}

Transacción completa (JSON):
{transaccion_para_prompt}
"""
    return llm_estructurado.invoke(prompt)


def evaluar_con_llm(transaccion: dict) -> tuple[list[SenalDisparada], str]:
    """
    Devuelve (señales_llm, justificacion_global).
    señales_llm sigue el mismo tipo SenalDisparada que usa reglas.py, para
    que decision.py pueda combinarlas con las del motor de reglas sin
    tratamiento especial.
    """
    vectorstore, llm = _cliente()
    senales_codigo = evaluar(transaccion)

    imposible_travel, evidencia_travel = _evaluar_imposible_travel(transaccion, vectorstore, llm)

    resultado = _generar_contexto_y_justificacion(
        transaccion, senales_codigo, imposible_travel, evidencia_travel, vectorstore, llm
    )

    senales_llm = []
    if imposible_travel:
        senales_llm.append(
            SenalDisparada(
                regla_id="LLM_imposible_travel",
                politica_fuente="02_geolocalizacion",
                descripcion=evidencia_travel,
                accion="bloquear",
            )
        )

    return senales_llm, resultado.justificacion_global
