# Revisión del bloque 4d · Estabilización del despacho masivo

**Dictamen del bloque:** Cambios requeridos
**Base revisada:** `dev@45ea783`
**Commits revisados:**

| PR | Tarea | Base inmediata | Cabeza |
|---|---|---|---|
| #149 | T4.18 | `45ea783` | `fb6763c` |
| #151 | T4.19 | `fb6763c` | `23b33b6` (`505bc18` + `23b33b6`) |
| #161 | T4.20 | `23b33b6` | `8ee1823` |
| #162 | T4.21 | `23b33b6` | `24d8521` (`950340c` + `24d8521`) |
| #163 | T4.22 | `23b33b6` | `3ab4ef4` |
| #164 | T4.23 | `23b33b6` | `98e7cb1` |
| #165 | T4.24 | `23b33b6` | `9739808` |
| #166 | T4.25 | `23b33b6` | `081c2e6` |
| #169 | T4.26 | `23b33b6` | `e58707d` |
| #167 | T4.27 | `23b33b6` | `e618439` |
| #168 | T4.28 | `23b33b6` | `a7bcfa2` |

La copia conjunta es una fusión local de las once cabezas en un worktree desechable, sin publicar. Solo hubo fusión automática en `TRACEABILITY.md`. El producto conjunto cambia 14 archivos de `src` e `infra` (+449 −33).

## Contexto y criterio

El incidente de P-15 en dev mostró amplificación de mensajes, esperas redundantes, contención y acumulación en el despacho masivo. Francisco fijó estas condiciones para la revisión:

- Se acepta un costo de AWS mayor si mejora el costo por transacción correctamente terminada.
- La plataforma debe servir a clientes de 500 a 10.000 documentos por envío, evolucionar a millones y aislar a varios clientes concurrentes.
- Los principios deben ser reutilizables en sistemas financieros de alto volumen. Se exige rigor en idempotencia, consistencia, concurrencia, backpressure, recuperación, aislamiento, orden, tormentas de reintentos, conciliación, costos predecibles y ausencia de pérdidas o duplicaciones fiscales.
- Se pueden proponer cambios estructurales con justificación técnica y económica, sin defender lo existente por el trabajo invertido.

Las pruebas locales de este bloque no acreditan capacidad de AWS, rendimiento de producción ni capacidad bancaria. Este dictamen evalúa la arquitectura y fija las pruebas progresivas que deben demostrarla.

## Verificación ejecutada

Todo se ejecutó localmente, sin credenciales, sin AWS y sin celcer.

### Cada PR sobre su propia cabeza

| Cabeza | Ruff | Formato | mypy estricto | pytest sin integración |
|---|---|---|---|---|
| `fb6763c` | Sin hallazgos | 808 archivos | 665 archivos, sin errores | 1.183 aprobadas, 37 excluidas |
| `23b33b6` | Sin hallazgos | 812 | 667 | 1.197 aprobadas, 37 excluidas |
| `8ee1823` | Sin hallazgos | 814 | 668 | 1.198 aprobadas, 37 excluidas |
| `24d8521` | Sin hallazgos | 816 | 669 | 1.201 aprobadas, 37 excluidas |
| `3ab4ef4` | Sin hallazgos | 813 | 667 | 1.198 aprobadas, 37 excluidas |
| `98e7cb1` | Sin hallazgos | 814 | 668 | 1.199 aprobadas, 37 excluidas |
| `9739808` | Sin hallazgos | 814 | 668 | 1.199 aprobadas, 37 excluidas |
| `081c2e6` | Sin hallazgos | 814 | 668 | 1.198 aprobadas, 37 excluidas |
| `e58707d` | Sin hallazgos | 816 | 670 | 1.204 aprobadas, 37 excluidas |
| `e618439` | Sin hallazgos | 815 | 669 | 1.198 aprobadas, 37 excluidas |
| `a7bcfa2` | Sin hallazgos | 815 | 669 | 1.203 aprobadas, 37 excluidas |

### Copia conjunta

- Ruff sin hallazgos.
- Formato: 835 archivos.
- mypy estricto sobre `src infra simulators tests`: 680 archivos, sin errores.
- pytest sin integración: 1.222 aprobadas y 37 excluidas.

El total cuadra con las cabezas: 1.197 de #151 más las 25 pruebas de los nueve PRs posteriores. Coincide con la verificación conjunta del reporte de T4.26.

### Síntesis CDK

Se sintetizó `45ea783` y la copia conjunta con `npx aws-cdk@2.1149.0 synth --quiet --no-lookups`, destinos de ejemplo y sin credenciales. Ambas producen 10 plantillas. Diferencias en cada Stage 2 (dev, certificación y producción):

- Una alarma nueva, `BulkPressure`.
- La política del reconciliador añade `RECONCILE#<ambiente>` solo a `GetItem` y a `UpdateItem` dentro de `TransactWriteItems`.
- Las 17 funciones Lambda cambian únicamente el hash del asset.

Foundation, OIDC, Simulators y Evidence no cambian. No hay colas, tablas, índices ni roles nuevos.

### Mutaciones

Se ejecutaron 29 mutaciones. Cada una se aplicó en una copia limpia de la fusión conjunta, con `PYTHONPATH` apuntando a la copia, origen del módulo verificado, bytecode desactivado, sin caché y un control positivo previo de la suite completa. Se ejecutó la suite completa sin integración con `-x`.

| # | Mutación | Resultado |
|---|---|---|
| M01 | `guarded_hold` sin condición del cursor | Detectada |
| M02 | Sin propiedad del número propio | Detectada |
| M03 | Predecesor sin comprobación de propiedad `NUMBER#` | **Sobrevive** |
| M04 | Predecesor sin condición de estado | Detectada |
| M05 | Delegar una fila con permiso de firma | **Sobrevive** |
| M06 | Delegar el responsable del hueco | **Sobrevive** |
| M07 | Delegar revisiones de corrección | **Sobrevive** |
| M08 | Delegar el sucesor inmediato del cursor | Detectada |
| M09 | Conflicto sin comprobar que el sucesor sigue ACCEPTED | **Sobrevive** |
| M10 | Conflicto sin comprobar la ausencia del sucesor | **Sobrevive** |
| M11 | Conflicto despierta sin retirar `delegatedTurn` | **Sobrevive** |
| M12 | Conflicto despierta sin exigir la marca | Detectada |
| M13 | Conflicto no despierta | Detectada |
| M14 | Restauración sin despertar | Detectada |
| M15 | T4.25 sin rama de espera antigua | Detectada |
| M16 | T4.20 sin colapso de entrega temprana | Detectada |
| M17 | T4.20 sin retroceso | Detectada |
| M18 | T4.20 con techo 4 | Detectada |
| M19 | T4.20: el diferimiento no reinicia `missedDeliveries` | **Sobrevive** |
| M20 | T4.20: retroceso también en el carril interactivo | **Sobrevive** |
| M21 | T4.21 checkpoint sin condición de versión | Detectada |
| M22 | T4.21 horizonte no persistido | Detectada |
| M23 | T4.21 dos pasadas por minuto | Detectada |
| M24 | T4.21 sin prioridad interactiva en la página | **Sobrevive** |
| M25 | T4.21 presupuesto de 5 páginas | **Sobrevive** |
| M26 | T4.22 sin reserva por emisor | Detectada |
| M27 | T4.22 sin mínimo de un slot | **Sobrevive** |
| M28 | T4.24 progreso sin filtro de lote | Detectada |
| M29 | T4.28 sin exigir el cierre del lote previo | Detectada |

17 detectadas y 12 supervivientes. Cada mutación declarada en los reportes de T4.19 a T4.28 tiene un equivalente reproducido y detectado: M01, M02, M04, M08 y M12–M18, M21–M23, M26, M28 y M29.

**Análisis de las supervivientes:**

