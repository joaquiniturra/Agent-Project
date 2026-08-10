# Política de Geolocalización Inconsistente

## Objetivo
Detectar transacciones que ocurren en ubicaciones incompatibles con la
ubicación física reciente del cliente ("imposible travel").

## Reglas
- Si dos transacciones del mismo cliente ocurren en países distintos
  con menos de **3 horas** de diferencia, y la distancia entre ambos
  países hace físicamente imposible el viaje, se **bloquea** la segunda
  transacción y se marca el caso para revisión.
- Si la transacción ocurre en un país donde el cliente **no tiene
  historial previo** y el monto supera el promedio histórico, se marca
  para **verificación adicional**, aunque el tiempo entre transacciones
  sea razonable.
- Transacciones en el país de residencia del cliente, incluso en
  ciudades distintas a las habituales, **no** se consideran
  automáticamente sospechosas — solo se anota como señal débil.
- Compras online (e-commerce) no están sujetas a esta política de
  "imposible travel", ya que el país de la transacción suele ser el
  país del comercio, no el del cliente.

## Contexto de decisión
La geolocalización es una señal fuerte cuando es presencial (POS/cajero)
pero débil o irrelevante en canales online. Siempre verificar el canal
de la transacción antes de aplicar esta política.
