# Etapa 5 · Guardas de retención y recuperación

## Resumen

[Dictamen E1–E5](../reviews/stage-5-delta-1e21bdd.md) y [trazabilidad](../architecture/TRACEABILITY.md#guardas-de-retención-y-restauración).

E1 generaliza el aislamiento de WORK en `reconcile_failure.py`. Cada grupo de admisión tiene su propio límite de fallo. Un error de revisión registra solo `pathHash` de doce dígitos hexadecimales y `error_type`, incrementa `AdmissionSweepFailure` y deja avanzar la página. El listado, la reanudación y los cortes simulados de proceso siguen propagando errores. Las versiones aún presentes se reevalúan en la siguiente pasada. Una pasada con errores no equivale a una limpieza completa.

El observador se inyecta desde composición. Cada invocación comunica `AdmissionVersionsDeleted` y `AdmissionRetentionExtended`, incluidos los ceros, al salir del recorrido. Se suman las operaciones confirmadas incluso si otra versión del grupo falla. El puerto interno `extend_retention` y su doble indican si la fecha avanzó. La comparación ya se hacía en el adaptador, así que no se añade un GET ni se contabilizan reintentos sin escritura. Los otros consumidores ignoran el retorno. No cambia la retención acordada ni el acceso IAM.

En Stage 2 se añaden las alarmas de `AdmissionSweepFailure` y `Errors` del barrido con suma de un día, umbral de un evento y aviso al tópico operativo. Sin despliegue. Esta rama se excluye de la recuperación del incidente de 4d.

## Invariantes y alcance

E2 a E5 solo añaden pruebas. Se preservan la identidad y propiedad originales, el orden de recuperación y los invariantes 1, 2, 7, 10, 11 y 13. La prueba de fecha terminal ejecuta transiciones reales. La prueba del cursor intercala dos enumeradores en memoria después de la primera posición y comprueba que el más lento no sustituye el avance del otro.

## Mutaciones

Una copia limpia por caso, sin caché ni bytecode, con PYTHONPATH a la copia y comprobación de la ruta de importación. Se ejecutó el módulo de prueba antes de cada mutación. Se registra el primer fallo observado.

| Caso | Cambio aislado | Control positivo | Prueba que falló |
|---|---|---:|---|
| S2 | Ignorar estado ACTIVE | 11 | `test_admission_sweep_preserves_the_final_window_and_deletes_versions[inactive-owner-126]` |
| S3a | Conservar indefinidamente un anchor sin decisión | 11 | `test_admission_sweep_preserves_the_final_window_and_deletes_versions[abandoned-anchor-97]` |
| S3b | Conservar abandonos y sustituciones | 11 | `test_admission_sweep_preserves_the_final_window_and_deletes_versions[abandoned-decision-110]` |
| S5 | Mantener finalAt en corrección | 23 | `test_correction_clears_final_at` |
| S6 | Omitir fecha del poller | 23 | `test_terminal_transitions_record_final_at[authorized]` |
| S8 | Omitir la denegación del bypass | 12 | `test_admission_retention_cannot_be_bypassed` |
| S9 | Permitir borrado por versión también en API | 39 | `test_only_the_sweeper_deletes_admission_versions` |
| S12 | Acortar la réplica a 90 días | 12 | `test_replicated_admissions_outlive_object_lock_and_pitr` |
| S13 | Omitir fecha en conflicto | 23 | `test_terminal_transitions_record_final_at[conflict]` |
| C3 | Usar el ETag recién leído | 3 | `test_stale_enumerator_cannot_advance_the_restore_cursor` |
| E1 | Dejar escapar el error del grupo | 11 | `test_admission_sweep_isolates_an_unexpected_object` |

## Verificación y límites

Ruff y formato correctos. Mypy estricto sin errores en 684 archivos. Pytest con 1.278 aprobadas y 37 de integración excluidas. Guard y escaneo sin hallazgos. Síntesis sin credenciales frente a 4f88466, con dos alarmas nuevas y actualización del código de 17 funciones en cada Stage 2. Sin bajas, cambios IAM ni diferencias de recursos en las demás stacks. La tasa de llamadas, el drenaje y las primeras 24 horas del barrido en dev requieren la ventana operativa autorizada. Si el barrido falla, suspender su regla según el procedimiento de recuperación y conservar la evidencia. No acortar la retención ni desbloquear un objeto manualmente.

## Preguntas para el arquitecto

¿Es suficiente el aislamiento por grupo y la evidencia de operaciones confirmadas para cerrar E1–E5 antes del ensayo de etapa 5?

## F1 y F2 · Operaciones confirmadas

Se ampliaron las pruebas del adaptador y del barrido según el [dictamen de retención](../reviews/stage-5-retention-guards.md#hallazgos). El producto y la infraestructura se mantienen sin cambios en esta corrección.

Cada mutación se aplicó por separado a una copia limpia del árbol de Git. Se fijó `PYTHONPATH` a `src` y la raíz de esa copia, se comprobó la ruta de importación del módulo y se ejecutó el mismo archivo de pruebas antes y después, sin caché de pytest ni bytecode.

| Caso | Control previo | Mutación detectada |
| --- | --- | --- |
| F1 · Y2 | 17 pruebas aprobadas | `test_extend_retention_guards_version_without_governance_bypass_or_shortening` falló al devolver `True` con la fecha ya cubierta. La prueba también exige `True` al ampliar la retención. |
| F2 · Y7 | 12 pruebas aprobadas | `test_admission_sweep_counts_only_confirmed_deletions` detectó dos borrados contabilizados frente a uno confirmado cuando falló el de la decisión. |

En el control de F2 se registró una sola `AdmissionSweepFailure` y quedó únicamente `decision.json`. La siguiente pasada borró esa versión, contabilizó una eliminación y dejó el prefijo vacío. Estas pruebas locales no demuestran capacidad ni retención efectiva en AWS.

Verificación tras F1 y F2 con Ruff y formato correctos, mypy estricto sin errores en 684 archivos, 1.279 pruebas aprobadas y 37 de integración excluidas. Síntesis local sin credenciales con destinos de ejemplo y sin consultas externas.