- **M09 y M10 no son bloqueos vivos.** Un CONFLICT solo se confirma cuando `sequential == nextToDispatch`:
  - `series_turns.py:105-109` enruta a `_current_number_busy` o `_take`.
  - La delegación exige `sequential > nextToDispatch + 1` y condiciona su escritura a `turnVersion` y `nextToDispatch`.
  - La liberación incrementa `turnVersion` (`release_series_turn.py:116`).

  Por tanto, la delegación del sucesor y el conflicto del predecesor no pueden confirmarse a partir de lecturas incompatibles. La serialización la garantiza la condición del cursor, cubierta por M01. Las dos comprobaciones son defensa en profundidad sin prueba.
- **M05, M06 y M07 son exclusiones declaradas en la decisión, hoy inalcanzables o redundantes:**
  - El responsable del hueco no tiene predecesor indexado, así que `_predecessor` devuelve `()`.
  - Las revisiones de corrección no pasan por ACCEPTED ni por ORDER_HOLD.

  Deben quedar demostradas con pruebas a nivel de función, porque la decisión las declara.
- **M20 y M24 cubren comportamientos de aislamiento relevantes sin prueba.** Ver H3 y H4.

### Invariantes de AGENTS.md §5

| Inv. | Efecto del bloque | Estado |
|---|---|---|
| 1 Frontera de admisión | Sin cambios en admisión. T4.26 solo mide el handler local. | Conservado |
| 2 Reserva exclusiva | Sin cambios | Conservado |
| 3 Adjudicación | La delegación no reclama números. `claim/` sigue en `_take`. | Conservado |
| 4 Evidencia previa | Sin cambios en SOAP ni en `attempts/` | Conservado |
| 5 Incertidumbre | T4.20 solo actúa sobre publicaciones no consumidas. R1, R3 y RECONCILING no cambian. | Conservado |
| 6 Turno de serie | La delegación está condicionada a `turnVersion`, `nextToDispatch` y `frozen` (M01). El sucesor inmediato nunca se delega (M08). Todas las salidas de ACCEPTED y ORDER_HOLD despiertan dentro de la misma transacción: toma de turno con liberación, permiso, SKIP, CONFLICT y restauración (M12–M14). | Conservado |
| 7 Ambientes | `fiscalEnvironment`, `activationGeneration`, cliente y lote forman parte de la vinculación. El limitador es por ambiente. | Conservado |
| 8 Supresión | Comparte el reconciliador. Un registro venenoso detiene su shard, incluida la supresión (H1). | **Riesgo, H1** |
| 9 Feed | T4.25 no agrega eventos. T4.23 conserva la secuencia contigua. | Conservado |
| 10 Datos personales | Métricas y alarmas sin datos personales. `RECONCILE#` guarda solo claves. | Conservado |
| 11 TTL | Sin TTL nuevo | Conservado |
| 12 Correo | Sin cambios | Conservado |
| 13 Idempotencia | DONE se repite como ALREADY_DONE. La entrega temprana responde RETRY sin escritura y SQS la reentrega. | Conservado |

## Dictamen por PR

