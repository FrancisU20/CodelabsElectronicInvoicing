# T4.19 · Coordinación de turnos contiguos de lote

Estado propuesto para revisión. Responsable de la decisión de producto, Francisco. Aplican [§7.1 y §7.2](../ARCHITECTURE_v3_4.md) y la [medición T4.18](../../reports/T4.18.md).

## Decisión

Conservar la intención inicial de cada fila de T4.8. En la transición de ACCEPTED a ORDER_HOLD el efecto local de esperar puede concluir en DONE. Este resultado confirma que la espera quedó registrada. No acredita recepción fiscal. El estado de la fila permanece abierto. La transacción escribe la espera, el feed y la conclusión de la intención con las condiciones de versión del Outbox.

Se permite cuando el secuencial supera en más de uno el cursor y el número inmediatamente anterior pertenece a otra fila de la misma admisión de lote en ACCEPTED u ORDER_HOLD. Las dos filas deben conservar sus índices NUMBER#, primera revisión, generación, cliente, emisor, ambiente y serie. La transacción comprueba la cabecera anterior, la versión y posición del cursor y que la serie no esté congelada. La actualización propia lleva su condición de revisión y estado. Se excluyen los permisos, el responsable del hueco y las revisiones de corrección.

## Continuidad

El primer sucesor conserva su espera periódica. Un tramo después de un número ausente conserva un vigilante. Los tramos de lotes o clientes distintos no delegan entre sí. La liberación ordinaria o por permiso y la resolución SKIP mantienen su despertar. Si el dueño de un número del lote entra en CONFLICT, la misma transacción despierta únicamente al sucesor con la marca interna opcional `delegatedTurn` y retira la marca. Su ausencia indica que no se delegó la espera y protege al vigilante periódico de un segundo despertar. La toma de turno también elimina la marca. Si este todavía no está indexado o sigue ACCEPTED se comprueba esa observación al confirmar. Así, ante una carrera, la espera y el conflicto no pueden confirmarse a partir de lecturas anteriores incompatibles. Al avanzar el cursor restaurado se rearma el titular en espera. El congelamiento sigue vigente.

## Consecuencias

Se añaden lecturas y comprobaciones transaccionales, sin otro índice, cola ni rol. Las filas dispersas pueden requerir un vigilante por tramo. El retraso de la primera entrega aún puede causar publicaciones de respaldo. Las esperas anteriores no se convierten masivamente. Antes de habilitar esta política en un entorno compartido deben estar disponibles los despertares de conflicto y restauración. Durante una reversión mantenerlos hasta acreditar el drenaje de las filas con espera concluida. El detalle operativo se conserva en el [reporte](../../reports/T4.19.md).
