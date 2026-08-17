"""
=========================================================================
QUÉ ES ESTO: una radiografía de MCP, sin librería de por medio.
=========================================================================

`smoke_test.py` usa el SDK oficial, que esconde todo el protocolo detrás de
`session.call_tool(...)`. Cómodo, pero no se aprende nada mirándolo.

Este archivo hace lo mismo A MANO: abre el servidor como subproceso y le
escribe mensajes JSON crudos, de a uno, mostrándote cada byte que va y que
viene. No importa nada de `mcp` -- solo `subprocess` y `json`.

La idea que quiero que te lleves: MCP NO ES MAGIA. Es un programa que lee
líneas de texto JSON por stdin y escribe líneas de texto JSON por stdout.
Nada más. Cualquier lenguaje que sepa imprimir texto puede hablar MCP.

-------------------------------------------------------------------------
LOS TRES CONCEPTOS QUE NECESITÁS
-------------------------------------------------------------------------

1) stdin / stdout
   Todo proceso de Unix nace con dos "cañerías" de texto: una por donde
   entra información (stdin) y otra por donde sale (stdout). Cuando corrés
   `python script.py` en la terminal, tu teclado está conectado al stdin y
   la pantalla al stdout -- por eso `print()` te aparece en pantalla.

   Pero un proceso puede lanzar OTRO proceso y quedarse él con las dos
   puntas de la cañería, en vez de dejárselas a la terminal. Eso es lo que
   hace `subprocess.Popen(stdin=PIPE, stdout=PIPE)` acá abajo: el servidor
   cree que está hablando con una terminal, pero del otro lado estamos
   nosotros.

   >>> ACÁ ESTÁ EL PORQUÉ DE ALGO QUE TE MENCIONÉ SIN EXPLICAR: si dentro
   >>> del servidor ponés un `print("debug")`, ese texto cae en la MISMA
   >>> cañería por donde viajan los mensajes del protocolo. El cliente lee
   >>> "debug", intenta parsearlo como JSON, y todo se rompe. Por eso en
   >>> server.py no hay ni un solo print.

2) JSON-RPC 2.0
   Un formato viejo y aburrido para "llamar una función que vive en otro
   proceso". Un mensaje de pedido tiene cuatro campos:

       {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
         formato          etiqueta   qué quiero            argumentos

   La respuesta trae el MISMO `id`, para que sepas a qué pedido contesta
   (pueden volver desordenadas). Si un mensaje no lleva `id`, es una
   "notificación": aviso algo y no espero respuesta.

3) El handshake
   Antes de poder pedir nada hay que presentarse, en tres pasos:
       cliente -> initialize            "hola, hablo la versión X"
       servidor -> respuesta            "hola, yo también, y esto sé hacer"
       cliente -> notifications/initialized  "listo, arranquemos"
   Recién ahí se pueden llamar tools. Si te salteás esto, el servidor
   rechaza todo.

-------------------------------------------------------------------------
Uso:  ./.venv/bin/python -m servidor_mcp.ver_protocolo
=========================================================================
"""

import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

VERDE = "\033[32m"
CYAN = "\033[36m"
GRIS = "\033[90m"
AMARILLO = "\033[33m"
FIN = "\033[0m"


def titulo(texto: str) -> None:
    print(f"\n{AMARILLO}{'=' * 72}\n{texto}\n{'=' * 72}{FIN}")


def enviar(proceso: subprocess.Popen, mensaje: dict) -> None:
    """Escribe UNA línea de JSON en el stdin del servidor.

    El framing del transporte stdio es "un mensaje = una línea": por eso el
    \\n al final es obligatorio, y por eso el JSON va compacto (sin saltos
    de línea internos). El flush fuerza que salga ya en vez de quedarse en
    el buffer del sistema operativo esperando a juntar más datos.
    """
    linea = json.dumps(mensaje, ensure_ascii=False)
    print(f"\n{VERDE}--> ENVÍO al servidor:{FIN}")
    print(f"{VERDE}{linea}{FIN}")
    proceso.stdin.write(linea + "\n")
    proceso.stdin.flush()