| PR | Tarea | Dictamen | Motivo |
|---|---|---|---|
| #149 | T4.18 Diagnóstico | **Aprobado** | Medición reproducible. Las cifras del reporte coinciden (1.183 pruebas). |
| #151 | T4.19 Turnos | **Cambios menores** | Diseño correcto y vivo. Faltan pruebas de las exclusiones y defensas declaradas (H8). |
| #161 | T4.20 Outbox | **Cambios requeridos** | Lectura no tolerante del contador (H1) y falta la prueba de que el interactivo no retrocede (H3). Hay además menores (H9, H10). |
| #162 | T4.21 Reconciliación | **Cambios requeridos** | Falta aislar registros venenosos (H1), la prioridad interactiva no tiene prueba (H4) y hay menores (H11). |
| #163 | T4.22 Equidad | **Cambios menores** | Falta la prueba del caso de un solo slot por emisor (H12). |
| #164 | T4.23 Feed | **Aprobado** | Con la observación O1 sobre el alcance de la medición. |
| #165 | T4.24 Protección | **Cambios requeridos** | La alarma no detecta la amplificación mientras haya algún avance (H5). Umbrales literales (H13). |
| #166 | T4.25 Recuperación | **Aprobado** | Reutiliza la transacción de T4.19 sin evento de feed adicional (M15 detectada). |
| #169 | T4.26 Escala | **Cambios requeridos** | La puerta de la escalera no mide amplificación, eficiencia ni contención (H6). |
| #167 | T4.27 Costo | **Cambios requeridos** | El modelo omite componentes y no separa costo fijo de variable (H7). |
| #168 | T4.28 Aceptación | **Cambios menores** | Falta exigir alarmas en OK (H14). |

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H1 | Mayor | `src/invoicing/application/due_reconciler.py:50-52`, `src/invoicing/application/outbox/outbox_intent.py:60-65` | Un registro que lanza una excepción detiene el shard. Con la ventana persistente de T4.21, la página no confirma su checkpoint y la siguiente pasada repite la misma página. El modo WORK de ese shard se detiene para todos los carriles (caja, supresión, permisos, admisiones), es decir 1/16 del trabajo del ambiente. T4.20 añade una fuente nueva de veneno: `OutboxIntent.read` lanza `ValueError` si `missedDeliveries` está fuera de rango o `resumeAt` no es entero, por ejemplo tras volver atrás desde una versión con techo mayor. | (a) En `reconcile_page`, aislar cada clave en una función `_reconcile_isolated` que capture la excepción. Registrar `reconcile_record_failure` con `keyHash` (sha256, 12 hexadecimales) y `error_type`, incrementar la métrica `ReconcileRecordFailure` y continuar. El registro sigue en el índice y se reintenta en la siguiente pasada, sin pérdida. (b) En `OutboxIntent.read`, tratar `missedDeliveries` y `resumeAt` como pistas de optimización: valor fuera de rango → acotar a `[0, MAX_BACKOFF_POWER]`; `resumeAt` no entero → `None`. (c) Alarma `ReconcileRecordFailure` ≥ 1 en 5 minutos hacia el tópico de operaciones, en `stage2_alarms.py` con las demás de estado. | `test_reconciliation_page_isolates_a_failing_record_and_keeps_it_due`: tres claves, la del medio lanza; las otras dos se reconcilian, el checkpoint avanza y la siguiente pasada vuelve a visitar la fallida. `test_intent_with_out_of_range_recovery_hints_uses_the_base_timer`: `missedDeliveries=7` y `resumeAt="x"` se leen como 3 y `None`, sin excepción. Mutación de control: quitar la captura debe hacer fallar la primera prueba. |
| H2 | Mayor | Proceso (ningún archivo del bloque) | El despliegue de 4d en dev arrastra el código de etapa 5 fusionado desde `1e21bdd` y nunca revisado en bloque: `git diff 1e21bdd 45ea783 -- src infra` son 69 archivos (+2.792 −173), con cambios en Foundation, Evidence, almacenamiento S3 e IAM (`restore_access.py`, `storage.py`, `stage2_permissions.py`). T4.19 además modifica `restore_series.py`, que es código de etapa 5. | Ningún despliegue en dev hasta que exista el dictamen aprobado del código de etapa 5 ya fusionado. Codex debe preparar el reporte de bloque del tramo `1e21bdd..45ea783` y pedir la revisión. No se crea una rama de despliegue con `1e21bdd` más 4d: sería una combinación no revisada. | Dictamen en `docs/reviews/` del tramo de etapa 5 enlazado desde el reporte de despliegue. |
| H3 | Mayor | `src/invoicing/application/outbox/outbox_publisher.py:82-85`, `tests/acceptance/test_bulk_redrive.py:17` | El retroceso debe aplicarse solo al despacho masivo; el carril interactivo conserva 360 s fijos. M20 demuestra que ninguna prueba lo exige: aplicar el retroceso a todas las intenciones no hace fallar nada. Sin esa garantía, una regresión retrasaría hasta 48 minutos la recuperación de un documento de caja. | Sin cambio de producto. Añadir la prueba. | `test_interactive_recovery_keeps_the_base_publication_window`: una intención interactiva vence tres veces seguidas y cada recuperación ocurre a 360 s; `missedDeliveries` no se escribe. M20 debe quedar detectada. |
| H4 | Mayor | `src/invoicing/application/due_reconciler.py:51`, `tests/acceptance/test_reconciliation_window.py` | La decisión y el reporte de T4.21 afirman que el trabajo interactivo se atiende antes que el masivo dentro de la página. M24 (eliminar el orden) sobrevive. | Añadir la prueba. Reutilizar `lane_for` de `invoicing.domain.dispatch.dispatch_lane` para clasificar, en lugar de reimplementar la detección con el literal `"DOC#"` (`due_reconciler.py:80`; existe `DOCUMENT_PREFIX`). | `test_reconciliation_page_serves_interactive_records_before_bulk_ones`: una página con dos intenciones masivas antes de una interactiva por `dueAt`; el doble del publicador registra el orden y la interactiva va primero. M24 debe quedar detectada. |
| H5 | Mayor | `infra/stage2_queues.py:125-158` | `BulkPressure` exige profundidad > 20.000 o falta total de avance. La firma del incidente era amplificación con avance parcial: 25.799 envíos frente a 7.036 eliminaciones en 19 minutos, con 286 filas autorizadas. Mientras exista una recepción por minuto y la profundidad no supere 20.000, la alarma no se dispara. | Añadir al mismo `MathExpression` las métricas `NumberOfMessagesSent` y `NumberOfMessagesDeleted` (suma, 5 minutos) de la cola masiva y una condición de amplificación: `(sent > 3 * deleted) AND (depth > 1000)`. Mantener 3 periodos. Derivar `20000` y `360` de constantes del producto (`2 * MANIFEST_MAX_ROWS` y `PUBLICATION_SECONDS`) en lugar de literales. | Ampliar `test_bulk_pressure_uses_fiscal_progress_and_queue_pressure` para exigir las métricas de envío y eliminación y la condición de amplificación. Mutación: retirar la condición de amplificación debe hacer fallar la prueba. |
| H6 | Mayor | `tests/acceptance/bulk_ladder.py:13-46` | La puerta de la escalera solo exige completitud, errores, aislamiento y p95 de caja. No detecta el patrón del incidente: amplificación, reenvíos, reconciliador estrangulado, contención del feed y desaprovechamiento de la tasa SOAP. Un escalón puede pasar con 3× mensajes por documento si termina. | Añadir a `BulkStep`: `bulk_sent`, `bulk_deleted`, `redrives`, `dlq_messages`, `reconciler_throttles`, `feed_appends`, `feed_conflicts`, `receptions_per_second` y `configured_rate`. `verified_rate` exige `dlq_messages == 0` y `reconciler_throttles == 0`. `next_level` exige, frente al escalón de 100: mensajes enviados por terminal ≤ 1,25 veces el valor del escalón de 100; reenvíos ≤ 5 % de terminales desde 1.000 filas; eficiencia `receptions_per_second / configured_rate ≥ 0,8` desde 1.000 filas. `feed_conflicts` por mil escrituras se reporta y bloquea por encima de 300. | Casos parametrizados nuevos en `test_bulk_ladder_requires_a_clean_previous_step` para cada umbral (amplificación, reenvíos, eficiencia, DLQ, throttles y feed). Cada uno debe fallar con un valor justo por encima del límite y pasar justo por debajo. |
| H7 | Mayor | `tests/integration/load_cost.py:15-46` | El modelo de costo no separa costo fijo de variable y deja en `other` componentes que deciden la escala. Omite el almacenamiento de DynamoDB y PITR, el almacenamiento S3 por clase y la réplica (solicitudes y transferencia), las solicitudes KMS, métricas personalizadas y alarmas (fijos), las solicitudes de API Gateway, Secrets Manager por emisor y la transferencia de datos. Sin estos componentes no se puede comparar costo por mil terminados entre escalones ni proyectar 1M o 10M. | Añadir campos explícitos: `table_storage_gb_months`, `backup_gb_months`, `replica_gb`, `replication_requests`, `kms_requests`, `api_requests`, `transfer_gb`. Separar `LoadCost` (variable) de una estructura `IdleCost` medida en una ventana ociosa de igual duración: métricas, alarmas, claves, secretos y sondeo del reconciliador. `per_thousand` debe restar la base ociosa y rechazar `other` distinto de cero si no está acompañado de una descripción por componente. | `test_comparable_terminal_cost_subtracts_the_idle_baseline` y `test_cost_rejects_unclassified_components`. |
| H8 | Menor | `src/invoicing/application/series/bulk_turns.py:47-67, 77-79, 104-132` | Las exclusiones de la decisión (permiso de firma, responsable del hueco, revisión de corrección) y las defensas de carrera (propiedad `NUMBER#` del predecesor, sucesor ACCEPTED o ausente, retiro de la marca) no tienen prueba: M03, M05–M07 y M09–M11 sobreviven. | Mantener el código. Añadir pruebas a nivel de función con el almacén en memoria, como `test_bulk_wait_cannot_commit_after_a_concurrent_change`. | `test_guarded_hold_excludes_declared_cases[grant\|gap_owner\|revision]`: cada caso devuelve `()`. `test_predecessor_index_reassignment_rejects_the_wait`. `test_conflict_wake_rejects_a_successor_that_changed_after_reading[accepted\|absent]`. `test_conflict_wake_clears_the_delegation_marker`. M03, M05–M07 y M09–M11 deben quedar detectadas. |
| H9 | Menor | `src/invoicing/application/outbox/outbox_publisher.py:82-85, 135-158` | Si un diferimiento supera `MAX_QUEUE_DELAY_SECONDS` (900 s), `_publication` no publica y el vencimiento queda en `resumeAt`. La reconciliación lo cuenta como entrega perdida y duplica el plazo sin motivo. Además, M19 muestra que ninguna prueba exige que el diferimiento reinicie el contador almacenado. | En `reconcile`, incrementar `missed` solo si `intent.resume_at != intent.due_at`; la igualdad indica una reanudación programada, no una publicación perdida. | `test_long_bulk_deferral_is_not_a_missed_delivery`. En `test_bulk_recovery_backs_off_only_after_unconsumed_publications`, comprobar `missedDeliveries == 0` almacenado tras el diferimiento explícito. M19 debe quedar detectada. |
| H10 | Menor | `docs/reports/T4.20.md` | El reporte afirma que una entrega anticipada no publica otra copia. Eso solo es cierto cuando el plazo pedido es estable (`orderHoldUntil`). En la rama de turno ocupado, el plazo se calcula desde `now` en cada entrega y cada copia de un vigilante sigue ciclando cada 60 s. Tras T4.19 esto queda acotado a un vigilante por tramo, así que es aceptable. | Corregir el reporte con esa precisión y enlazar A4. | No aplica. |
| H11 | Menor | `src/invoicing/application/reconciliation_window.py:100, 111`, `tests/acceptance/test_reconciliation_window.py` | Un checkpoint `RECONCILE#` malformado lanza `ValueError` en cada pasada y detiene el modo del shard; solo se recupera editando datos. La prueba de presupuesto usa la propia constante `PAGE_BUDGET` (M25 sobrevive). | Ante un checkpoint inválido: registrar `reconcile_checkpoint_invalid`, incrementar `ReconcileRecordFailure` y reemplazarlo con una escritura condicionada a la versión leída, reiniciando la pasada desde el principio. Es seguro porque los efectos son idempotentes. Fijar en la prueba el valor esperado (4) en lugar de la constante. | `test_invalid_checkpoint_restarts_the_pass_without_operator_repair`. M25 debe quedar detectada. |
| H12 | Menor | `src/invoicing/application/dispatch/soap_limiter.py:161`, `tests/unit/test_soap_limiter.py` | El mínimo de un slot masivo por emisor no tiene prueba (M27 sobrevive). Hoy es inalcanzable porque solo existen `CERTIFICATION_LIMITS` con 2 slots por emisor, pero gobernará los límites de producción (A1). | Añadir la prueba. | `test_single_issuer_slot_keeps_bulk_progress`: con `issuer_slots=1`, el masivo adquiere el slot y la caja del mismo emisor espera. M27 debe quedar detectada. |
| H13 | Menor | `infra/stage2_queues.py:135-136` | Umbrales literales `20000` y `360` | Incluido en H5. | Incluida en H5. |
| H14 | Menor | `tests/integration/load_readiness.py:69-85` | La preparación no exige alarmas en OK: DLQ, `BulkPressure` y las nuevas de H1 y H5. Tampoco registra la revisión desplegada. | Añadir `require_alarms_ok(session, prefix)`, que lista las alarmas del despliegue y falla si alguna no está en OK. Registrar en el reporte el SHA desplegado y el `aws:asset:path` de una función de Stage 2. | `test_load_requires_quiet_alarms`. |

