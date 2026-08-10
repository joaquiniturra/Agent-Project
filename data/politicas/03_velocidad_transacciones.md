# Política de Velocidad de Transacciones

## Objetivo
Detectar patrones de "velocity abuse": múltiples transacciones en un
lapso corto, típico de tarjetas comprometidas cuando el atacante intenta
gastar el cupo disponible antes de que el cliente note el fraude.

## Reglas
- **4 o más transacciones en menos de 10 minutos**, sin importar el
  monto individual, se marcan para **revisión manual**.
- **3 o más transacciones rechazadas por fondos/cupo insuficiente**
  seguidas de una aprobada, en menos de 30 minutos, se **bloquea**
  la cuenta preventivamente (patrón típico de "tarjeta probando montos").
- Si la suma de transacciones en una ventana de **1 hora** supera el
  **150% del gasto diario promedio** del cliente, se marca para
  **verificación adicional**.
- Transacciones recurrentes conocidas (suscripciones, servicios básicos)
  no cuentan para el cálculo de velocidad, ya que su patrón es regular
  y ya fue validado en el pasado.

## Contexto de decisión
La velocidad es una de las señales más confiables para fraude por
tarjeta comprometida, porque los atacantes suelen actuar rápido antes
de que se bloquee el medio de pago. Sin embargo, clientes con negocios
propios (ej. compras para un local comercial) pueden tener velocidad
alta legítima — por eso siempre cruzar con el perfil declarado del
cliente antes de bloquear.