def recibir(proceso: subprocess.Popen, recorte: int = 1200) -> dict:
    """Lee UNA línea del stdout del servidor y la muestra formateada."""
    linea = proceso.stdout.readline()
    if not linea:
        raise RuntimeError("el servidor cerró la conexión sin responder")
    respuesta = json.loads(linea)

    print(f"\n{CYAN}<-- RECIBO del servidor (crudo, como viaja):{FIN}")
    crudo = linea.strip()
    print(f"{GRIS}{crudo[:recorte]}{'...' if len(crudo) > recorte else ''}{FIN}")

    print(f"\n{CYAN}<-- lo mismo, formateado para que se lea:{FIN}")
    bonito = json.dumps(respuesta, ensure_ascii=False, indent=2)
    print(f"{CYAN}{bonito[:recorte]}{'...(recortado)' if len(bonito) > recorte else ''}{FIN}")
    return respuesta


def main() -> None:
    titulo("PASO 0 — Lanzar el servidor y quedarnos con sus cañerías")
    print(
        "Arrancamos `python -m servidor_mcp.server` como subproceso.\n"
        "text=True le dice a Python que trate las cañerías como texto y no\n"
        "como bytes crudos. stderr queda suelto: por ahí salen los logs del\n"
        "servidor, que NO molestan al protocolo porque es otra cañería."
    )
    proceso = subprocess.Popen(
        [sys.executable, "-m", "servidor_mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=str(RAIZ),
        text=True,
        bufsize=1,  # línea por línea, que es la unidad del protocolo
    )

    try:
        titulo("PASO 1 — Handshake: presentarse")
        print("Sin esto el servidor no acepta ningún pedido.")
        enviar(
            proceso,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2026-07-28",
                    "capabilities": {},
                    "clientInfo": {"name": "radiografia-casera", "version": "1.0"},
                },
            },
        )
        respuesta = recibir(proceso)
        print(
            f"\n{AMARILLO}LEER ESTO: en 'serverInfo' está el nombre que le puse en\n"
            f"server.py, y en 'instructions' el texto que va a leer el modelo\n"
            f"junto con el catálogo. Eso lo escribí yo, no lo generó nadie.{FIN}"
        )

        # Notificación: no lleva "id" porque no esperamos respuesta.
        enviar(proceso, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        print(f"\n{GRIS}(no leemos nada: las notificaciones no se contestan){FIN}")

        titulo("PASO 2 — tools/list: '¿qué sabés hacer?'")
        print(
            "Esta es LA razón de ser de MCP. El servidor se autodescribe: manda\n"
            "el nombre, la descripción y el JSON Schema de cada tool. El cliente\n"
            "le pasa eso al modelo, y por eso el modelo sabe que existís sin que\n"
            "nadie haya escrito tu código en ningún lado."
        )
        enviar(proceso, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        respuesta = recibir(proceso, recorte=1800)
        print(
            f"\n{AMARILLO}LEER ESTO: el bloque 'inputSchema' que ves NO lo escribí a mano.\n"
            f"Salió solo de los type hints de la función Python. Eso es lo que\n"
            f"hacía la línea `def consultar_politica(pregunta: str, k: int = 4)`.{FIN}"
        )

        titulo("PASO 3 — tools/call: ejecutar una tool de verdad")
        print(
            "Le pedimos al servidor que busque en las políticas de fraude.\n"
            "Adentro esto va a Bedrock, convierte la pregunta en un vector y\n"
            "busca en Chroma -- pero desde afuera es solo este mensajito."
        )
        enviar(
            proceso,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "consultar_politica",
                    "arguments": {"pregunta": "¿Qué pasa con un comercio de criptomonedas?", "k": 1},
                },
            },
        )
        respuesta = recibir(proceso, recorte=1600)
        print(
            f"\n{AMARILLO}LEER ESTO: la respuesta viene DOS VECES. En 'content' como\n"
            f"texto plano (para clientes viejos) y en 'structuredContent' como\n"
            f"objeto con campos (para los nuevos). Fijate que acá sí viaja en\n"
            f"camelCase: eso es el protocolo. El snake_case que te mencioné era\n"
            f"solo cómo lo llaman las clases de Python del SDK.{FIN}"
        )

        titulo("PASO 4 — Qué pasa cuando algo sale mal")
        print("Pedimos una tool que no existe, para ver la forma del error.")
        enviar(
            proceso,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "tool_que_no_existe", "arguments": {}},
            },
        )
        respuesta = recibir(proceso, recorte=600)

        titulo("FIN")
        print(
            "Eso fue todo el protocolo: 5 mensajes de texto.\n"
            "Cuando Claude Desktop usa tu servidor, hace exactamente esto."
        )
    finally:
        proceso.stdin.close()
        proceso.terminate()
        proceso.wait(timeout=5)


if __name__ == "__main__":
    main()