**Observación O1 (T4.23, sin corrección de código).** El ensayo empareja escritores que leen antes de confirmar, así que el 50 % de conflictos se obtiene por construcción. Demuestra contigüidad y aislamiento entre emisores, no rendimiento. La medición válida es la de dev: escrituras de feed por segundo por emisor, conflictos por mil escrituras y latencia p99 de la transacción. H6 la exige.

## Decisiones arquitectónicas

| # | Decisión | Dictamen | Fundamento |
|---|---|---|---|
| 1 | Conservar Outbox, SQS, DynamoDB, workers y reconciliación | **Aceptada** | El incidente no vino del patrón sino de dos defectos de diseño ya corregidos: espera periódica por fila y vencimiento ciego al rezago. El patrón da lo que exige un sistema financiero: intención durable en la misma transacción que el estado, entrega al menos una vez, consumo idempotente por versión y reconciliación como red de seguridad. Reemplazarlo (por ejemplo, con Step Functions por documento o un broker con estado) cuesta más por documento y no mejora ninguna garantía. Se refuerza con A1–A6. |
| 2 | T4.19: delegar la espera redundante con transacción condicional | **Aceptada** | Es la corrección estructural del incidente. Antes, cada fila en espera ciclaba cada 60 s y la demanda era N/60 mensajes/s: con dos consumidores masivos (unos 20 mensajes cortos/s) el carril se saturaba por encima de unas 1.200 filas en espera, que es lo observado en P-15. Ahora la espera es O(tramos) y no O(filas). Conflictos, huecos, permisos, restauración, propietarios y carreras de liberación quedan cubiertos (ver §Integridad). Solo faltan pruebas de defensas redundantes (H8). |
| 3 | T4.20: retroceso de 360 s a 2.880 s | **Aceptada con ajustes (H1, H3, H9)** | No hay pérdida de mensajes: la intención es la verdad y el reconciliador republica. Los duplicados se consumen de forma idempotente. La latencia de recuperación de un mensaje realmente perdido sube a ≤ 48 min más el rezago del reconciliador, aceptable solo para el masivo; el interactivo conserva 360 s (H3). Es una heurística temporal; el mecanismo definitivo, si la escalera lo pide, es A4. |
| 4 | T4.21: checkpoints persistentes, 4 páginas, lease y versión | **Aceptada con ajustes (H1, H4, H11)** | La paginación es correcta. El horizonte fijo evita la persecución infinita. El lease con versión impide que un dueño tardío pise al siguiente. Además, limita la tasa de reenvíos a 1.600 por minuto y modo por ambiente, lo que corta el bucle de retroalimentación del incidente. Falta aislar fallos persistentes (H1). La protección interactiva dentro de la página es parcial: una cola de vencidos masivos retrasa la recuperación interactiva del mismo shard en rezago/100 minutos (10.000 → ~6 min; 100.000 → ~1 h). Para producción multicliente se requiere A3. |
| 5 | T4.22: reserva SOAP por emisor | **Aceptada (H12)** | Correcta para caja. Su efecto real: cada emisor tiene un único SOAP masivo en vuelo, así que el rendimiento masivo de un emisor es ≈ 1/latencia SOAP, sin importar cuántas series tenga. Ver §Escalamiento. |
| 6 | T4.23: conservar la secuencia fuerte del feed | **Aceptada para la etapa 4, con disparador (A5)** | La secuencia contigua por emisor es contrato público (inv. 9). Fragmentar la cabeza rompe los cursores. Hoy el límite real es SOAP (≤ 1 recepción masiva/s por ambiente), no el feed. El feed limita la importación bajo contención: 2.599 FeedWriteConflict durante la recuperación de 10.000 filas y unas 11 filas/s. Se mantiene, con el umbral de H6 para abrir A5. |
| 7 | T4.24: aislamiento operacional | **Aceptada para P-15; insuficiente para producción** | Para P-15 no se requiere un corte automático: la ventana es exclusiva, hay un solo emisor, el operador está presente y T4.19, T4.20 y T4.21 acotan la amplificación por diseño. Un corte automático alteraría además la medición. Para producción multicliente se requiere backpressure automático en el borde (A2), que es la única forma que no genera reintentos internos. La alarma debe detectar la amplificación (H5). |
| 8 | T4.25: recuperar esperas ORDER_HOLD antiguas | **Aceptada** | Misma transacción condicional, sin evento de feed adicional (prueba y M15). Las copias de la intención antigua terminan como ALREADY_DONE al quedar DONE, así que la cola del incidente colapsa sola. |
| 9 | T4.26: separar lote y solicitudes simultáneas | **Aceptada con ajustes (H6)** | La separación es correcta. `initial=9998 expired=9998 deferred=1` es el peor caso forzado (sin consumo en 360 s), no el comportamiento esperado. El p95 local de 449,84 ms no predice AWS. |
| 10 | T4.27: costo por mil terminados | **Aceptada con ajustes (H7)** | Ver §Costo. Ningún ahorro neto está demostrado sin medición en AWS. |
| 11 | T4.28: precondiciones de P-15 | **Aceptada (H14)** | Cubre recuperación, drenaje de las 12 colas, consumidores, regla y CloudTrail. |

## Integridad: pérdida, doble recepción, salto y bloqueo permanente

- **Pérdida de documentos: no.**
  - Ninguna mitigación borra intenciones ni filas.
  - La delegación deja la intención en DONE solo dentro de la misma transacción que marca `delegatedTurn` y comprueba al predecesor.
  - El despertar siempre es una intención nueva escrita en la transacción que libera, resuelve o declara el conflicto.
  - La expiración de mensajes SQS (4 días) no pierde trabajo: la intención PUBLISHED vencida se republica.
- **Doble recepción fiscal: no.**
  - La recepción sigue protegida por el turno (`inFlightAttemptId`, `turnVersion`), `claim/` con `If-None-Match` y la evidencia previa.
  - Los duplicados de mensajes llegan a un estado que ya avanzó y terminan en ALREADY_DONE, IGNORED o en el camino de R1 y R3, nunca en un número nuevo.
- **Salto de secuencial: no.**
  - La delegación nunca toma número.
  - El sucesor inmediato del cursor nunca se delega (M08).
  - El conflicto despierta al siguiente para declarar el hueco (M13).
- **Bloqueo permanente: no, con H1.**
  - Toda salida de ACCEPTED u ORDER_HOLD de un predecesor despierta al sucesor en la misma transacción.
  - La carrera entre delegación y conflicto queda serializada por la condición del cursor.
  - El único bloqueo encontrado es operativo y no fiscal: un registro venenoso detiene un shard del reconciliador. H1 lo corrige.

