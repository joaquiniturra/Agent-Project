# Política de Umbrales de Verificación Adicional (3DS / OTP)

## Objetivo
Definir qué se entiende por "verificación adicional" y cuándo escalar
de esa acción a un bloqueo, dado que otras políticas la invocan como
resultado posible.

## Mecanismos disponibles
- **3D Secure (3DS)**: autenticación adicional en compras online,
  gestionada por el emisor de la tarjeta.
- **OTP (One-Time Password)**: código de un solo uso enviado por SMS o
  push a un canal ya validado del cliente.
- **Confirmación biométrica**: huella o Face ID en la app del banco,
  para transacciones iniciadas desde canales propios.

## Reglas
- Si la transacción requiere verificación adicional y el cliente **la
  completa exitosamente** dentro de los primeros **5 minutos**, la
  transacción se **aprueba** y se registra la señal original solo como
  contexto histórico, no como fraude.
- Si el cliente **no completa** la verificación en 15 minutos, la
  transacción se considera **rechazada** (no bloqueada permanentemente
  — el cliente puede reintentar).
- Si el cliente **falla la verificación 2 veces consecutivas**, se
  **bloquea** el medio de pago temporalmente y se escala a revisión
  manual, ya que sugiere que quien intenta la transacción no es el
  titular.
- La verificación adicional nunca se solicita más de **una vez por
  transacción** — evitar fricción repetida que degrade la experiencia
  del cliente legítimo.

## Contexto de decisión
"Verificación adicional" es una acción intermedia entre "aprobar" y
"bloquear": da al cliente legítimo la oportunidad de confirmar la
transacción sin la fricción total de un bloqueo, pero sin el riesgo de
una aprobación automática.
