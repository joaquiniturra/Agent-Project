"""
Pipeline de ingesta: documentos de política de fraude -> embeddings (Titan) -> Chroma.

Flujo conceptual (esto es la "Capa de Contexto" del RAG):
  1. Cargar cada .md de data/politicas/ como un Document de LangChain.
  2. Trocear (chunking) cada documento en fragmentos manejables. Esto importa
     porque el LLM, al razonar sobre una transacción, no necesita el documento
     entero -- necesita el fragmento específico que responde a la pregunta
     ("¿aplica la política de velocidad aquí?"). Chunks más chicos = retrieval
     más preciso, pero con riesgo de perder contexto si se cortan mal.
  3. Generar un embedding (vector) por chunk usando Titan Embed v2 en Bedrock.
     El embedding es lo que permite buscar por *significado* en vez de por
     palabras exactas -- así una consulta como "compra grande sin historial"
     puede encontrar el chunk de "montos altos" aunque no comparta palabras.
  4. Guardar chunk + embedding + metadata en Chroma, persistido en disco local
     (./chroma_db) para no tener que re-embeber cada vez que corremos el agente.
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # levanta AWS_PROFILE desde .env, para no depender de exportarlo a mano

from langchain_aws import BedrockEmbeddings
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

# --- Configuración ---
# Región donde confirmamos que Titan Embed v2 está habilitado para esta cuenta.
AWS_REGION = "us-east-1"
EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"

POLICIES_DIR = Path(__file__).resolve().parent.parent / "data" / "politicas"
CHROMA_DIR = Path(__file__).resolve().parent.parent / "chroma_db"
COLLECTION_NAME = "politicas_fraude"

# Chunks chicos porque cada documento de política ya es corto y temático
# (una política por archivo). 500 caracteres captura casi una sección
# completa (## Reglas o ## Contexto de decisión) en un solo chunk, con
# overlap de 80 para no cortar una regla a la mitad entre dos chunks.
CHUNK_SIZE = 500
CHUNK_OVERLAP = 80


def cargar_documentos() -> list[Document]:
    """Lee cada .md de politicas/ y lo convierte en un Document con metadata."""
    documentos = []
    for path in sorted(POLICIES_DIR.glob("*.md")):
        texto = path.read_text(encoding="utf-8")
        # El título de la política es la primera línea del markdown (# Título).
        titulo = texto.splitlines()[0].lstrip("# ").strip()
        documentos.append(
            Document(
                page_content=texto,
                metadata={"archivo": path.name, "politica": titulo},
            )
        )
    return documentos


def trocear(documentos: list[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        # Prioriza cortar en saltos de sección/párrafo antes que a mitad de
        # una oración, para que cada chunk siga siendo legible por sí solo.
        separators=["\n## ", "\n\n", "\n", " ", ""],
    )
    return splitter.split_documents(documentos)


def main() -> None:
    documentos = cargar_documentos()
    print(f"Documentos de política cargados: {len(documentos)}")

    chunks = trocear(documentos)
    print(f"Chunks generados: {len(chunks)}")
    for i, chunk in enumerate(chunks):
        print(f"  [{i}] ({chunk.metadata['politica']}) {len(chunk.page_content)} chars")

    # BedrockEmbeddings llama a bedrock-runtime InvokeModel por cada texto
    # que le pidamos embeber. Usa las credenciales del entorno (aws configure),
    # las mismas que ya validamos con `aws sts get-caller-identity`.
    embeddings = BedrockEmbeddings(
        model_id=EMBEDDING_MODEL_ID,
        region_name=AWS_REGION,
    )

    # from_documents NO reemplaza una colección existente -- le agrega los
    # chunks nuevos a los que ya había. Corrido dos veces sin este reset,
    # termina duplicando cada chunk (lo verificamos: 34 originales dos
    # veces + 5 nuevos = 73 vectores en vez de 39). reset_collection() borra
    # la colección antes de recrearla, para que correr este script muchas
    # veces dé siempre el mismo resultado (idempotencia real).
    vectorstore = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )
    vectorstore.reset_collection()
    vectorstore.add_documents(chunks)

    total = vectorstore._collection.count()
    print(f"\nIngesta completa. Vectores en la colección '{COLLECTION_NAME}': {total}")
    print(f"Persistido en: {CHROMA_DIR}")


if __name__ == "__main__":
    main()