**Recomendación (no bloqueante):** añadir en etapa 5 un detector de serie detenida: una serie con cursor inmóvil durante más de 10 minutos, sin documento en vuelo y con una fila ORDER_HOLD en `nextToDispatch + 1` sin intención viva. Es O(series), protege contra regresiones futuras de los despertares y alimenta una alarma.

## Varios emisores y series

- El feed, las series, los slots SOAP por emisor y el `MessageGroupId` de las colas justas de SQS son por emisor. Un emisor grande no bloquea el desencolado de otro.
- La delegación no cruza lote, cliente ni generación. Cada lote de una misma serie aporta un vigilante: O(lotes).
- Recursos compartidos entre emisores:
  - tasa SOAP del ambiente;
  - concurrencia de `issue-bulk` (2) y del importador (2);
  - los 16 shards del reconciliador;
  - el elemento de tasa del limitador (`shards=1`).

  Todos están acotados y son justos por orden de llegada. La equidad sostenida entre clientes se demuestra en la escalera, y en producción se refuerza con A2.

## Escalamiento: límites reales y puntos calientes

| Recurso | Configuración actual | Límite estimado | Consecuencia |
|---|---|---|---|
| Recepción SOAP | `CERTIFICATION_LIMITS` en todos los ambientes (`composition/soap.py:49`): 2 llamadas/s por ambiente, 1 reservada para caja | ≤ 1 recepción masiva/s por ambiente: 86.400/día | 10.000 ≥ 2 h 47 min; 100.000 ≥ 28 h; 1M ≥ 11,6 días. 10M/mes no es alcanzable (A1). |
| Slots SOAP por emisor | 2, uno reservado | 1 SOAP masivo en vuelo por emisor | Rendimiento por emisor ≈ 1/latencia SOAP, sin importar sus series |
| Turno de serie | 1 en vuelo por serie (inv. 6) | ≈ 1/latencia SOAP | El paralelismo exige varias series y emisores |
| Cabeza del feed por emisor | Un elemento con escritura optimista | 30–100 escrituras/s estimadas; medir | Con 5–7 eventos por documento, 5–15 documentos/s por emisor. Hoy no limita el despacho; limita la importación bajo contención. |
| Importador | 2 concurrentes; observado ≈ 11 filas/s con contención | ≈ 40.000 filas/h | 1M filas ≈ 25 h de importación |
| `issue-bulk` | Concurrencia 2, lote de 1 | ≈ 20 mensajes cortos/s estimados | Suficiente tras T4.19; antes se saturaba con más de unas 1.200 filas en espera |
| Reconciliador | 16 shards × 4 páginas × 25 claves por modo | 1.600 claves/min por modo y ambiente | Red de seguridad; no debe estar en el camino normal |
| Limitador SOAP | `shards=1` | Un elemento de tasa por ambiente | Punto caliente al subir tasas en A1 |

## IAM y mínimo privilegio

- El único cambio IAM es `RECONCILE#<ambiente>` para el reconciliador: `GetItem` y `UpdateItem` restringido a `TransactWriteItems`, con `LeadingKeys` por ambiente. La prueba `test_reconciliation_checkpoint_access_is_exclusive_and_environment_scoped` lo fija.
- Las comprobaciones condicionales nuevas de T4.19 (`ConditionCheckItem` sobre `DOC#*` y `SERIES#<ambiente>#*`) y las escrituras del despertar ya estaban concedidas a `issue-bulk` e `issue-interactive` en `DISPATCH_ACCESS`.
- No hay permisos de más. La alarma no tiene permisos de acción, por decisión.

## Interacción entre los once PRs

- **T4.19 y T4.25:** comparten `guarded_hold` y la marca `delegatedTurn`. T4.25 solo es correcto con T4.19. Deben fusionarse en ese orden.
- **T4.19 y T4.20:** las intenciones delegadas quedan DONE y no entran en el retroceso. Los vigilantes difieren y reinician el contador.
- **T4.20 y T4.21:** el retroceso por intención y el presupuesto por minuto se componen. Los reenvíos por intención son logarítmicos en el tiempo de rezago y su tasa total está acotada a 1.600/min. Juntos eliminan el bucle de retroalimentación.
- **T4.21 y T4.24:** un shard detenido no se ve en `BulkPressure`. H1 añade su señal.
- **T4.22 y T4.20:** la denegación del limitador difiere con `retry_at` y reinicia el contador. No se cuenta como pérdida.
- **T4.24, T4.26 y T4.27:** los umbrales de alarma y los de la escalera deben salir de la misma medición. H5 y H6 los alinean.
- **T4.28 y T4.25:** la preparación exige el lote recuperado, que depende de T4.25 desplegado.
- La fusión conjunta no tiene conflictos de producto. `TRACEABILITY.md` se fusiona automáticamente.

## Costo y escalabilidad

### Supuestos

Las tarifas son de us-east-1 y deben verificarse con la API de precios antes de usarse como compromiso:

| Servicio | Tarifa |
|---|---|
| DynamoDB bajo demanda | USD 0,625 por millón de WRU y 0,125 por millón de RRU |
| Almacenamiento DynamoDB más PITR | USD 0,45 por GB-mes |
| SQS estándar | USD 0,40 por millón, más un recargo de cola justa supuesto en 0,10 por millón (AWS confirma el recargo; la tarifa de EE. UU. no está verificada) |
| Lambda ARM | USD 0,0000133334 por GB-s y 0,20 por millón de invocaciones |
| S3 | PUT USD 0,005 y GET 0,0004 por mil; Standard 0,023 por GB-mes; réplica con transferencia de 0,02 por GB |
| CloudWatch Logs | USD 0,50 por GB ingerido |
| SES | USD 0,10 por mil correos más 0,12 por GB de adjuntos |

Cantidades por documento terminado del carril masivo, estimadas desde el código y T4.16. Son las que T4.27 debe medir.

| Componente | Cantidad por documento |
|---|---|
| Procesamiento fiscal | 110 WRU, 45 RRU, 18 solicitudes SQS, 7 invocaciones y 1,5 GB-s, 13 PUT y 4 GET de S3 (T4.16), 10 KB de logs |
| Entrega | 20 WRU, 8 RRU, 3 solicitudes SQS, 1 invocación, 2 PUT y 2 GET, 1 correo con 90 KB de adjuntos |
| Almacenamiento | 8 KB en DynamoDB y 100 KB de evidencia fiscal en S3 con réplica |
| Infraestructura fija por ambiente | ≈ USD 28/mes: unas 40 métricas personalizadas, 52 alarmas, claves KMS y sondeo del reconciliador (unas 1,4M invocaciones/mes) |

Costo de una espera periódica antes de 4d: unos USD 5,2 por millón de ciclos. Cada ciclo son 3 solicitudes SQS, 4 RRU, 3 WRU, 1 invocación y 1 KB de logs. Con tasa masiva r = 1 documento/s, una fila k espera k segundos y cicla cada 60 s. El costo extra de un lote de N filas crece con N²/120.

### Antes y después, por volumen mensual (un ambiente de producción)

El volumen se recibe en lotes de hasta 10.000. El almacenamiento es solo el del primer mes. Las cifras son estimaciones en USD.

| Documentos/mes | Infraestructura fija | Procesamiento fiscal | Almacenamiento (mes 1) | Entrega electrónica | **Total después** | **Por mil después** | Espera adicional antes | **Total antes** |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 500 | 28,00 | 0,09 | 0,005 | 0,07 | 28,16 | 56,33 | 0,01 | 28,17 |
| 1.000 | 28,00 | 0,18 | 0,01 | 0,14 | 28,33 | 28,33 | 0,04 | 28,37 |
| 10.000 | 28,00 | 1,76 | 0,10 | 1,40 | 31,26 | 3,13 | 4,35 | 35,61 (saturación) |
| 100.000 | 28,00 | 17,61 | 0,97 | 14,02 | 60,60 | 0,61 | ≥ 43 | no viable |
| 1.000.000 | 28,00 | 176,14 | 9,73 | 140,17 | 354,04 | 0,35 | ≥ 435 | no viable |
| 10.000.000 | 28,00 | 1.761,43 | 97,28 | 1.401,67 | 3.288,38 | 0,33 | ≥ 4.349 | no viable; además supera la capacidad SOAP |

