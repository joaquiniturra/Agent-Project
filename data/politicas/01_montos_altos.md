# Política de Transacciones de Alto Monto

## Objetivo
Detectar transacciones cuyo monto se aleja significativamente del
comportamiento histórico del cliente, ya que son un indicador clásico
de tarjeta/cuenta comprometida.

## Reglas
- Si el monto de la transacción supera **5 veces el promedio histórico**
  del cliente (calculado sobre los últimos 90 días), la transacción se
  marca para **revisión manual**.
- Si el monto supera **10 veces el promedio histórico** Y el cliente no
  tiene transacciones previas de magnitud similar, la transacción se
  **bloquea preventivamente** hasta verificación con el cliente.
- Montos superiores a **CLP 5.000.000 (o equivalente)** en una sola
  transacción, sin importar el historial, requieren **verificación
  adicional** (llamada o notificación push) antes de aprobar.
- Transacciones bajo CLP 50.000 nunca se bloquean solo por el criterio
  de monto, incluso si son atípicas — el costo de fricción para el
  cliente supera el riesgo.

## Contexto de decisión
El monto por sí solo rara vez justifica un bloqueo automático total.
Debe combinarse con otras señales (velocidad, geolocalización, comercio)
antes de tomar la acción más severa. Un monto alto aislado, en un
cliente con historial de compras grandes, es normal.
