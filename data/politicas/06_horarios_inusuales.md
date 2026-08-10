# Política de Horarios Inusuales

## Objetivo
Usar el horario de la transacción como señal contextual complementaria,
nunca como criterio único de bloqueo.

## Reglas
- Transacciones entre las **02:00 y 05:00 hora local del cliente**, en
  comercio físico (no online), y con monto superior al promedio
  histórico → se marca para **revisión manual**.
- Transacciones en horario inusual **combinadas con** dispositivo no
  reconocido o ubicación no reconocida → escalar la severidad de la
  acción un nivel (ej. de "marcar" a "verificación adicional").
- Compras online no están sujetas a restricción horaria — el comercio
  electrónico opera 24/7 y no hay correlato con la actividad física del
  cliente.
- Clientes con perfil declarado de trabajo nocturno (turno noche) o con
  historial consistente de compras en horario nocturno quedan exentos
  de esta señal.

## Contexto de decisión
El horario es la señal más débil del conjunto de políticas y **nunca**
debe, por sí sola, justificar bloquear o incluso marcar una
transacción. Su único rol es amplificar otras señales cuando coinciden
en la misma transacción.