**Lectura de la tabla:**

1. **El beneficio de 4d no es de costo sino de viabilidad.** Antes de 4d, por encima de unas 1.200 filas en espera, el carril masivo no podía consumir los ciclos de espera. La cola crecía, vencían las publicaciones y los reenvíos agravaban el rezago: es lo observado en P-15. La columna «antes» desde 10.000 es un mínimo teórico de un sistema que en la práctica colapsa.
2. **Después de 4d el costo variable es lineal:** unos USD 0,32 por mil terminados. Lo dominan las escrituras PUT de evidencia fiscal (unos USD 0,075 por mil, el precio de la auditabilidad del inv. 4), las escrituras transaccionales de DynamoDB (unos USD 0,08) y el correo (unos USD 0,11).
3. **Por debajo de unos 100.000 documentos/mes domina la infraestructura fija.** El costo por mil no es un indicador útil en ese tramo. Se debe reportar como fijo más variable.
4. **A largo plazo domina el almacenamiento.** Con la retención fiscal de 7 años sin archivo ni transición, el almacenamiento acumulado de un documento cuesta unos USD 0,66 por mil a lo largo de su vida, más que su procesamiento. A 10M documentos/mes el almacenamiento llega a unos USD 6.600/mes en el mes 84. El bucket fiscal no tiene transición de clase (`infra/storage.py:52-75`) y los encabezados no tienen TTL (inv. 11). Ver A6.

### Mediciones que requieren AWS

Por cada escalón y en una ventana ociosa de igual duración:

- `ConsumedWriteCapacityUnits` y `ConsumedReadCapacityUnits` por tabla e índice.
- SQS `NumberOfMessagesSent`, `NumberOfMessagesReceived` y `NumberOfMessagesDeleted` por cola.
- Lambda `Invocations`, `Duration` y `Throttles` por función, con su memoria.
- Solicitudes S3 por tipo (CloudTrail de datos o métricas de solicitudes del bucket durante la ventana).
- `IncomingBytes` de logs.
- Envíos SES y tamaño de adjuntos.
- `TableSizeBytes` y `BucketSizeBytes` con su número de objetos.
- Conciliación con Cost Explorer por etiqueta, con una tolerancia de ±20 %.
- El tamaño real por documento en S3 y en DynamoDB, que fija A6.

## Propuestas de cambio de arquitectura y requisitos de escala

Estas propuestas no bloquean la fusión de 4d ni P-15. Son puertas con disparador objetivo. Se registran como issues y en `IMPLEMENTATION_PLAN.md` como «4e · Requisitos de escala».

| # | Propuesta | Puerta | Justificación |
|---|---|---|---|
| A1 | Límites SOAP por ambiente configurables (`PRODUCTION_LIMITS`) con shards de tasa > 1, elevados por escalones con evidencia del SRI: latencia, errores y rechazos por saturación | Antes de producción y antes de comprometer cualquier volumen > 2M/mes | Hoy la plataforma entera entrega ≤ 1 recepción masiva/s |
| A2 | Backpressure automático en el borde: cupo por emisor de filas masivas no terminales y de lotes abiertos. La API responde 429 con `Retry-After` y el importador no materializa por encima del cupo | Antes de habilitar lotes para más de un cliente en producción | Única forma de proteger a los demás clientes sin crear reintentos internos |
| A3 | Índice de vencimientos particionado por carril (`DUE#<env>#B<nn>` para el masivo) con ventana y presupuesto propios | Antes de producción multicliente; preferible antes del escalón de 100.000 | Elimina el bloqueo de cabeza de línea de la recuperación interactiva (decisión 4) |
| A4 | Token de publicación en el mensaje (`publication = publishCount` al publicar). El consumidor descarta y confirma las copias obsoletas | Condicional: si la escalera muestra reenvíos > 5 % de terminales o crecimiento de mensajes por terminal > 25 % | Mecanismo exacto (fencing) en lugar de la heurística temporal de T4.20 |
| A5 | Secuenciador de feed con un solo escritor por emisor: los eventos se escriben sin contención por documento y una proyección asigna `SEQ#` en bloques de hasta 99, conservando el contrato | Cuando los conflictos superen 300 por mil escrituras o se requieran > 10 documentos/s por emisor. Requiere ADR | Elimina el punto caliente del feed sin romper el inv. 9 |
| A6 | Ciclo de vida del dato: exportar a S3 los documentos terminales con más de N meses, manteniendo un índice mínimo en DynamoDB; transición de los objetos fiscales de 128 KB o más a Glacier Instant Retrieval a los 90 días | Antes de superar 1M documentos/mes | El almacenamiento de 7 años domina el costo de vida. Los objetos pequeños no se transicionan porque el mínimo facturable de esas clases es 128 KB. |

Se evaluaron y difieren dos opciones: la prefirma de sucesores fuera del turno, que toca los invariantes 3 y 6, y el envío en lote del SRI, que debe validarse con la ficha técnica vigente. No se justifican antes de medir A1.

## Orden recomendado de fusión

1. #149 (T4.18): ya aprobado.
2. #151 (T4.19), con H8.
3. #166 (T4.25), que depende de T4.19 y es necesario para la recuperación.
4. #161 (T4.20), con H1b, H3 y H9.
5. #162 (T4.21), con H1a, H1c, H4 y H11.
6. #163 (T4.22), con H12.
7. #165 (T4.24), con H5.
8. #164 (T4.23).
9. #169 (T4.26), con H6.
10. #167 (T4.27), con H7.
11. #168 (T4.28), con H14.

Cada rama incorpora `dev` con un commit de fusión, sin force push, antes de su PR. Tras cada fusión se ejecutan los controles completos en `dev`.

## Condiciones exactas para recuperar el incidente de dev

**Precondiciones (todas):**

1. Segundo dictamen de este bloque aprobado y los once PRs fusionados en `dev` en el orden anterior.
2. Dictamen aprobado del código de etapa 5 ya fusionado (`1e21bdd..45ea783`, H2). Sin él no hay despliegue.
3. El SHA desplegable es el merge final en `dev` de este bloque, siempre que todo su producto esté revisado. Worktree limpio y `aws sts get-caller-identity` del perfil de dev.
4. `cdk diff` sin contexto. Debe contener solo:
   - el código de todas las funciones de Stage 2;
   - la sustitución de la versión de `client-codelabs` y el avance del alias `active`;
   - las alarmas `BulkPressure` y `ReconcileRecordFailure`;
   - la política del reconciliador con `RECONCILE#`;
   - los cambios de etapa 5 que el dictamen del punto 2 enumere y autorice.

   Sin variable de corte. Cualquier otra diferencia detiene el despliegue.
5. Antes del despliegue, fotografía solo de lectura:
   - estado (`Enabled`/`Disabled`) y UUID de los cinco mappings, y estado de la regla `ReconcileDue`;
   - las tres profundidades y la edad del mensaje más antiguo de las 12 colas;
   - mensajes por DLQ, con huella de `intentId` y sin cuerpos;
   - cabecera del lote `f9efe4a9a443` (`importedThrough`, `closedAt`, `countsAreFinal`, conteos por estado);
   - contador de las cuatro series (`nextToDispatch`, `turnVersion`, en vuelo, hueco, `frozen`);
   - `lastSeq` del feed del emisor.

   Después del despliegue, comprobar que el estado de pausa no cambió.

**Secuencia:**

