"""
Acceso compartido al índice de Chroma y al cliente de Bedrock.

Por qué aparece este archivo recién en el día 4: hasta ahora cada script
(ingest.py, consultar.py, razonamiento_llm.py) construía su propio cliente
y repetía las mismas cuatro constantes. Eso era aceptable porque cada uno
corría una vez y moría.

El servidor MCP rompe esa premisa: es un proceso *largo* que atiende muchas
llamadas seguidas. Reabrir la base sqlite de Chroma y reconstruir el
cliente de Bedrock en cada tool call es trabajo desperdiciado en cada
invocación.

`@lru_cache` sobre una función sin argumentos es el patrón mínimo de
singleton perezoso en Python: la primera llamada construye el objeto y lo
guarda; las siguientes devuelven exactamente el mismo. No hace falta una
clase, ni una variable global, ni un `if _cliente is None`. "Perezoso"
importa acá: si construyéramos el cliente al importar el módulo, importar
este archivo en un test ya exigiría credenciales AWS válidas.
"""

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # AWS_PROFILE y demás salen del .env, no de exportarlos a mano

# Chroma manda telemetría de uso a un servicio externo por defecto. En un
# proyecto de banca eso es exactamente el tipo de salida de datos no
# declarada que no queremos, aunque acá los datos sean sintéticos. Se apaga
# vía variable de entorno y tiene que estar seteada ANTES de importar
# chromadb, porque se lee al construir la configuración del módulo.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from langchain_aws import BedrockEmbeddings, ChatBedrockConverse
from langchain_chroma import Chroma

AWS_REGION = "us-east-1"
EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
# Inference profile de Bedrock (no un model id pelado). Haiku porque las
# tareas de razonamiento son chicas: leer pocos chunks y devolver un JSON.
CHAT_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

RAIZ = Path(__file__).resolve().parent.parent
CHROMA_DIR = RAIZ / "chroma_db"
COLLECTION_NAME = "politicas_fraude"


@lru_cache(maxsize=1)
def obtener_vectorstore() -> Chroma:
    if not CHROMA_DIR.exists():
        raise RuntimeError(
            f"No existe el índice en {CHROMA_DIR}. Corré primero: "
            "python -m ingestion.ingest"
        )
    embeddings = BedrockEmbeddings(model_id=EMBEDDING_MODEL_ID, region_name=AWS_REGION)
    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )


@lru_cache(maxsize=1)
def obtener_llm() -> ChatBedrockConverse:
    # temperature=0 no garantiza determinismo, pero minimiza la varianza
    # entre corridas: en una decisión auditable no queremos que el mismo
    # caso dé distinta justificación cada vez.
    return ChatBedrockConverse(model_id=CHAT_MODEL_ID, region_name=AWS_REGION, temperature=0)
