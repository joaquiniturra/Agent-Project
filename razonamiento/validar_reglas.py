"""
Valida el motor de reglas + capa de decisión contra los 18 casos
etiquetados a mano en data/casos_fraude.json.

Importante: el caso TXN-003 (imposible travel) se excluye de esta
validación a propósito -- esa señal todavía no existe (vive en el LLM,
día 3 más tarde), así que sin ella el motor de reglas no tiene forma de
saber que TXN-003 debe bloquearse. Cualquier otra discrepancia sí es una
señal real de que falta una regla o el catálogo está mal escrito.
"""

import json
from pathlib import Path

from razonamiento.decision import decidir

CASOS_PATH = Path(__file__).resolve().parent.parent / "data" / "casos_fraude.json"
EXCLUIDOS_POR_DEPENDER_DEL_LLM = {"TXN-003"}


def main() -> None:
    data = json.loads(CASOS_PATH.read_text(encoding="utf-8"))
    casos = data["casos"]

    aciertos = 0
    evaluados = 0

    for caso in casos:
        tx_id = caso["id_transaccion"]
        if tx_id in EXCLUIDOS_POR_DEPENDER_DEL_LLM:
            print(f"{tx_id}: excluido (depende del LLM, no del motor de reglas)")
            continue

        esperado = caso["etiqueta_referencia"]["accion"]
        resultado = decidir(caso)
        obtenido = resultado["accion_final"]

        evaluados += 1
        ok = obtenido == esperado
        aciertos += ok

        marca = "OK " if ok else "!! "
        print(f"{marca}{tx_id}: esperado={esperado:15s} obtenido={obtenido:15s}", end="")
        if resultado["senales_disparadas"]:
            ids = ", ".join(s.regla_id for s in resultado["senales_disparadas"])
            print(f"  [{ids}]", end="")
        if resultado["escalamiento_horario_aplicado"]:
            print("  (escalado por horario)", end="")
        print()

    print(f"\n{aciertos}/{evaluados} casos coinciden con la etiqueta de referencia.")


if __name__ == "__main__":
    main()