1. Habilitar primero `issue-bulk` con su concurrencia configurada (2), con el reconciliador todavía en pausa. Las copias antiguas terminarán como ALREADY_DONE o se convertirán en espera delegada (T4.25).
2. Muestrear cada 5 minutos:
   - profundidades;
   - enviados frente a eliminados de la cola masiva;
   - `BulkFiscalProgress`;
   - cursor y en vuelo de cada serie (no decrecientes);
   - `lastSeq` (no decreciente);
   - `IntentConsumerFailure`, DLQ y `FeedWriteConflict` (agregado).
3. Habilitar la regla `ReconcileDue` cuando la profundidad visible de `issue-bulk` sea < 100 durante 10 minutos, o a las 2 horas, lo que ocurra primero.
4. Habilitar los demás consumidores pausados en el orden en que se pausaron.

**Detención inmediata** (pausar `issue-bulk` y `ReconcileDue`; autorizado en dev, reversible, sin tocar datos):

- cualquier mensaje nuevo en una DLQ;
- `IntentConsumerFailure` con cualquier `error_type`;
- enviados > 1,5 × eliminados durante 15 minutos, pasados los primeros 30 minutos;
- una serie con cursor inmóvil más de 10 minutos, sin documento en vuelo y con una fila ORDER_HOLD en `nextToDispatch + 1` sin intención viva;
- `ReconcileRecordFailure` > 0;
- `BulkPressure` en ALARM más de 15 minutos;
- más de una recepción por clave de acceso fuera de R1 y R3, o un secuencial o clave nuevos para resolver una incertidumbre.

**DLQ al cerrar el lote:**

- **`issue-bulk-dlq`:** cotejar cada `intentId` con su intención y moverlo a la cola de origen con un move task. Debe resolverse como ALREADY_DONE, IGNORED o con su efecto normal.
- **DLQ del reconciliador:** contiene eventos de invocación con solo modo y shard. Cuando las 32 posiciones `RECONCILE#` hayan completado una pasada sin cursor, registrar su número y huella y eliminarlos uno por uno con `DeleteMessage`. Nunca `PurgeQueue`.

**Criterios de recuperación (todos):**

- `closedAt` presente y `countsAreFinal` verdadero.
- `importedThrough` = `rowCount` = 10.000.
- 10.000 filas terminales con conteo por estado. Toda fila no autorizada se explica con su código del SRI, en agregado.
- Una sola recepción por clave de acceso (salvo R1 y R3) y ningún secuencial ni clave nuevos.
- Cada serie con sus 2.500 `NUMBER#` propios, sin documento en vuelo, sin hueco, sin congelar y con `nextToDispatch` en el siguiente al último.
- Feed contiguo desde la línea base y sin eventos ORDER_HOLD duplicados por las esperas convertidas.
- Ninguna intención del lote en PENDING, CLAIMED o PUBLISHED.
- Las 12 colas con sus tres profundidades a cero en tres lecturas separadas 5 minutos.
- Todas las alarmas en OK.
- Reconciliador sin throttles ni `AsyncEventsDropped` durante 30 minutos.
- Se registran el consumo de la recuperación (SQS, Lambda, DynamoDB) y la evidencia en `stage-4-dev-evidence.md`, sección «Drenaje del lote anterior».

## Condiciones exactas de la escalera y de P-15

**Precondiciones:**

- Recuperación acreditada y revisada.
- `require_recovery` y `require_alarms_ok` en verde.
- SHA desplegado igual al revisado.
- Cinco consumidores y la regla habilitados.
- CloudTrail legible.
- Ventana exclusiva, sin otra carga que el muestreo de caja.

**Escalones 100, 500, 1.000 y 5.000:**

- Cada escalón usa un manifiesto nuevo repartido en cuatro series nuevas desde 1 y una serie de caja aparte, con al menos 20 muestras de caja concurrentes.
- Pasar al siguiente solo con `next_level` verde, incluidos los umbrales de H6:
  - mensajes por terminal ≤ 1,25 veces el escalón de 100;
  - reenvíos ≤ 5 % desde 1.000;
  - eficiencia ≥ 0,8 desde 1.000;
  - DLQ y throttles del reconciliador en 0;
  - conflictos de feed ≤ 300 por mil escrituras;
  - p95 de caja < 1 s.
- Drenaje completo entre escalones.
- Costo por mil con T4.27 completo. El variable de cada escalón ≤ 1,25 veces el de 1.000.
- Si se supera un umbral de reenvíos o de mensajes por terminal, se implementa A4 antes de continuar. Si se supera el de feed, se abre A5 con su ADR.

**P-15 (10.000 con reinicio en 5.000):** las ocho condiciones de T4.17 y T4.28 y los mismos umbrales de H6. Además:

- La ventana se planifica para al menos 4 horas: con la tasa actual, las recepciones masivas toman como mínimo 2 h 47 min.
- `verify` exige `checkpointCut = 5000`, la reanudación en 5.000, `IMPORT DONE`, 10.000 autorizados, recepción única, cuotas y p95 de caja < 1 s.
- Cualquier DLQ invalida la ventana. `FeedWriteConflict` en ALARM se mide pero no invalida.
- Al terminar, pase o falle, retirar el contexto, redesplegar sin él y verificar que el `cdk diff` queda vacío.
- #115 y #83 siguen abiertos hasta mi dictamen sobre los resultados.

## Criterios objetivos para cerrar la etapa 4

1. Bloques 4a, 4b, 4c y 4d sin hallazgos bloqueantes ni mayores abiertos, con sus segundos dictámenes aprobados.
2. Dictamen aprobado del código de etapa 5 desplegado en dev (H2).
3. Recuperación del incidente acreditada con todos los criterios anteriores.
4. Escalones 100, 500, 1.000 y 5.000 aprobados por `next_level` con los umbrales de H6.
5. P-15 aprobada y revisada. Se cierran #115 y #83.
6. Costo por mil terminados medido en 1.000 y 10.000 con el modelo completo de H7, conciliado con Cost Explorer dentro de ±20 % y separado en fijo y variable.
7. A1–A6 registradas como issues, con puerta y disparador en `IMPLEMENTATION_PLAN.md`. Su implementación no es requisito de la etapa 4, salvo A4 o A5 si la escalera los dispara.

## Respuestas a las preguntas de los reportes

**T4.19, cota por tramo y huecos dispersos.**

- La cota es un vigilante por tramo contiguo, por lote y por serie: O(lotes) por serie, aceptable.
- Cada tramo posterior a un número ausente debe conservar su vigilante, porque es quien alerta al ERP.
- No extender la delegación entre lotes: acoplaría ciclos de vida y clientes distintos, y el ahorro es marginal.
- Aprobado tal como está.

**T4.19, intenciones publicadas antes de la política.**

- T4.25 las convierte al vencer su espera, con la misma transacción.
- T4.20 y T4.21 acotan la recuperación.
- El procedimiento operativo es el de §Condiciones para recuperar el incidente de dev.

**T4.21, T4.22 y T4.24, umbrales iniciales.**

- Los umbrales de la escalera (H6) sustituyen a los iniciales.
- Los de `BulkPressure` se revisan con los datos del escalón de 5.000.

## Para Francisco

- El incidente tenía una causa estructural y ya está corregida en diseño: cada fila en espera consultaba su turno cada minuto, así que el trabajo crecía con el cuadrado del tamaño del lote. Con T4.19 crece linealmente.
- El costo variable estimado tras 4d es de unos USD 0,32 por mil documentos terminados. El fijo es de unos USD 28 por ambiente al mes. Estas cifras se confirman con la medición de la escalera.
- El límite real de volumen hoy no es AWS sino la tasa SOAP configurada: como máximo una recepción masiva por segundo por ambiente. Llegar a millones exige A1, una decisión que tomaré con evidencia de producción.
- A largo plazo, el mayor costo es guardar la evidencia fiscal 7 años. A6 lo resuelve antes de 1M/mes.
- No se despliega nada hasta corregir este bloque y revisar el código de etapa 5 que ya está en `dev`.

