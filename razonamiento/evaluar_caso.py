"""
Orquesta el pipeline completo para un caso puntual:

  motor de reglas (código) + razonamiento LLM (Bedrock + RAG)
        -> decision.py (máximo de severidad + escalamiento)
        -> resultado final con justificación

Uso: python -m razonamiento.evaluar_caso TXN-003
"""

import json
import sys
from pathlib import Path

from razonamiento.decision import decidir
from razonamiento.razonamiento_llm import evaluar_con_llm

CASOS_PATH = Path(__file__).resolve().parent.parent / "data" / "casos_fraude.json"


def cargar_caso(tx_id: str) -> dict:
    data = json.loads(CASOS_PATH.read_text(encoding="utf-8"))
    for caso in data["casos"]:
        if caso["id_transaccion"] == tx_id:
            return caso
    raise ValueError(f"No existe el caso {tx_id}")


def main() -> None:
    if len(sys.argv) != 2:
        print("Uso: python -m razonamiento.evaluar_caso <TXN-ID>")
        sys.exit(1)

    tx_id = sys.argv[1]
    caso = cargar_caso(tx_id)
    esperado = caso.get("etiqueta_referencia", {}).get("accion")

    print(f"Evaluando {tx_id}: {caso['descripcion']}\n")

    senales_llm, justificacion = evaluar_con_llm(caso)
    resultado = decidir(caso, senales_llm=senales_llm)

    print("Señales disparadas:")
    for s in resultado["senales_disparadas"]:
        print(f"  [{s.regla_id}] ({s.politica_fuente}): {s.descripcion} -> {s.accion}")
    if not resultado["senales_disparadas"]:
        print("  (ninguna)")

    if resultado["escalamiento_horario_aplicado"]:
        print("\n(escalado un nivel por combinación con horario inusual)")

    print(f"\nJustificación del LLM:\n  {justificacion}")

    print(f"\nAcción final: {resultado['accion_final']}")
    if esperado:
        marca = "OK" if resultado["accion_final"] == esperado else "MISMATCH"
        print(f"Etiqueta de referencia: {esperado}  [{marca}]")


if __name__ == "__main__":
    main()
