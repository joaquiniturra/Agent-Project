# Referencia: Tiempos Mínimos de Viaje Entre Países (para evaluar Imposible Travel)

## Objetivo
Proveer tiempos de referencia reales para aplicar la Política de
Geolocalización Inconsistente (02_geolocalizacion.md). No es una política
de decisión en sí misma -- es el dato factual que esa política necesita
para determinar si un desplazamiento es físicamente posible. Usar estos
tiempos en vez de estimar de memoria.

## Tiempos mínimos de vuelo directo (aeropuerto a aeropuerto) desde Santiago, Chile (SCL)
- Santiago (CL) → Buenos Aires (AR): ~2 horas
- Santiago (CL) → Lima (PE): ~3.5 horas
- Santiago (CL) → Bogotá (CO): ~5.5 horas
- Santiago (CL) → Ciudad de México (MX): ~6.5 horas
- Santiago (CL) → Miami/EE.UU. (US): ~8 horas
- Santiago (CL) → Madrid/España (ES): ~12.5 horas

## Regla práctica para "imposible travel"
Al tiempo de vuelo directo hay que sumarle al menos **2 horas** de trámites
de aeropuerto (check-in, seguridad, embarque, desembarque, migración) en
cada extremo del viaje. Un desplazamiento es físicamente imposible si el
tiempo transcurrido entre las dos transacciones es **menor al tiempo de
vuelo directo + 2 horas**.

Ejemplo: Santiago → Ciudad de México requiere mínimo ~6.5h de vuelo + 2h de
trámites = ~8.5 horas. Cualquier par de transacciones en esos dos países
con menos de 8.5 horas de diferencia es imposible travel.

## Nota
Estos tiempos son aproximados y sintéticos para efectos de este ejercicio
de práctica -- no deben usarse como referencia real de itinerarios de
vuelo.
