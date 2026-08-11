"""
Script de prueba: confirma que el retrieval sobre Chroma funciona antes de
construir la capa de razonamiento (día 3). No usa el LLM todavía -- solo
similitud de embeddings, para aislar y validar esta capa por separado.
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from langchain_aws import BedrockEmbeddings
from langchain_chroma import Chroma

AWS_REGION = "us-east-1"
EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
CHROMA_DIR = Path(__file__).resolve().parent.parent / "chroma_db"
COLLECTION_NAME = "politicas_fraude"

# Preguntas de prueba pensadas para mapear directo a una política distinta
# cada una, para verificar que el retriever no las mezcla.
PREGUNTAS_PRUEBA = [
    "El cliente compró en dos países distintos con pocas horas de diferencia, ¿qué hago?",
    "¿Cuándo se considera reconocido un dispositivo?",
    "Un cliente transfirió dinero a una cuenta nueva justo después de cambiar su contraseña.",
    "¿Se puede bloquear una transacción solo por ser de madrugada?",
]


def main() -> None:
    embeddings = BedrockEmbeddings(model_id=EMBEDDING_MODEL_ID, region_name=AWS_REGION)
    vectorstore = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )

    # k=4 en vez de k=2: la búsqueda semántica no siempre pone el chunk más
    # relevante en el primer lugar (dos chunks pueden compartir estructura o
    # vocabulario -- ej. "bloquear", "transacción" -- sin ser del mismo tema).
    # Preferimos más recall acá; el filtrado fino de qué chunk es realmente
    # aplicable lo hará el LLM en la capa de razonamiento (día 3), no el
    # retriever por sí solo.
    retriever = vectorstore.as_retriever(search_kwargs={"k": 4})

    for pregunta in PREGUNTAS_PRUEBA:
        print("=" * 80)
        print(f"PREGUNTA: {pregunta}")
        resultados = retriever.invoke(pregunta)
        for r in resultados:
            print(f"\n  -> política: {r.metadata['politica']} ({r.metadata['archivo']})")
            print(f"     {r.page_content[:200].strip()}...")
        print()


if __name__ == "__main__":
    main()