## Prompt para Codex

```text
Repositorio FrancisU20/CodelabsElectronicInvoicing. Lee AGENTS.md, docs/IMPLEMENTATION_PLAN.md y docs/reviews/block-4d.md completo. No escribas que Claude aprobó nada salvo que exista el archivo del dictamen y lo enlaces.

CONTEXTO DE NEGOCIO (decisión de Francisco):
- Se acepta mayor costo AWS si mejora el costo por transacción correctamente terminada.
- El objetivo es soportar 500 a 10.000 documentos por envío, evolucionar a millones y aislar clientes concurrentes, con rigor de sistema financiero: idempotencia, consistencia, concurrencia, backpressure, recuperación, aislamiento, orden, sin tormentas de reintentos, conciliación, costos predecibles y cero pérdidas o duplicaciones fiscales.

AUTORIZACIÓN:
- Fusiona #149 en dev ahora (aprobado). Merge commit, sin force push.
- En el resto de PRs aplica las correcciones con commits nuevos en su rama. Incorpora dev con commit de fusión cuando haga falta.
- No fusiones #151 ni los posteriores hasta el segundo dictamen.
- Decide los detalles técnicos sin preguntar, dentro del dictamen.

LÍMITES:
- Sin despliegues ni acceso a AWS, celcer, producción ni master en esta tarea.
- No cierres #115, #83 ni #148.
- Sin secretos, IDs de cuenta, ARN ni datos personales.
- Máximo dos rondas por puerta.

PASO 0 · Registrar el dictamen
- Rama docs/issue-148-block-4d-review desde origin/dev. Copia docs/reviews/block-4d.md tal cual desde el checkout principal y verifica con cmp.
- En el mismo PR añade a docs/IMPLEMENTATION_PLAN.md la sección «4e · Requisitos de escala» con A1–A6 (puerta y disparador, enlazando block-4d.md).
- PR con «Refs #115 #148». Fusiónalo.
- Crea un issue por cada A1–A6 en el Project Codelabs: Tipo Software, Etapa Entrada, Prioridad Alta para A1–A3 y Media para A4–A6, enlazando la sección del dictamen.

PASO 1 · Correcciones por PR (archivo, cambio y prueba exactos en la tabla de hallazgos)
- #151 (T4.19), H8:
  - test_guarded_hold_excludes_declared_cases[grant|gap_owner|revision]
  - test_predecessor_index_reassignment_rejects_the_wait
  - test_conflict_wake_rejects_a_successor_that_changed_after_reading[accepted|absent]
  - test_conflict_wake_clears_the_delegation_marker
  Sin cambios de producto.
- #161 (T4.20):
  - H1b: OutboxIntent.read acota missedDeliveries a [0, MAX_BACKOFF_POWER] y trata resumeAt no entero como None, sin excepción. Prueba test_intent_with_out_of_range_recovery_hints_uses_the_base_timer.
  - H3: test_interactive_recovery_keeps_the_base_publication_window.
  - H9: reconcile incrementa missed solo si resume_at != due_at. Pruebas test_long_bulk_deferral_is_not_a_missed_delivery y la aserción de missedDeliveries == 0 almacenado tras el diferimiento.
  - H10: corrige docs/reports/T4.20.md.
- #162 (T4.21):
  - H1a: reconcile_page aísla cada clave, registra reconcile_record_failure con keyHash de 12 hexadecimales y error_type, incrementa ReconcileRecordFailure y continúa. Prueba test_reconciliation_page_isolates_a_failing_record_and_keeps_it_due.
  - H1c: alarma ReconcileRecordFailure ≥ 1 en 5 minutos en stage2_alarms.py, con su prueba de síntesis.
  - H4: clasifica el carril con lane_for en lugar del literal "DOC#". Prueba test_reconciliation_page_serves_interactive_records_before_bulk_ones.
  - H11: un checkpoint inválido se registra, incrementa la métrica y se reemplaza con escritura condicionada a la versión leída. Prueba test_invalid_checkpoint_restarts_the_pass_without_operator_repair. La prueba de presupuesto usa el valor literal esperado 4.
- #163 (T4.22), H12: test_single_issuer_slot_keeps_bulk_progress.
- #165 (T4.24), H5 y H13:
  - Añade NumberOfMessagesSent y NumberOfMessagesDeleted (Sum, 5 min) al MathExpression de BulkPressure con la condición (sent > 3 * deleted) AND (depth > 1000).
  - Deriva 20000 de 2 * MANIFEST_MAX_ROWS y 360 de PUBLICATION_SECONDS.
  - Amplía test_bulk_pressure_uses_fiscal_progress_and_queue_pressure.
- #169 (T4.26), H6:
  - Añade a BulkStep: bulk_sent, bulk_deleted, redrives, dlq_messages, reconciler_throttles, feed_appends, feed_conflicts, receptions_per_second y configured_rate.
  - verified_rate exige DLQ y throttles en 0.
  - next_level exige frente al escalón de 100: mensajes por terminal ≤ 1,25x; reenvíos ≤ 5 % desde 1.000; eficiencia ≥ 0,8 desde 1.000; conflictos ≤ 300 por mil escrituras.
  - Casos parametrizados justo por encima y por debajo de cada límite.
- #167 (T4.27), H7:
  - Añade a LoadCost: table_storage_gb_months, backup_gb_months, replica_gb, replication_requests, kms_requests, api_requests y transfer_gb.
  - Añade IdleCost para la base ociosa de igual duración.
  - per_thousand resta la base ociosa y rechaza other sin clasificación.
  - Pruebas test_comparable_terminal_cost_subtracts_the_idle_baseline y test_cost_rejects_unclassified_components.
- #168 (T4.28), H14:
  - require_alarms_ok(session, prefix) falla si alguna alarma del despliegue no está en OK. Prueba test_load_requires_quiet_alarms.
  - Incorpora la llamada en _submit antes de require_recovery.
- #164 y #166: sin cambios.

PASO 2 · Verificación
- En cada rama: ruff check, ruff format --check, mypy --strict src infra simulators tests, pytest -m "not integration", fab guard --target origin/dev, cdk synth --no-lookups con destinos de ejemplo y sin credenciales, y escaneo de secretos.
- En una copia conjunta local de las once ramas corregidas (sin publicar) repite todo y reproduce las 29 mutaciones de block-4d.md con el mismo método: copia limpia por mutación, PYTHONPATH a la copia y origen verificado, sin bytecode ni caché, control positivo previo.
- Las 12 supervivientes (M03, M05–M07, M09–M11, M19, M20, M24, M25 y M27) deben quedar detectadas. Añade y reporta una mutación de control por cada corrección de producto: H1a, H1b, H5, H9 y H11.
- Actualiza TRACEABILITY.md y el reporte de cada tarea con las pruebas nuevas.

PASO 3 · Etapa 5 ya fusionada (H2)
- Prepara docs/reports/stage-5-delta-1e21bdd.md con:
  - el inventario de git diff 1e21bdd 45ea783 -- src infra por tarea y PR;
  - los cambios de infraestructura por stack (Foundation, Evidence, Stage 2), con la diferencia de síntesis;
  - los invariantes tocados, las pruebas y las mutaciones de cada tarea.
- PR documental con «Refs #124». Fusiónalo.
- Continúa los carriles de etapa 5 según stage-5-plan.md sin desplegar.

Código en inglés, sin comentarios, sin bucles, sin else tras return, un tipo por archivo, datos sintéticos.

Informe final en español:
- PR y SHA de cada corrección.
- Resultados de los controles por rama y conjuntos.
- Tabla de las 29 mutaciones más las de control.
- Issues creados.
- Bloque «Para Claude» con el texto exacto para pedir:
  (1) la segunda revisión del bloque 4d;
  (2) la revisión del tramo de etapa 5 ya fusionado (stage-5-delta-1e21bdd.md), requisito del despliegue de recuperación.
```
