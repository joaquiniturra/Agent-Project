# Política de Dispositivo y Ubicación No Reconocidos

## Objetivo
Evaluar el riesgo cuando una transacción se origina desde un
dispositivo, navegador o ubicación que el cliente no ha usado antes.

## Reglas
- Dispositivo **no reconocido** + monto **superior al promedio
  histórico** del cliente → **verificación adicional** (OTP o
  autenticación biométrica) antes de aprobar.
- Dispositivo **no reconocido** + primera transacción del cliente desde
  ese dispositivo + cambio de contraseña o datos de contacto en las
  **últimas 24 horas** → se considera señal de posible **account
  takeover**, se **bloquea** la transacción y se notifica al cliente
  por canal alternativo (no el dispositivo actual).
- Dispositivo no reconocido pero **ubicación habitual** del cliente
  (mismo país, misma ciudad aproximada) y monto dentro de rango normal
  → señal débil, no se aplica fricción adicional, solo se registra.
- Un dispositivo se considera "reconocido" si fue usado exitosamente
  en al menos **2 transacciones aprobadas** en los últimos 6 meses.

## Contexto de decisión
El dispositivo no reconocido rara vez es motivo suficiente por sí solo
para bloquear — los clientes cambian de teléfono o navegador
legítimamente. La señal se vuelve fuerte solo cuando se combina con
otros cambios recientes en la cuenta (contraseña, email, teléfono).
