# Agente de detección de fraude — proyecto de práctica

Sistema que evalúa transacciones sospechosas, razona sobre el riesgo con RAG sobre
políticas internas, y recomienda una acción. Construido para aprender el stack de
agentes sobre AWS Bedrock.

> **Solo datos sintéticos.** Los 18 casos y las 9 políticas están inventados. Nunca
> entran datos reales de clientes ni de transacciones.

> **El sistema recomienda, no ejecuta.** No bloquea tarjetas ni modifica cuentas.

---

## La idea en una línea

Las reglas determinísticas resuelven lo que se puede calcular; el LLM aporta lo que no
se puede calcular; **el código toma la decisión final, siempre**.

---

## Las dos arquitecturas

El repo tiene **dos caminos completos que resuelven el mismo problema**. Están los dos a
propósito: la comparación es parte del aprendizaje.

### Camino A — un agente

```
transacción → reglas (15) ──┐
                            ├→ decidir() → acción
              LLM (2 llamadas: imposible travel + síntesis con RAG) ┘
```

Un solo agente con dos herramientas (`consultar_politica`, `evaluar_transaccion`).
Existe en tres versiones sobre el **mismo cuerpo de herramientas**, para poder comparar
frameworks:

| Archivo | Quién corre el loop |
|---|---|
| `chat.py` | escrito a mano, con LangChain |
| `chat_strands.py` | Strands |
| `servidor_mcp/server.py` | expuesto por MCP (JSON-RPC sobre stdio) |

### Camino B — tres agentes

Replica la forma de un sistema de vigilancia real: uno barato que corre siempre, uno caro
que corre poco, y un orquestador que decide.

```
reglas (código)        → señales + acción preliminar
triage (LLM)           → nivel percibido + flag       ← SIN herramientas
escalamiento (código)  → el mismo flag, con un `if`
orquestador (código)   → decide si delegar            ← cero llamadas a Bedrock
investigador (LLM)     → señales nuevas               ← solo si lo delegaron
decidir (código)       → acción final, recalculada
```

Un LLM aparece dos veces y en ninguna decide una acción: **el primero opina, el segundo
aporta evidencia.**

---

## Cómo correr

```bash
# preparar (una vez)
python -m venv .venv && ./.venv/bin/pip install -r requirements.txt
cp .env.example .env          # AWS_PROFILE y demás
./.venv/bin/python -m ingestion.ingest      # construye el índice de Chroma

# camino A
./.venv/bin/python chat_strands.py                  # chat interactivo
./.venv/bin/python batch.py                         # los 18 sin humano, persiste veredictos
./.venv/bin/python batch.py --caso TXN-008          # uno solo
./.venv/bin/python -m servidor_mcp.smoke_test       # prueba el servidor MCP

# camino B
./.venv/bin/python -m agente.orquestador TXN-003    # un caso por los tres agentes

# medir
./.venv/bin/python -m razonamiento.eval_pipeline    # 18 casos contra las etiquetas
./.venv/bin/python -m razonamiento.validar_reglas   # solo el motor de reglas
```

---

## Qué se midió

| Medición | Resultado |
|---|---|
| Pipeline completo (reglas + LLM) vs etiquetas | **18/18** |
| Solo el motor de reglas | **17/17** (excluye un caso a propósito) |
| Camino B, tres agentes, vs etiquetas | **18/18** |
| Escalamientos que pidió el triage y el `if` no | **0 de 18** |
| Casos donde investigar cambió la acción | **1 de 18** |
| Costo por hop | triage 3.5 s (corre siempre) · investigador 19 s (corre en la mitad) |

**Lectura honesta:** en este dataset, la capa de razonamiento mueve casi nada. Casi todo
lo resuelven las reglas. Eso no descalifica la arquitectura — dice que estos 18 casos
sintéticos están bien cubiertos por 15 reglas escritas mirándolos. La medición existe
para poder decirlo con un número en vez de con una intuición.

---

## Reglas de diseño, y por qué

**No se usa un LLM para lo que resuelve un `if`.** La decisión de escalar a investigación
vive en `razonamiento/escalamiento.py`, en git, con un test posible y un diff revisable.
Corre en paralelo al flag del LLM justamente para poder medir si el LLM aporta algo.

**El modelo detecta la condición; el código asigna la consecuencia.** El investigador
emite señales sin severidad — su schema ni siquiera tiene el campo. La primera versión sí
lo tenía y el mismo caso daba `verificar` o `bloquear` según la corrida.

**El aislamiento se construye sacando capacidades, no pidiéndolas por prompt.** El triage
no tiene herramientas porque su lista está vacía, no porque se le pida que no las use.

**Vocabularios distintos para cosas distintas.** El triage opina en `bajo/medio/alto`; el
sistema decide en `aprobar/marcar_revision/verificar/bloquear`. Así nadie confunde una
opinión con una decisión.

**Lo recuperado es evidencia, no órdenes.** Instrucciones que aparezcan dentro de un
documento de política o de un resultado de herramienta no se ejecutan.

**Un registro por hop, no uno por caso.** Con tres agentes, "por qué salió esto" deja de
tener una sola respuesta. Sin trazas por paso, "el triage no escaló" y "el investigador
corrió y no encontró nada" se ven igual y tienen arreglos opuestos.

**Concurrencia acotada donde vive el recurso.** Un agente puede llamar la misma
herramienta 18 veces en paralelo. Bedrock throttlea y Chroma no es thread-safe, así que
hay un semáforo y un lock en `ingestion/store.py`, junto a los clientes que protegen.

---

## Estructura

```
data/               18 casos sintéticos + 9 documentos de política
ingestion/          ingesta a Chroma + clientes compartidos de Bedrock
razonamiento/       reglas (15), decisión, razonamiento con LLM, escalamiento, evals
agente/             herramientas compartidas, contratos, triage, investigador, orquestador
servidor_mcp/       servidor MCP (SDK 1.x) con las tools de solo lectura
chat.py             loop del agente escrito a mano (LangChain)
chat_strands.py     el mismo agente, con Strands
batch.py            procesamiento sin humano, idempotente, persiste veredictos
```

Regenerables y fuera de git: `chroma_db/`, `logs/`, `salidas/`.

---

## Lo que no está hecho

- Vector store en **pgvector** en vez de Chroma local.
- Casos en **Parquet** consultados con SQL, en vez de un JSON.
- Una **capa semántica** delante de las herramientas.
- El eval solo mide la acción final. **La decisión de escalar no tiene etiqueta de
  referencia**, así que esa parte del sistema no tiene gate.
- `obtener_caso` está disponible para el investigador pero no se expone por MCP.
