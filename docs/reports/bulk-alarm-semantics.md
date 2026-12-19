# #115 y #172 · Alarmas del carril masivo

## Decisión y alcance

[Segunda revisión, §10](../reviews/stage-4-dev-recovery.md#10-cambios-de-código-e-infraestructura). BulkPressure combina el nivel superior a 20.000 con menos de dos eliminaciones por envío. Conserva las condiciones de amplificación y estancamiento, y trata como cero las muestras ausentes de enviados y eliminados. BulkBacklog informa por separado del nivel máximo en tres periodos de cinco minutos. Mantiene la acción operativa y participa en la comprobación general de alarmas.

La saturación del carril interactivo conserva su alarma. El masivo registra BulkSoapLimiterSaturated sin alarma adicional. FeedWrite cuenta una vez cada transacción confirmada con operaciones de feed. FeedWriteConflict exige al menos diez conflictos y más de un conflicto por cada diez escrituras en cada uno de tres periodos de cinco minutos.

## Pruebas y mutaciones

Se usó una copia independiente de Git por mutación con PYTHONPATH de la copia, ruta de importación verificada, bytecode desactivado y sin caché de pytest. El control positivo precedió a cada cambio.

| Cambio aislado | Controles aprobados | Prueba que falló |
| --- | ---: | --- |
| Omitir el vaciado | 1 | test_bulk_pressure_uses_fiscal_progress_and_queue_pressure |
| Retirar BulkBacklog | 1 | test_bulk_backlog_alarm_tracks_depth_level |
| Contar saturación masiva como interactiva | 2 | test_bulk_saturation_does_not_raise_the_interactive_alarm, caso masivo |
| Contar FeedWrite antes del commit | 1 | test_feed_writes_are_counted_only_after_commit |
| Restaurar el umbral absoluto | 1 | test_feed_conflict_alarm_uses_conflicts_per_write |

## Validación y revisión solicitada

Ruff y formato correctos. Mypy estricto sin errores en 684 archivos. Pytest con 1.285 aprobadas y 37 de integración excluidas. Síntesis sin credenciales con destinos de ejemplo y sin consultas externas frente a 3fd0a03. De diez plantillas, solo cambian las tres Stage 2. Cada una añade BulkBacklog, modifica BulkPressure y FeedWriteConflict y cambia Code y el metadato del paquete en 17 funciones. Sin diferencias IAM ni bajas.

Revisar las expresiones y la separación por carril antes de integrar. La recuperación sigue en 4f88466. La síntesis local no acredita capacidad en AWS.
