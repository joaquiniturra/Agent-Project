# Política de Categorías de Comercio de Alto Riesgo

## Objetivo
Ajustar el nivel de escrutinio según el rubro (MCC - Merchant Category
Code) del comercio donde se realiza la transacción, ya que ciertas
categorías concentran significativamente más fraude que el promedio.

## Categorías de alto riesgo
- Casas de cambio y remesas internacionales
- Casinos y apuestas en línea
- Compra de criptomonedas
- Electrónica de alto valor (celulares, notebooks) en comercios nuevos
  o sin historial
- Joyerías y relojes de lujo

## Reglas
- Transacción en categoría de alto riesgo + cliente **sin historial
  previo** en esa categoría → se marca para **revisión manual**.
- Transacción en categoría de alto riesgo + monto **superior al 200%**
  del promedio histórico del cliente en cualquier categoría →
  **verificación adicional** obligatoria.
- Compra de criptomonedas por un monto que representa más del **80% del
  cupo disponible** de la tarjeta → se **bloquea** hasta contacto con
  el cliente, dado el alto índice de fraude e irreversibilidad de este
  tipo de compra.
- Comercios de alto riesgo con historial de transacciones normales y
  recurrentes del cliente (ej. cliente que juega en el mismo casino
  online hace meses) → tratar como comercio de riesgo estándar.

## Contexto de decisión
El riesgo por categoría de comercio es una señal contextual, no
absoluta: existe para ajustar el umbral de otras reglas (monto,
velocidad), no para bloquear automáticamente. La irreversibilidad de la
transacción (ej. cripto) es lo que más debe pesar en la severidad de
la acción.
