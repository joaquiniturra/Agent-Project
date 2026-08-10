# Proyecto: Agente de Detección de Fraude (RAG + AWS Bedrock)

## Objetivo
Construir un agente que evalúa transacciones sospechosas usando RAG sobre
políticas de fraude, razona sobre el riesgo, y decide una acción — como
práctica personal antes de comenzar como Ingeniero IA en Banco Itaú
(entro el 17 de agosto), enfocado en el stack que pide el puesto:
AWS Bedrock, AgentCore, MCP, bases vectoriales, LangChain, agentización.

**Regla no negociable: solo datos sintéticos/inventados.** Nunca datos
reales de clientes o transacciones reales.

## Arquitectura (4 capas)
```
Documentos de política (sintéticos) → Embeddings (Bedrock Titan) → Chroma (local)
                                                                        ↓
Transacción → Capa de Contexto (RAG) → Capa de Razonamiento (LLM vía Bedrock,
              explica el porqué) → Capa de Decisión (bloquear/marcar/verificar/
              aprobar) → Capa de Auditoría (log de cada decisión)
```

## Stack técnico
- **Entorno:** Mac local, Claude Code en terminal, Remote Control activado
  para continuar desde el celular.
- **LLM + embeddings:** AWS Bedrock (Claude vía Bedrock, Titan Embeddings).
- **Vector store:** Chroma, local — **NO usar Bedrock Knowledge Bases /
  OpenSearch Serverless**, tiene un mínimo de ~$345/mes incluso sin uso.
- **Orquestación:** LangChain (chain de RAG → agente con herramientas).
- **Protocolo de herramientas:** MCP (servidor propio con 2 tools:
  `consultar_politica`, `evaluar_transaccion`).
- **Despliegue:** Bedrock AgentCore (Runtime + Memory + Observability).
- **Versionado:** git + GitHub (nunca subir credenciales — revisar .gitignore).

## Estado actual
Día 1 (setup) completo: cuenta AWS, IAM user, acceso a modelos habilitado
en Bedrock, AWS CLI configurado, Claude Code instalado, repo en GitHub
creado y clonado localmente.

## Plan de los próximos días
- **Día 2:** Dataset sintético (15-20 casos de fraude + 5-8 documentos de
  política) + pipeline de ingesta a Chroma con embeddings de Titan.
- **Día 3:** Capa de razonamiento (LangChain + Bedrock) que evalúa riesgo
  CON justificación en texto + capa de decisión con reglas simples.
- **Día 4:** Servidor MCP exponiendo `consultar_politica` y
  `evaluar_transaccion`.
- **Día 5:** Desplegar en Bedrock AgentCore, agregar Memory y Observability
  (capa de auditoría).
- **Día 6:** Probar 5-10 transacciones sintéticas de punta a punta.
- **Día 7:** README final con arquitectura + preguntas para el equipo real.

## Cómo trabajar conmigo en este proyecto
- Explica el "por qué" antes de escribir código, no solo el "qué".
- Prioriza que yo entienda cada pieza sobre que el proyecto avance rápido —
  vengo de Data Science, sé Python, pero soy nuevo en este stack específico
  (Bedrock, LangChain, MCP, AgentCore).
- Si algo falla (especialmente credenciales/permisos IAM), explica el error
  en vez de solo arreglarlo.
- Comentarios en el código orientados a explicar el concepto, no solo qué
  hace la línea.

## Primer mensaje sugerido para arrancar el Día 2
"Vamos a empezar el día 2: necesito crear un dataset sintético de casos de
fraude y documentos de política, y montar un pipeline de RAG con Chroma y
embeddings de Bedrock Titan. Guíame paso a paso explicando cada decisión."
