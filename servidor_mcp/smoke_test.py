"""
Prueba de humo del servidor MCP: levanta el servidor como subproceso y le
habla el protocolo de verdad.

Por qué no basta con importar las funciones y llamarlas: eso probaría la
lógica de negocio, que ya funcionaba en el día 3. Lo nuevo del día 4 es la
*capa de protocolo* -- que el handshake cierre, que los JSON Schema se
generen bien desde los type hints, que los argumentos crucen serializados y
que la respuesta vuelva estructurada. Nada de eso se ejercita llamando la
función directo en el mismo proceso.

`stdio_client` hace exactamente lo que hará Claude Desktop: lanza
`python -m servidor_mcp.server` como subproceso y se conecta a su stdin y
stdout. Si esto pasa, cualquier cliente MCP funciona.

Es async porque MCP es bidireccional por diseño: el servidor puede mandarle
cosas al cliente sin que se las pidan (progreso, logs, elicitación). Eso no
se modela con llamadas bloqueantes, así que el SDK entero es asyncio.

Uso:  python -m servidor_mcp.smoke_test
      python -m servidor_mcp.smoke_test --con-bedrock   (además llama al LLM, gasta ~2 invocaciones)
"""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client

RAIZ = Path(__file__).resolve().parent.parent


async def main(con_bedrock: bool) -> int:
    parametros = StdioServerParameters(
        command=sys.executable,
        args=["-m", "servidor_mcp.server"],
        cwd=str(RAIZ),
    )

    async with stdio_client(parametros) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            print("== 1. Catálogo publicado por el servidor ==")
            tools = (await session.list_tools()).tools
            for t in tools:
                anotaciones = t.annotations
                solo_lectura = getattr(anotaciones, "read_only_hint", None)
                print(f"  - {t.name}  (read_only_hint={solo_lectura})")
                print(f"      params: {sorted(t.input_schema.get('properties', {}))}")
            nombres = {t.name for t in tools}
            assert nombres == {"consultar_politica", "evaluar_transaccion"}, nombres

            print("\n== 2. consultar_politica (RAG, sin LLM) ==")
            r = await session.call_tool(
                "consultar_politica",
                {"pregunta": "¿Cuándo se bloquea una transacción por monto alto?", "k": 2},
            )
            datos = r.structured_content
            assert not r.is_error, r.content
            for frag in datos["fragmentos"]:
                print(f"  -> {frag['politica']} ({frag['archivo']})")
                print(f"     {frag['texto'][:110]}...")
            assert datos["fragmentos"], "el retrieval no devolvió nada"

            print("\n== 3. evaluar_transaccion con argumentos inválidos ==")
            r = await session.call_tool("evaluar_transaccion", {})
            print(f"  is_error={r.is_error} (esperado: True)")
            assert r.is_error, "debería rechazar cuando no se pasa ni id ni transacción"

            if not con_bedrock:
                print("\n(salteando la evaluación completa; usá --con-bedrock para correrla)")
                return 0

            print("\n== 4. evaluar_transaccion end-to-end (reglas + Bedrock + decisión) ==")
            r = await session.call_tool("evaluar_transaccion", {"id_transaccion": "TXN-003"})
            assert not r.is_error, r.content
            datos = r.structured_content
            print(json.dumps(datos, ensure_ascii=False, indent=2)[:900])

            esperado = _etiqueta_referencia("TXN-003")
            marca = "OK" if datos["accion_final"] == esperado else "MISMATCH"
            print(f"\n  accion_final={datos['accion_final']}  referencia={esperado}  [{marca}]")
            return 0


def _etiqueta_referencia(tx_id: str) -> str:
    data = json.loads((RAIZ / "data" / "casos_fraude.json").read_text(encoding="utf-8"))
    for caso in data["casos"]:
        if caso["id_transaccion"] == tx_id:
            return caso["etiqueta_referencia"]["accion"]
    raise ValueError(tx_id)


if __name__ == "__main__":
    sys.exit(asyncio.run(main("--con-bedrock" in sys.argv)))
