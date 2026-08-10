# Política de Nuevas Transferencias y Beneficiarios

## Objetivo
Evaluar el riesgo específico de transferencias (no compras) hacia
cuentas o beneficiarios con los que el cliente no tiene historial.

## Reglas
- Transferencia a un beneficiario **nuevo** (primera vez) por un monto
  superior al **30% del saldo disponible** del cliente → **verificación
  adicional** (confirmación explícita del cliente vía OTP).
- Transferencia a beneficiario nuevo, inmediatamente después de un
  **cambio de contraseña, email o teléfono registrado** en las últimas
  **48 horas** → se **bloquea** preventivamente, señal fuerte de
  cuenta comprometida (patrón típico: atacante cambia credenciales y
  se autotransfiere fondos).
- Múltiples beneficiarios nuevos agregados en un mismo día (**3 o
  más**) → se marca la cuenta completa para **revisión manual**,
  independiente de los montos individuales.
- Transferencias a beneficiarios ya usados anteriormente por el cliente
  (aunque sea una sola vez hace meses) se consideran de **riesgo bajo**
  y no requieren fricción adicional salvo que otra política aplique.

## Contexto de decisión
Las transferencias son más peligrosas que las compras porque suelen
ser irreversibles y de liquidación inmediata. La combinación de
"beneficiario nuevo + cambio reciente de credenciales" es de las
señales más confiables de todo el conjunto de políticas para account
takeover.
