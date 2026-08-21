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

import threading

from botocore.config import Config
from langchain_aws import BedrockEmbeddings, ChatBedrockConverse
from langchain_chroma import Chroma

AWS_REGION = "us-east-1"

# ---------------------------------------------------------------------
# Configuración del cliente HTTP hacia Bedrock
# ---------------------------------------------------------------------
# Por qué existe esto: boto3 mantiene un pool de conexiones reutilizables
# y su default es 10. Mientras las herramientas se llamaban de a una eso
# sobraba. Pero un agente puede decidir llamar la misma tool 18 veces en
# paralelo -- y como cada evaluación hace 2 llamadas a Bedrock, eso son 36
# conexiones simultáneas contra un pool de 10. Las que no entran se
# descartan y la llamada falla.
#
# La lección general: cuando delegás el loop a un framework, delegás
# también sus decisiones de concurrencia. Tus herramientas ya no pueden
# asumir que las llaman de a una.
#
# `retries` adaptive: aparte del pool, Bedrock sí puede throttlear de
# verdad. El modo adaptive reintenta con backoff y va bajando el ritmo
# solo, en vez de fallar al primer 429.
BOTO_CONFIG = Config(
    max_pool_connections=50,
    retries={"max_attempts": 5, "mode": "adaptive"},
)

# ---------------------------------------------------------------------
# Límites de concurrencia — viven donde vive el recurso escaso
# ---------------------------------------------------------------------
# Ampliar el pool de arriba no arregla el problema de fondo, solo mueve la
# pared más atrás: con 36 pedidos simultáneos, Bedrock throttlea de verdad
# (hay una cuota de requests por minuto en la cuenta) y Chroma tira errores
# raros porque es un cliente local con estado compartido y no tolera que lo
# llamen desde varios hilos.
#
# Estos dos candados se declaran acá, junto a los clientes que protegen, y
# no en quien los usa: si estuvieran en cada llamador habría uno por
# módulo, y N candados distintos sobre el mismo recurso no protegen nada.
#
#   LIMITE_BEDROCK: semáforo, deja pasar 4 a la vez.
#   LOCK_CHROMA: lock, deja pasar 1. Chroma no admite concurrencia y las
#   consultas son locales y rápidas, así que serializar no cuesta casi nada.
LIMITE_BEDROCK = threading.Semaphore(4)
LOCK_CHROMA = threading.Lock()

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
    embeddings = BedrockEmbeddings(
        model_id=EMBEDDING_MODEL_ID, region_name=AWS_REGION, config=BOTO_CONFIG
    )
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
    return ChatBedrockConverse(
        model_id=CHAT_MODEL_ID,
        region_name=AWS_REGION,
        temperature=0,
        config=BOTO_CONFIG,
    )
