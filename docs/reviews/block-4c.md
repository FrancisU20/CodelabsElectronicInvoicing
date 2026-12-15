# Revisión del bloque 4c · Aceptación y costo (T4.13–T4.17)

**Dictamen:** Cambios requeridos. El desarrollo local está aprobado; las correcciones afectan solo a los arneses de `dev` y a la trazabilidad.
**Commit revisado:** `5ccda9018889216b1650cf3d6aadc3411877ba4f` (`origin/dev`)
**Base:** `69e9dd2` (#110, cierre de 4b)

**Alcance de `69e9dd2...5ccda90`:** 19 archivos.
- Pruebas de aceptación, arneses de integración, reportes y `TRACEABILITY.md`.
- **Sin cambios en `src/`, `infra/` ni `simulators/`.** `git diff --stat 69e9dd2 5ccda90 -- src infra simulators` sale vacío.
- Por tanto, la plantilla sintetizada y el código desplegable son los de 4a + 4b ya revisados.

| PR | Tarea | Commit de fusión | Quality |
|---|---|---|---|
| #116 | T4.14 | `1a491e0` | SUCCESS |
| #117 | T4.16 | `63fede6` | SUCCESS |
| #118 | T4.13 | `fe8fe48` | SUCCESS |
| #119 | T4.15 | `82c1dc4` | SUCCESS |
| #120 | T4.17 | `5ccda90` | SUCCESS |

## Verificación ejecutada

Worktree aislado en `5ccda90`, sin credenciales:

| Comprobación | Resultado |
|---|---|
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 727 files already formatted |
| `uv run mypy --strict src infra simulators tests` | Success: no issues found in 600 source files |
| `uv run pytest -m "not integration"` | 1075 passed, 36 deselected |
| `pytest -m integration --collect-only` | 36 recolectadas. **Ninguna ejecutada** |
| `fab guard --target origin/dev` | Sin hallazgos. Solo el aviso conocido de ficha de decisión en HEAD separado |
| `cdk synth --no-lookups` con `infra/targets.example.json` | Sintetiza. Sin cambios de `infra/` ni de `src/` en el bloque: no hay GSIs nuevos ni costo fijo nuevo |

Las cifras coinciden con las del reporte (1.075 aprobadas y 36 de integración excluidas). No se ejecutó nada contra AWS.

## Mutaciones

Cada mutación corre en una copia aislada con `PYTHONPATH` al árbol mutado, `PYTHONDONTWRITEBYTECODE=1` y sin `__pycache__`.
- Primero corre contra las cinco pruebas de aceptación de 4c (35 casos).
- Si sobrevive, corre contra la suite completa.
- **Control sin cambios:** 35 y 1075 aprobadas.

| # | Mutación | Pruebas de 4c | Suite completa | Lectura |
|---|---|---|---|---|
| c01 | Replay de negocio sin comparar hash | Detectada (T4.14) | — | — |
| c02 | Replay de negocio sin `Idempotent-Replay` | Detectada (T4.14) | — | — |
| c03 | Transporte reutilizado sin comparar hash | Detectada (T4.14) | — | — |
| c04 | Reserva `RESERVED` no devuelve `IN_PROGRESS` | Detectada (T4.13 c) | — | — |
| c05 | `GET` no recupera la activación | Detectada (T4.13 a y b) | — | — |
| c06 | Reconciliador no activa un `COMMITTED` | Detectada (T4.13 b, reconciliador) | — | — |
| c07 | Checkpoint `through - 1` | Detectada (21 casos) | — | — |
| c08 | Sin la segunda guarda de tiempo tras leer la fila | Sobrevive | Sobrevive | **Equivalente en la práctica.** La guarda previa por posición (`batch_importer.py:59`) ya corta. La segunda solo cubre una lectura lenta, con 120 s de margen. Sin brecha real |
| c09 | Reanudar desde la fila 0 | Detectada (T4.17 local) | — | — |
| c10 | Sin `DATE_ORDER_VIOLATION` | Detectada (T4.15 d) | — | — |
| c11 | `TRANSMIT_OUT_OF_ORDER` aceptada | Detectada (T4.15 c) | — | — |
| c12 | `RECONCILING` no conserva el turno | Detectada (T4.15 b) | — | — |
| c13 | Bulk usa el slot reservado de caja | Sobrevive | Detectada (`test_bulk_lane_leaves_the_reserved_slot_when_rate_is_available`) | Cubierta en unidad. `_assert_bulk_window` de T4.15 no lo distingue (nota de calidad) |
| c14 | Pin de plantilla ignora el existente | Detectada (T4.16) | — | — |
| c15 | Revisión de lote escribe otro atributo | Detectada (T4.16) | — | — |
| c16 | Intervalo de revisión de 4 min | Detectada (T4.16) | — | — |
| c17 | Sin ampliación de retención al cierre | Detectada (T4.16) | — | — |
| c18 | Sin etiqueta de anchor confirmado (`PutObjectTagging`) | Sobrevive | Detectada (`test_post_recovers_same_document_after_interruption`) | **Confirma H8:** T4.16 no cuenta esa escritura |
| c19 | `LoadMetrics` acepta p95 de 10 s | Detectada (T4.17) | — | — |
| c20 | `LoadMetrics` acepta 400 SSM/s | Detectada (T4.17) | — | — |

**Resultado:** 19 de 20 detectadas, 17 por las propias pruebas de 4c. La única superviviente (c08) es equivalente.

## Dictamen por tarea

| Tarea | Dictamen | Motivo |
|---|---|---|
| **T4.13** Frontera · P-02(a–c) | **Cambios requeridos** | La parte local es correcta y completa en ambos formatos (16 casos). El arnés de `dev` no atribuye la activación al reconciliador, así que no demuestra H1 de 4b para ese rol (H1). |
| **T4.14** Replay · P-09 | **Aprobado** | Día 30 y día 31 sin `IDEM#`, misma y otra clave, `Location`, estado, conflictos con transporte igual y distinto, `BATCHREF#` intacto y una sola importación (`DONE`). |
| **T4.15** Orden · P-14(a–e) | **Cambios menores** | Los cinco escenarios están cubiertos con filas importadas y caja. El rendimiento por serie de `dev` se calcula con 2 + 1 documentos y no es una medición de throughput (H6). Afectan también H5 y H7. |
| **T4.16** Presupuesto | **Cambios menores** | 13N + 2, 14N + 2 y 15N + 2 se verifican, con +2 PUT y 2 retenciones por manifiesto. No cuenta el `PutObjectTagging` del anchor (H8). |
| **T4.17** Carga · P-15 | **Cambios requeridos** | El generador y la reanudación local son correctos. El reinicio en `dev` exige una configuración fuera de IaC (H2). Varias métricas de aceptación no tienen un procedimiento reproducible de captura (H3). |

### T4.13 · P-02(a–c)

- **Ambos formatos:** `pytestmark` parametriza `inline` y `manifest` en los tres casos (`test_batch_boundary.py:34-37`).
- **Consumidores activos:** `_run_consumers` (`:61-80`) ejecuta sobre el estado completo tras cada corte el publicador e importador (`_import`), firma y SOAP (`_advance` × 3). Comprueba filas, `HEAD` del feed, firmas y recepciones.
  - Es la forma determinista de "dejar correr" los consumidores: se ejecutan después del corte, no en paralelo.
  - Se acepta, porque el estado que verían es el mismo.
- **Antes de `COMMITTED`** (cortes tras anchor y tras reserva): sin decisión, `GET` da `NOT_FOUND`/`NOT_CONFIRMED`, y no hay filas, feed, firma ni SOAP. c05 lo confirma.
  - El abandono posterior por el reconciliador ya está cubierto en 4a (`test_batch_abandonment_expires_reservation_without_commit`).
- **Recuperación:** por `GET`, activador y reconciliador, con una sola activación. El segundo intento de activador y reconciliador es nulo y el replay devuelve el mismo ID. c06 y c07 lo confirman.
- **Ganador único:** A queda tras el anchor y B tras la reserva. A recibe `409 ADMISSION_IN_PROGRESS` y luego el ID de B. No hay `IMPORT` ni `ITEM#` del perdedor, y el manifiesto del ganador sigue disponible después de vencer staging. c04 lo confirma.
- **H1 en `dev`:** véase el hallazgo H1. El escenario del activador sí prueba su permiso, porque exige `activated: true` y la transacción incluye la intención `IMPORT` en `BATCH#`. El del reconciliador no lo prueba.

### T4.14 · P-09

- La precedencia del transporte se resuelve con el anchor de `admissions/`, que §7.5 conserva 90 días. `IDEM#` solo se escribe y ningún código lo lee (`admission_state.py:267`, `action_transaction.py:169`).
- Borrarlo el día 31 no ejercita una rama distinta. La prueba sigue siendo una barrera válida si alguien empieza a leer `IDEM#`. Es coherente con §4.1 y §7.5, sin hallazgo.
- Después de 90 días, sin anchor, el mismo transporte con contenido distinto dará `BUSINESS_KEY_CONFLICT`. Eso corresponde a D4/P1 en la etapa 5.

### T4.15 · P-14

| Caso | Prueba | Verificación |
|---|---|---|
| (a) | `test_imported_slot_wait_preserves_order_and_control_capacity` | 1042 importado en `WAITING_SLOT`, 1043 de caja en `ORDER_HOLD`, cero llamadas. La serie de control progresa en la ventana bulk |
| (b) | `test_import_restart_cannot_release_uncertain_turn_before_query` | Timeout, reinicio del importador y dos horas de reloj: sigue en `RECONCILING`. Se resuelve solo por consulta, con una sola recepción. c12 lo confirma |
| (c) | `test_imported_gap_requires_wait_or_a_void_before_dispatch` | `GAP_DECISION_REQUIRED`, `TRANSMIT_OUT_OF_ORDER` 422, `WAIT` y luego `SKIP_AND_CONTINUE` con `VOIDED`. c11 lo confirma |
| (d) | `test_imported_decreasing_dates_conflict_regardless_of_arrival` | `DATE_ORDER_VIOLATION` en ambos órdenes. c10 lo confirma |
| (e) | `test_imported_r1_preserves_fiscal_identity_and_advances_once` | Dos `attemptId` con sus pares, misma clave y mismo hash firmado, cero llamadas intermedias y un solo avance |
| Regresión de etapa 3 | `test_late_correction_excludes_next_batch_row_and_preserves_cursor` | La corrección tardía excluye la fila siguiente sin mover cursor ni fecha |

### T4.16 · Presupuesto

- Los PUT de origen por fila coinciden con la respuesta 6 corregida: 13, 14 y 15 según los catálogos. A eso se suman +2 por lote y +2 por manifiesto (PUT de staging y `CopyObject`).
- Retenciones: 2 por manifiesto, al confirmar y al cerrar. Sin claves repetidas.
- La recuperación del PDF y la repetición de la selección reutilizan el pin; c14 lo confirma.
- La revisión del lote abierto solo escribe `dueAt` cada 5 minutos; c15 y c16 lo confirman. El mantenimiento de `GSI_DUE` (dos escrituras de índice por cambio de clave) se declara aparte.
- **Comparación de CDK:** no hay prueba versionada, pero tampoco hace falta. El bloque no toca `infra/` ni `src/`, y la síntesis es la de 4b.
- **Límite del modelo:** el tramo de entrega se recorre con `DeliverySource` y `DeliveryJournal` invocados por la prueba, no por el worker de entrega. El conteo de 7N depende de esa secuencia, que reproduce la tabla (dos avisos con sus pares y eventos). T4.17 en `dev` debe contrastarlo con escrituras reales (H3).

### T4.17 · P-15

- **Generador:** 10.000 referencias únicas y secuenciales contiguos en cuatro series; el manifiesto queda por debajo del máximo de bytes.
- **Reanudación local:** con 200 filas, corte después de persistir el checkpoint en la 100 e importador reconstruido. Comprueba 100 y 200 filas con `batchId`, `batchPosition` y contadores exactos, y `ALREADY_DONE` al repetir. c07 y c09 lo confirman.
- **Caja concurrente:** las 20 solicitudes son secuenciales entre sí, pero concurrentes con el masivo. `busy()` exige antes y después autorizaciones parciales y lote abierto. Es lo que pide el plan: p95 de admisión de caja.
- **Duplicados y trazabilidad:** obtenidos directamente.
  - exactamente una recepción por clave de acceso en el simulador;
  - 10.000 claves distintas;
  - vínculo `ITEM#` ↔ documento ↔ `externalId` por posición;
  - pares de evidencia por intento;
  - contadores finales y 16 particiones observadas.
- **Métricas que dependen de insumos externos:**
  - `cold_starts`, `restarted_at` e `importer_offsets` (salen de registros del arnés);
  - STS y SSM por segundo, y slots y tasas SOAP por segundo y ámbito;
  - `anchor_reads`, `review_times_s` y contención del `HEAD`;
  - PUT de origen, retenciones y costo.
  
  Todas llegan en un JSON escrito a mano (`INVOICING_DEV_BATCH_METRICS`) sin procedimiento reproducible (H3).
- **`load_restart.py`:** véase H2.

## Matriz de cumplimiento

Leyenda: **L** = verificado localmente en este commit; **D** = pendiente en `dev`, preparado pero no ejecutado; **E5** = asignado a la etapa 5.

| Caso | Local | `dev` | Estado |
|---|---|---|---|
| **P-02(a)** cortes por paso, ambos formatos | L (T4.13) | No requerido | Desarrollo terminado |
| **P-02(b)** respuesta perdida | L (GET, activador, reconciliador) | D: `test_dev_recovers_committed_batch_without_client_retry` (requiere H1) | Verificación operativa pendiente |
| **P-02(c)** transportes competidores | L (T4.13) | No requerido | Desarrollo terminado |
| **P-02(d)(e)** restauración | — | — | E5 |
| **P-06** lote retenido en promoción | L (4b, `test_held_batch_imports_into_bulk_after_promotion_without_changing_environment`) | No requerido (simulación local, como T3.4) | Desarrollo terminado |
| **P-08** conflicto tras el 202 | L (4b, `test_p08_*`) | No requerido | Desarrollo terminado |
| **P-09** replay de lotes | L (T4.14) | No requerido (TTL no determinista) | Desarrollo terminado. PITR en E5 |
| **P-14(a–e)** orden entre carriles | L (T4.15) | D: `test_dev_measures_mixed_series_with_attempt_evidence` (orden y evidencia). El throughput lo acredita P-15 (H6) | Verificación operativa pendiente |
| **P-15** 10.000 filas | L parcial (generador, reinicio con 200, validación del medidor) | D: `test_dev_load_with_concurrent_cashier_and_halfway_restart` (requiere H2, H3 y decisiones D1 y D2) | Verificación operativa pendiente |

**Invariantes de AGENTS.md §5 tocados:**
- 1, 2, 3 y 13 (frontera y replay);
- 4, 5, 6 y 9 (orden y turno);
- 12 (presupuesto).

Todos tienen una prueba local que falla al romperlos (tabla de mutaciones). No hay invariante roto.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H1 | Mayor (antes de ejecutar T4.13 en `dev`) | `tests/integration/test_dev_batch_boundary.py:61-71, 85-95, 107`; `src/invoicing/composition/reconcile.py:35, 137-156`; `infra/stage2_stack.py:233` | Cada minuto, el reconciliador programado ejecuta a la vez la reconciliación y el monitor. El monitor invoca `admission-activator` para todo `COMMITTED` con más de 2 min (`COMMITTED_ALERT`). En el escenario del reconciliador, la decisión se escribe con reloj desplazado 15 min, así que la activación puede hacerla el activador. Además, la invocación explícita devuelve `{}` en todos los casos y la ausencia de `AccessDenied` no atribuye la escritura a un rol. Resultado: el escenario puede pasar sin que el rol del reconciliador escriba `BATCH#`, y no demuestra H1 de 4b para ese rol. En el escenario del activador, si `activate` llega después del monitor, devuelve `activated: false` y falla (falso negativo). | (1) Añadir en `tests/integration/dev_batch.py` una función que tome el rol de `api`, `admission-activator` y `reconciler` desde `get_function_configuration` y ejecute `iam simulate-principal-policy`:<ul><li>con `dynamodb:PutItem` sobre la tabla de estado y contexto `dynamodb:LeadingKeys=BATCH#<run>` y `dynamodb:EnclosingOperation=TransactWriteItems` debe dar `allowed`;</li><li>sin `EnclosingOperation` debe dar `implicitDeny`.</li></ul>Es solo lectura, determinista, y prueba la política desplegada.<br>(2) Nueva prueba `test_dev_batch_roles_can_write_the_import_intent`, marcada `integration`, que la use para los tres roles.<br>(3) En el escenario del activador, unir `prepare` y `activate` en una fase que invoque dentro de `COMMITTED_ALERT`.<br>(4) Describir el escenario del reconciliador como "recuperación verificada; atribución al rol no determinista". La atribución de H1 queda en (1). | Unidad local, sin AWS: `test_batch_role_simulation_requires_leading_keys_and_enclosing_operation`, con un cliente IAM falso. Debe verificar las entradas de contexto enviadas y rechazar un `implicitDeny`. Mutación: quitar `EnclosingOperation` del contexto debe romperla. |
| H2 | Mayor (antes de ejecutar T4.17 en `dev`; requiere la decisión D1) | `tests/integration/load_restart.py:74-93`; `infra/runtime_asset.py:51-55`; `tests/integration/test_dev_batch_load.py:71-78`; `src/invoicing/composition/intent_batch.py:59-65` | El reinicio exige cambiar a mano el código y el handler de `invoicing-dev-batch-importer` por `tests.integration.load_restart.handler`. El paquete de runtime solo copia `src/invoicing`, así que `tests/` no se despliega; no existe script de empaquetado ni de restauración. Es una deriva fuera de CDK. Además:<ul><li>usa `patch` sobre el atributo privado `_faults` y sobre el método de clase `S3ObjectStore.lines`;</li><li>mientras está instalado, cualquier otra importación de `dev` falla con `ValueError`, se reintenta y termina en la DLQ;</li><li>tras el corte, el mensaje vuelve a la cola recién a los 1.800 s de visibilidad.</li></ul> | Aplicar la opción que Francisco elija en D1. Con la recomendada (A):<ul><li>en `composition`, un adaptador de `FaultInjector` y de tiempo restante que solo se activa con `DEPLOYMENT_ENVIRONMENT=dev`, `FISCAL_ENVIRONMENT=certification` y la variable `INVOICING_IMPORT_HALT_AT_ROW`;</li><li>CDK define la variable solo con el contexto `invoicing:loadRestartRun=<run>` y únicamente en el stage `dev`;</li><li>retirar `load_restart.handler` y `patch`; el medidor de `manifestOffset` pasa a un registro estructurado del adaptador;</li><li>documentar en el reporte la recuperación esperada (redelivery a 1.800 s o republicación por el reconciliador) y cómo verificarla.</li></ul> | <ul><li>Unidad: el adaptador detiene tras persistir la fila N y no actúa en `production`, en `evidence` ni sin la variable.</li><li>Infraestructura: `test_load_restart_switch_exists_only_in_dev_with_context`, que exige que ni `prod` ni `evidence` tengan la variable y que `dev` la tenga solo con el contexto.</li><li>Mutación: ignorar la puerta de ambiente debe romper la prueba.</li></ul> |
| H3 | Mayor (antes de ejecutar T4.17 en `dev`; requiere la decisión D2) | `tests/integration/load_metrics.py:12-42`; `tests/integration/test_dev_batch_load.py:184-189` | Las métricas de aceptación llegan en un JSON escrito a mano, sin fuente ni consulta reproducible. Una cifra escrita a mano no acredita P-15. | Crear `tests/integration/load_telemetry.py`, de solo lectura, que construya `LoadMetrics` desde fuentes de la misma ventana (detalle en D2):<ul><li>registros de CloudWatch del importador: arranques en frío, `checkpointCut` y `manifestOffset`;</li><li>CloudTrail `lookup-events`: STS y SSM por segundo del rol del firmante;</li><li>evidencia de intentos en S3: llamadas SOAP por segundo y ámbito;</li><li>un muestreador del estado del limitador durante la ventana: slots;</li><li>versiones de objetos creadas en la ventana bajo los prefijos del emisor sintético: PUT de origen;</li><li>`describe_alarm_history` para las alarmas.</li></ul>Lo que no tenga fuente (por ejemplo `head_conflicts` por clave, `review_times_s` o costo facturado) pasa a observación declarada y se retira de las aserciones de aceptación. `INVOICING_DEV_BATCH_METRICS` se elimina. | Unidad local con respuestas falsas de Logs, CloudTrail y S3: `test_load_telemetry_builds_metrics_from_window_sources`. Debe agrupar por segundo, excluir eventos fuera de la ventana y fallar si falta una fuente obligatoria. Mutación: no filtrar por ventana debe romperla. |
| H4 | Menor | `tests/integration/load_metrics.py:38` | `set(self.importer_offsets) == {0}` convierte en criterio de aceptación una ineficiencia actual: la relectura desde el byte 0. Una optimización correcta, que reanude por rango, haría fallar P-15. | Exigir solo `len(importer_offsets) >= 2`, porque el reinicio relee, y reportar los desplazamientos como medición. | Ampliar `test_load_measurement_enforces_every_second_and_reports_budget_delta` con `importer_offsets=[0, 5000]`, que debe pasar. |
| H5 | Menor | `tests/integration/batch_traffic.py:60-62` | `receipt` exige exactamente un `ATTEMPT#`. Un R1 legítimo bajo carga haría fallar P-14 o P-15 sin defecto (falso negativo). | Aceptar uno o más intentos y exigir exactamente uno con resultado `RECEIVED` y su par. Cada intento debe tener su par request/result. La unicidad fiscal sigue en `calls[digest] == 1`. | Unidad local con almacén en memoria: `test_receipt_accepts_r1_and_requires_one_received_pair`. |
| H6 | Menor | `tests/integration/test_dev_batch_order.py:40-41` | El "rendimiento por serie" de P-14 se calcula con 2 + 1 documentos. Es una latencia, no un throughput. | Que P-14 en `dev` verifique solo orden y evidencia. Declarar en el reporte de T4.15 y en `TRACEABILITY.md` que el throughput por serie de P-14 lo acredita T4.17 (`seriesPerSecond`, `test_dev_batch_load.py:167-178`). Conservar el valor impreso como informativo. | Lectura del reporte y de la trazabilidad. |
| H7 | Menor | `docs/architecture/TRACEABILITY.md:285, 291, 297`; reportes T4.13, T4.15 y T4.17 | Las pruebas `test_dev_*` figuran junto a las locales sin indicar que no se han ejecutado. | Marcar cada una como "preparada; pendiente de ejecución autorizada en `dev`". | Lectura. |
| H8 | Menor | `tests/acceptance/test_batch_budget.py:142-150`; `src/invoicing/application/admission/admission_journal.py:168-171`; `admission_activator.py:64` | La activación del lote hace un `PutObjectTagging` sobre el anchor. Se factura en el tramo de PUT y la prueba no lo cuenta; c18 sobrevive a las pruebas de 4c. | Contar `set_tags` y exigir 1 por lote en ambos formatos. Documentar en el reporte de T4.16 la base de solicitudes facturables: 13N + 2 PUT + 1 etiquetado + retenciones. | La misma prueba parametrizada. c18 debe romperla. |
| H9 | Menor | `tests/integration/test_dev_batch_load.py:190-202` | De las alarmas solo se imprimen umbrales. No se registra si alguna cambió de estado durante la ventana ni se comparan con los valores observados (edad de `IMPORT`, DLQ, tamaño de staging). | Añadir `describe_alarm_history` de la ventana para las alarmas `invoicing-dev-*`. Fallar si una alarma de DLQ entra en `ALARM`. Reportar los picos observados frente a los umbrales. | Cubierto por la unidad de H3 (historial falso con una DLQ en `ALARM` debe fallar). |

**Clasificación:** ningún hallazgo afecta a código desplegable, IAM ni infraestructura. **Ninguno bloquea el despliegue de la etapa 4 en `dev`.**
- H1 debe corregirse antes de ejecutar T4.13 en `dev`.
- H2 y H3 deben corregirse antes de ejecutar T4.17.
- H4–H9 pueden ir en la misma corrección.

## Calidad

- **Hexagonal y SRP:** sin cambios de producción. Los arneses no introducen dependencias en `domain/` ni `application/`. La única intrusión es `load_restart.py`, que parchea internos; H2 la retira.
- **Fidelidad de los fakes:** las pruebas usan los almacenes en memoria ya revisados, con condiciones y `If-None-Match`. El tramo de entrega de T4.16 se orquesta desde la prueba (véase la sección de T4.16).
- **Acoplamiento entre pruebas (deuda D6, no bloquea):** las pruebas de 4c importan helpers privados de otros módulos de prueba (`_import`, `_advance`, `_post`, `_receiver`…). Además parchean nombres dentro de otros módulos de prueba:
  - `test_batch_order.py:61` sobre `test_bulk_dispatch.MemoryFaultInjector`;
  - `test_batch_budget.py:46` sobre `test_batch_reservation.MemoryObjectStore`.
  
  Si se renombra un import en esos módulos, la prueba deja de inyectar sin fallar de forma evidente. Conviene moverlos a un rig compartido en `tests/fakes` cuando se divida D2, en la etapa 5.
- **Pruebas que podrían pasar con producción rota:** solo el escenario del reconciliador en `dev` (H1). Las locales fallan ante cada mutación relevante.
- **Seguridad y privacidad:** solo datos sintéticos; las salidas de `dev` imprimen huellas y tiempos.
  - `_require_dev_simulators` verifica el simulador de correo y que el segundo emisor no esté en la lista de SES.
  - `_upload` valida el host del bucket de staging.
  - Sin secretos en el repositorio. El token del segundo cliente se lee del entorno.
- **Costo:** sin recursos nuevos. Estimación propia, no medida, del ensayo de 10.000 filas en `dev`: unos 140 mil PUT de S3 y escrituras DynamoDB bajo demanda, del orden de pocos USD. T4.17 debe medirlo (H3).
- **Muestra de caja:** con 20 muestras, el p95 inclusivo es casi el máximo. Es aceptable como criterio estricto; si Francisco quiere un p95 estadístico, subir a 100 muestras sin cambiar el umbral.

## Decisiones de arquitectura e infraestructura

**D1 · Mecanismo del reinicio a 5.000 filas en `dev` (decide Francisco; señal de infraestructura: configuración nueva y cambio manual de una función desplegada).**
- **A (recomendada):** interruptor de parada solo en `dev`, gestionado por CDK con un contexto explícito y activado y desactivado por despliegue autorizado.
  - Mantiene IaC como fuente de verdad, elimina `patch` y no despliega `tests/`.
  - Coste: una rama de composición protegida por ambiente, con prueba de síntesis que impide su presencia en `prod` y `evidence`.
- **B:** mantener el envoltorio con un script que empaquete `tests/`, guarde el `CodeSha256` y el handler, los cambie y los restaure.
  - No se recomienda: deriva fuera de CDK, operación manual sobre una función con nombre de producción y riesgo de olvidar la restauración.
- **C:** sustituir el reinicio forzado por la continuación natural entre invocaciones, más la prueba local de caída.
  - Exige cambiar el criterio de P-15 ("reinicio a mitad"). No se recomienda.

**D2 · Fuentes de telemetría de P-15 (decide Francisco).** Propuesta:

| Métrica | Fuente reproducible | Carácter |
|---|---|---|
| Arranques en frío, corte y relecturas | CloudWatch Logs del importador | Aceptación |
| STS ≤ 600/s y SSM ≤ 40/s | CloudTrail `lookup-events` del rol del firmante. Requiere que el trail registre eventos de lectura de administración; si no, observación | Aceptación si hay fuente |
| Llamadas SOAP por segundo y ámbito | `createdAt` de `attempts/*.request.json` y carril del intento | Aceptación |
| Slots por segundo | Muestreador de solo lectura del estado del limitador durante la ventana | Aceptación |
| Lecturas del anchor por firma, revisiones del lote y contención del `HEAD` | Sin fuente sin instrumentar | Observación. No se añade instrumentación de producción sin otra decisión |
| PUT de origen y retenciones | Versiones creadas en la ventana bajo los prefijos del emisor sintético; las retenciones salen de `HeadObject` del manifiesto | Aceptación frente a T4.16 |
| Costo por 1.000 | Conteos medidos × precios públicos | Estimación declarada, no facturación |

## Condiciones previas al primer despliegue de la etapa 4 en `dev`

1. Este dictamen registrado en `dev`, copiado sin cambios.
2. Autorización expresa de Francisco para desplegar 4a + 4b + 4c (código de 4a + 4b) en `dev` por el flujo habitual.
3. Antes de desplegar:
   - confirmar la cuenta con `aws sts get-caller-identity` en el perfil `codelabs-invoicing-dev`;
   - confirmar que ninguna prueba de carga ni configuración temporal está activa.
4. Tras el despliegue, humo de regresión ya aceptado (`test_dev_pilot.py`, `test_dev_sqs_recovery.py`) antes de cualquier ensayo de lotes.

Las correcciones H1–H9 no son requisito para desplegar. H1 sí lo es para ejecutar T4.13 en `dev`, y H2, H3, D1 y D2 para ejecutar T4.17.

## Pruebas pendientes en `dev` (ninguna se da por demostrada)

| # | Prueba | Requisito previo | Qué acredita |
|---|---|---|---|
| 1 | `test_dev_pilot.py` y `test_dev_sqs_recovery.py` | Despliegue | Regresión de etapas 2–3 con el código de la etapa 4 |
| 2 | `test_dev_batch_roles_can_write_the_import_intent` (nueva, H1) | Despliegue + H1 | Permiso desplegado de `BATCH#` para `api`, activador y reconciliador |
| 3 | `test_dev_recovers_committed_batch_without_client_retry` (4 casos) | 2 | P-02(b) en ambos formatos: recuperación real sin reintento del cliente |
| 4 | `test_dev_measures_mixed_series_with_attempt_evidence` | Despliegue + H5 | P-14 en `dev`: orden y evidencia por intento entre carriles |
| 5 | `test_dev_load_with_concurrent_cashier_and_halfway_restart` | D1, D2, H2, H3, H4, H5, H9 y ventana exclusiva | P-15 completo |

## Etapa 5 (sin cambios)

P1, D4, P-02(d)(e), P-03 secuencia 1, P-05 y P-09 con PITR, el ensayo de restauración en `dev` y P-12 completo siguen en la etapa 5. Este bloque no los modifica ni los adelanta.

## Respuestas de cierre

- **a. ¿Está cerrado el desarrollo local de 4a, 4b y 4c?** Sí para el código desplegable: 4a y 4b aprobados, 4c sin cambios de producción y con pruebas locales aprobadas. Los arneses de `dev` de 4c requieren H1–H9.
- **b. ¿Hay defectos que corregir antes de desplegar?** No en el código ni en la infraestructura. Los hallazgos están en los arneses de `dev` y en la trazabilidad.
- **c. ¿Está técnicamente listo el despliegue conjunto en `dev`?** Sí, con las condiciones previas de arriba y la autorización expresa de Francisco.
- **d. ¿Qué requiere el ensayo de 10.000?**
  - decidir D1 y D2, e implementar H2, H3, H4, H5 y H9;
  - una ventana exclusiva con cachés frías, segundo emisor sintético, SOAP simulado de baja latencia y correo simulado;
  - cuatro series con 2.500 números libres y una serie de caja con 20;
  - si se elige A en D1, activar el interruptor por despliegue autorizado y desactivarlo al terminar;
  - autorización de despliegue y operación.
- **e. ¿Qué falta para cerrar la etapa 4?** Las cinco pruebas de `dev` de la tabla aprobadas con evidencia sanitizada y revisadas, el issue #83 actualizado con los resultados y la revisión de esa evidencia.
- **f. ¿Puede empezar la etapa 5 local?** Sí. La etapa 5 local no depende de los resultados de `dev` de la etapa 4. Condiciones:
  - desplegar la etapa 4 y ejecutar las pruebas 1–4 pronto, no en la fase final, porque son baratas y detectan problemas de IAM e infraestructura que la restauración de la etapa 5 hereda;
  - P-15 puede agruparse en la ventana final de aceptación;
  - nada llega a `prod` ni a `master` como etapa cerrada sin las cinco pruebas aprobadas.
- **g. Issues:**
  - **Se puede cerrar ya:** #112 (T4.14), sin hallazgos ni parte en `dev`.
  - **Cerrar al fusionar la corrección:** #114 (T4.16), por H8.
  - **Mantener abiertos hasta su ejecución en `dev`:** #111 (T4.13), #113 (T4.15) y #115 (T4.17).
  - **Mantener abierto hasta el cierre completo de la etapa 4:** #83.

## Para Francisco

- **Desplegar la etapa 4 en `dev`:** técnicamente listo. Necesita tu autorización expresa.
- **Decisiones antes del ensayo de 10.000:**
  - D1: recomiendo el interruptor de `dev` gestionado por CDK;
  - D2: fuentes de telemetría.
- **Corrección única para Codex:** H1–H9, en un PR de pruebas, documentación y, si apruebas D1-A, la composición y el CDK del interruptor.
- **Riesgo que vigilar:** hasta ejecutar la prueba 2, H1 de 4b sigue demostrado solo en la plantilla, no en la política desplegada.

## Contraverificación independiente de 4c en 5ccda90

**Dictamen vigente para este SHA — cambios requeridos en la aceptación.** Se conserva arriba el dictamen original con sus datos y numeración. Esta sección vuelve a revisar el mismo código. No acredita que H1–H9 estén corregidos, no autoriza P-15 y no constituye la segunda revisión de una versión corregida.

### Reproducción

- Base `69e9dd2`, objetivo `origin/dev@5ccda9018889216b1650cf3d6aadc3411877ba4f`. Verificado con `git fetch origin dev`, `git rev-parse origin/dev` y `git diff --stat 69e9dd2...5ccda90`. Son 19 archivos, 1.747 altas en pruebas, trazabilidad y reportes. Sin cambios de producto. Para excluir el trabajo parcial de otra rama utilicé el checkout limpio del padre `c865115`, con el mismo árbol Git que el merge, `33475557dd4efca337723a85445fc5413e948dad`. `git diff --exit-code 5ccda90 HEAD` salió vacío.
- `uv run ruff check .` sin hallazgos. `uv run ruff format --check .` dio 727 archivos conformes. `uv run mypy --strict src infra simulators tests` verificó 600 archivos sin errores. `uv run pytest -m "not integration"` dio **1.075 aprobadas, 36 excluidas** en 26,57 s. `fab guard --target origin/dev` terminó con código 0 y una advertencia por falta de ficha activa con alcance en la rama ya integrada. No acredita la ficha de cada PR.
- `cdk synth --app 'python -m infra.app' --no-lookups` con `infra/targets.example.json`, sin credenciales, en ambas revisiones. Diez plantillas de stages, mismos identificadores, tipos e índices. Las únicas diferencias encontradas entre los recursos fueron metadatos de las dos funciones de simulación. Sin nueva capacidad fija atribuible a 4c. Esta comparación no mide consumos ni facturas.
- Se revisaron el plan, los anexos 01 y 02, §4.1, §6–8, §13, §16–17, la trazabilidad y los [lineamientos de 4b](block-4b.md#lineamientos-para-4c). Para el presupuesto se aplican la [respuesta 6 corregida](stage-4-plan.md#respuesta-6-corregida-sustituye-a-la-anterior) y H5 de [4a](block-4a.md). No se usaron credenciales, servicios reales ni pruebas de integración.

### Resultado por tarea y matriz de cierre

| Tarea o caso | Evidencia propia en el árbol revisado | Decisión |
|---|---|---|
| T4.13, P-02(a–c) | `test_batch_boundary.py:34–150`, 16 casos. Se ejecutan consumidores sobre el estado congelado tras cada corte. El GET previo falla y no aparecen filas, feed, firma ni SOAP. Tras decidir, GET, activador o reconciliador recuperan el mismo ID. Dos transportes intercalados dejan un solo ganador con manifiesto legible. | Correcto en memoria. No se ensayan Streams concurrentes reales. Cambios H1 y H10 antes de operar. P-02(d,e) requiere PITR en etapa 5. |
| P-06 y P-08 | `test_bulk_dispatch.py:160–180` mantiene certificación tras promoción simulada. `test_batch_feed.py:48–82` cubre conflicto posterior al 202, consulta, feed y resincronización. | Evidencia local de 4b incluida en la suite. No se simuló una promoción operativa nueva. |
| T4.14, P-09 | `test_batch_replay.py:39–85`, dos formatos. Día 30 y borrado controlado al día 31. Se conserva BATCHREF#, ID, estado, Location, cabecera de replay, checkpoint y el único IMPORT DONE. Se diferencian ambos conflictos 409. | Aprobado local. Se verifica el estado posterior al borrado, no el instante de TTL real. PITR queda en etapa 5. |
| T4.15, P-14(a–e) | `test_batch_order.py:107–271`, siete casos. (a) Espera de cupo con 1043 retenido y control independiente. (b) Reinicio, dos horas simuladas y consulta por el poller. (c) WAIT, SKIP_AND_CONTINUE, VOIDED y rechazo fuera de orden. (d) Fecha decreciente en ambos órdenes. (e) R1 con dos pares, misma identidad y avance único. La corrección con permiso excluye al siguiente sin retroceder. | Local conforme con refuerzo V12. H5–H7 antes de acreditar el ensayo. En dev, tres documentos acreditan orden y tiempos individuales. El rendimiento sostenido queda en P-15. Sin RELEASE_TURN. |
| T4.16 | `test_batch_budget.py:45–166`, siete casos. Para N=2 se cuentan 28/30/32 PUT en línea y 30/32/34 con manifiesto. Los dos extra cubren staging y copia. Dos ampliaciones por manifiesto. Los pins se reutilizan. Una actualización de dueAt cada cinco minutos implica 288 revisiones diarias por lote abierto, aparte del mantenimiento de GSI_DUE. | H8 y H13. Son conteos del modelo, sin WRU facturadas ni medición real de los dos avisos. |
| T4.17, P-15 | `test_batch_load.py:35–150`, tres casos. Genera 10.000 filas en cuatro series. Materializa 200 con corte en la 100 y nueva instancia. Las muestras del medidor son sintéticas. | Parcial. H2–H5, H7, H9–H12. No se han probado 10.000 firmas ni el reinicio en la 5.000 en dev. |

### Mutaciones adicionales

Cada fila usa una extracción temporal independiente de `git archive 5ccda90`, `PYTHONPATH=<copia>/src:<copia>`, `PYTHONDONTWRITEBYTECODE=1` y comprobación de ausencia de `__pycache__`. El control ejecutó primero sin cambios el módulo indicado por la tarea. Se cambió una sola expresión por copia y se ejecutó la suite local completa para cada superviviente del módulo. Las cantidades de fallos son independientes, no acumulativas.

| ID | Mutación | Control | Resultado |
|---|---|---:|---|
| V1 | Omitir activación al consultar en `admission_service.py:180` | 16 | 4 fallos de frontera, incluido `test_batch_cut_exposes_only_decided_work`. |
| V2 | Ignorar el digest en `_business_replay` | 2 | 2 fallos de `test_batch_replays_at_day_thirty_and_after_transport_expiry`. |
| V3 | Aceptar fecha decreciente en `series_turns.py:302` | 7 | 2 fallos de `test_imported_decreasing_dates_conflict_regardless_of_arrival`. |
| V4 | Omitir `extend_closed_manifest` al cerrar | 7 | 3 fallos de presupuesto con manifiesto. |
| V5 | Omitir `set_tags` en `admission_journal.py:171` | 7 | Sobrevive en T4.16. Cuatro fallos en la suite, incluido `test_post_recovers_same_document_after_interruption`. Confirma H8. |
| V6 | Guardar checkpoint una fila atrás | 3 | Falla `test_load_resumes_halfway_with_exact_counters_and_row_links`. |
| V7 | Admitir 601 STS/s | 3 | Sobrevive a las 1.075. Brecha real del límite, H11. |
| V8 | Aceptar p95 igual a 1.000 ms | 3 | Falla `test_load_measurement_enforces_every_second_and_reports_budget_delta`. |
| V9 | Permitir desplazamientos distintos de cero conservando dos lecturas | 3 | Sobrevive a las 1.075. Cambio deseable según H4. El original rechaza [0, 5000] en una prueba directa. |
| V10 | Quitar la segunda comprobación de tiempo en `batch_importer.py:72` | 3 | Sobrevive a las 1.075. Diferencia observable con lectura lenta, H14. |
| V11 | Permitir segundo aviso aunque el inicial ya fuera autorizado | 7 | Sobrevive al presupuesto. La suite lo detecta en `test_authorized_notice_is_skipped_when_initial_used_authorized_evidence`. |
| V12 | Consumir sin reintentar el 1043 vencido con turno ocupado en `series_turns.py:211–212` | 7 | Sobrevive a T4.15. La suite lo detecta en `test_p14_waiting_for_dispatch_slot_keeps_the_following_number_out`. |

**Balance:** 6 detectadas en el módulo, 3 adicionales en la suite y 3 supervivientes. V10 corrige la lectura anterior de c08 como equivalente. Con `ImportRig` y tiempo restante de 120002, 120001, 119999 y 119998 ms, la implementación devuelve RETRY sin escribir y checkpoint 0. Al omitir la segunda guarda, escribe la posición 1 y deja checkpoint 1. No demuestra corrupción de datos en el original. Demuestra que la guarda preserva el margen al cruzar el límite durante la lectura.

### Hallazgos complementarios y resolución

Se mantienen H1–H9 de la tabla original. Los siguientes puntos delimitan cómo verificarlos y qué pruebas adicionales se necesitan.

| ID y severidad | Evidencia e impacto | Corrección y prueba |
|---|---|---|
| H10 · Mayor antes de operar | `tests/integration/dev_batch.py:55–79`, `test_dev_batch_boundary.py:48–58`. El arnés crea el contexto desde el identificador indicado y llama a admisión sin los controles de `m2m_handler.py:105–115`. Tampoco comprueba el destino del poller, independiente en `composition/soap.py:37–45,104–111`. Una mala configuración puede iniciar la prueba con un cliente ajeno, dejar filas bloqueadas o consultar un destino no validado. Es un riesgo del arnés privilegiado. | Antes de preparar o subir nada, comprobar con lectura fresca `ClientAccess.profile` y `permits`, segundo emisor sintético, certificación y URL exacta del simulador para ambos carriles y poller. Mantener el control de correo. `test_dev_batch_preflight_rejects_unbound_client_or_foreign_poller` debe rechazar cada desvío con cero escrituras e invocaciones. |
| H11 · Mayor para P-15 | `load_metrics.py:31–49,69–103`. Reproducción con 10.000 muestras por operación de [0,0,0,0,0,1], STS y SSM de un segundo cada uno y un único PUT. El medidor aceptó una llamada bulk/s con cero llamadas totales y calculó −140.003 PUT adicionales. No identifica una ventana incompleta. | En H3 comprobar procedencia, ventana, cobertura y coherencia por segundo. Bulk no excede ni total ni ámbito aplicable. Una fuente sin cobertura no equivale a cero. Separar mínimos obligatorios de desviaciones legítimas por variantes. Ampliar `test_load_telemetry_builds_metrics_from_window_sources` con hueco, contradicción, 600/601 STS y 40/41 SSM, historial de DLQ y permiso de lectura ausente. |
| H12 · Mayor para P-15 | `test_dev_batch_load.py:96–117,120–170`. El mismo conteo parcial antes y después admite un lote detenido. Se agrupa por posición y no por serie fiscal observada. Se verifica una recepción por clave conocida pero se omiten claves inesperadas. | Registrar intervalo UTC de caja, exigir actividad masiva correlacionada en él y distribuir las 20 muestras en la corrida. Validar la clave con `AccessKey.decode` frente a fecha, ambiente, emisor sintético, serie y secuencial esperados. Conciliar recepciones de la ventana y series reservadas, separando caja y otras corridas. `test_load_rejects_stalled_cashier_window_wrong_series_or_extra_reception` debe fallar en los tres casos. No registrar claves. |
| H13 · Menor, costo | `test_batch_budget.py:96–108` fuerza dos avisos exitosos en una solicitud ya autorizada cambiando el intento. `delivery_worker.py:71–93` omite el segundo en ese caso o crea una solicitud diferenciada. V11 confirma el límite de la prueba. | Conservar la base teórica de §13.1. Agregar `test_batch_delivery_budget_tracks_actual_notice_variants` con el worker y proveedor falso. Comparar inicial autorizado que omite el segundo contra inicial firmado seguido de autorizado, separando solicitudes, variantes, pins y eventos. |
| H14 · Menor, cobertura | V10 y V12. La prueba de incertidumbre en `test_batch_order.py:126–155` no reentrega 1043 tras avanzar el reloj. En una ejecución auxiliar del original lo reentregué antes de la consulta y observé RETRY y turno 1042. | Añadir `test_import_stops_when_read_consumes_checkpoint_margin` con reloj controlado y cero materializaciones. Ampliar el caso (b) conservando el ID de 1043 y reprocesándolo antes de consultar. Exigir RETRY, sin claim ni SOAP adicional y cursor intacto. |

### Decisiones de diseño, seguridad y costo

- **D1-A ya elegida.** Usar composición y CDK. La variable de corte solo puede aparecer en el importador dev con contexto explícito. Verificar ambiente fiscal con el valor canónico `FiscalEnvironment.CERTIFICATION` y asociar el corte a la corrida seleccionada, sin afectar lotes ajenos. El paquete no contiene `tests/`. No sustituir el handler ni parchear privados. Medir el checkpoint durable y la recuperación por reconciliación o reentrega. Un borrado de caché no demuestra por sí solo un reinicio de proceso.
- **D2 ya elegida, con una precisión de medición.** `dispatch_invoice.py:99–125` registra la solicitud **antes** de obtener cupo. `createdAt` es fecha de registro. `authorization_poller.py:149–162` adquiere y consulta sin escribir una solicitud de recepción por cada consulta. Conservar S3 para identidad y pares. Para acreditar tasa efectiva cotejar con SHARD y WINDOW de ambas operaciones (§8, `soap_limiter.py:58–74,182–200`) antes de su TTL de 120 s. Declarar el intervalo y cobertura del muestreo de slots. No asumir que un muestreo discreto vio cada máximo ni que un holder identifica el carril. Sin atribución fiable, dejar el criterio pendiente. Correlacionar los segundos de caja con tráfico bulk.
- **Costo.** El HEAD de la versión de manifiesto acredita retención actual, no el historial de dos ampliaciones. Las versiones S3 no cuentan etiquetados ni peticiones fallidas. Separar evidencia observada, operaciones modeladas y estimación por 1.000 con precios y fecha. Incluir las rutas de `claim/` por RUC sintético y `deliveries/` por documento, no solo prefijos de issuerId. No exportar esos identificadores. El tiempo de revisión configurado, las 16 particiones y los umbrales no prueban la latencia observada. Contención del feed, lecturas de anchor y revisiones sin fuente quedan como observaciones. No pedir una cifra manual.
- **Calidad.** Se respeta la separación del núcleo y los adaptadores en el diff. Las pruebas usan servicios reales con dobles condicionales y reloj controlado. El aislamiento del tiempo no reproduce IAM, retrasos de índices, redelivery real ni concurrencia de Streams. Separar adquisición de muestras, evaluación y presentación. Los parches de imports y helpers privados en `test_batch_order.py:48–68` y `test_batch_budget.py:45–49` quedan como D6 para T5.1. No hay razón para crear otro importador. Usar solo salidas agregadas y huellas, incluso en errores.

### Decisión de cierre y continuidad

1. **4a y 4b cerrados en desarrollo. 4c integrado localmente con correcciones pendientes.** Se admite la base funcional local. Falta hacer fiables los arneses. La etapa 4 completa sigue abierta.
2. **Despliegue ordinario.** No encontré un cambio desplegable de 4c que impida desplegar 4a y 4b. Registrar antes el dictamen, revisar Quality y el diff del ensamblado, confirmar identidad de dev y simuladores, ausencia del contexto y de la variable temporal. Repetir la revisión del código desplegable que introduzca H2. Esta revisión no ejecuta ni autoriza despliegues.
3. **Orden operativo.** Tras la revisión aplicable y con autorización, ejecutar primero `test_dev_pilot.py` y `test_dev_sqs_recovery.py`. Luego `test_dev_batch_roles_can_write_the_import_intent` (por crear), `test_dev_recovers_committed_batch_without_client_retry` en sus cuatro variantes y `test_dev_measures_mixed_series_with_attempt_evidence`. Simular IAM acredita la política evaluada, sin probar la identidad del escritor de cada transacción. Para reconciliación, declarar la atribución indeterminada cuando corresponda. Guardar tiempos y conteos sin datos sensibles.
4. **P-15 al final.** Tras revisar H1–H14 y autorizar expresamente la ventana, ejecutar `test_dev_load_with_concurrent_cashier_and_halfway_restart` con simuladores, cachés frías, cuatro series de 2.500 filas y una de caja, captura reproducible y corte tras la posición 5.000. Comprobar recuperación, quitar el contexto por CDK y verificar la ausencia del interruptor. Sin esa evidencia, sin revisión de los resultados o con fuentes obligatorias incompletas, no cerrar #83.
5. **Etapa 5 local viable.** Priorizar el plan y T5.1, mantener el humo y las comprobaciones baratas de IAM, P-02 y P-14 antes de depender de ellos para restaurar. Reservar P-15 para la aceptación final. P1 ya fija 409 `SOURCE_PAYLOAD_EXPIRED` tras cierre más 90 días para reentrega o corrección de filas. D4 conserva admissions/ al menos 90 días desde el estado final, incluidos cierres tardíos, sin bajar de la ventana PITR de 35 días. Faltan mecanismo y revisión del plan. Mantener en etapa 5 P-02(d,e) en ambos formatos, P-03 secuencia 1, P-05 y P-09 con PITR y P-12 completo.
6. **Issues, recomendación sin operar.** #112 puede cerrarse al registrar el dictamen. #114 después del ajuste de presupuesto y su evidencia. #111 y #113 tras las pruebas respectivas en dev. #115 tras P-15. #83 tras revisión y cierre operativo total. No se alteró ningún issue.

### Prompt de corrección para Codex

```text
En FrancisU20/CodelabsElectronicInvoicing, corrige la aceptación de 4c según docs/reviews/block-4c.md del checkout principal. Lee el original y la contraverificación independiente de 5ccda90 completos. Comprueba el HEAD de origin/dev y conserva el trabajo parcial de fix/issue-115-batch-acceptance-harness. El archivo principal tiene un apéndice posterior a la copia parcial. Registra el dictamen íntegro tras comparar ambas versiones. Revisa la ficha de decisión y el alcance antes de editar. Prepara dos PR a dev sin force push.

PR A, fix/issue-115-batch-acceptance-harness, Closes #114. Resuelve H1 y H3–H14, salvo el interruptor H2, sin cambiar producto. Antes de escribir valida la asociación del cliente sintético y los tres destinos SOAP y correo. Simula los permisos de los tres roles con ambos contextos y el negativo sin EnclosingOperation. Une preparación y activación dentro del plazo. Separa recuperación de atribución al rol. Admite R1 con todos los pares y una sola recepción. Reentrega 1043 durante la incertidumbre y cubre lectura lenta. Mantén la base de §13.1 y cuenta por separado etiquetado, retención y los dos recorridos reales del worker. Corrige trazabilidad y reportes.

Sustituye el JSON manual por load_telemetry.py según D2 y las precisiones de medición del dictamen. Usa la ventana y atribución de cada fuente. Distingue registro de intento, adquisición y consulta. Verifica cobertura y coherencia, caja concurrente, claves y series reales, recepciones adicionales, alarmas e historial DLQ. Ninguna métrica sin fuente acredita aceptación. Prueba desplazamientos [0, 5000]. Agrega todos los casos indicados por nombre en el dictamen, con arch y trazabilidad. Demuestra con mutaciones la ausencia de EnclosingOperation, la pérdida del filtro temporal, c18, STS 601, aceptación de muestras contradictorias, omisión de la segunda guarda, pérdida del reintento de 1043 y aviso autorizado duplicado.

PR B, feat/issue-115-load-restart-switch, Refs #115. Implementa H2 con D1-A en composición y CDK. Aísla la corrida por identificador, ambiente y generación aplicable. Ningún lote ajeno debe fallar ni frenarse. Interrumpe después del checkpoint persistido y registra los desplazamientos y el corte sin datos sensibles. Retira el handler de pruebas, sus parches y su comprobación. Reutiliza la prueba local de reinicio. Verifica por unidad y síntesis offline con y sin contexto que no existe interruptor fuera de dev ni por defecto. Muta la puerta de ambiente. Documenta recuperación y reversión. No actives el contexto en ningún despliegue.

Antes de cada push ejecuta Ruff, formato, mypy --strict src infra simulators tests, pytest -m "not integration", fab guard --target origin/dev, cdk synth --no-lookups con infra/targets.example.json sin credenciales y escaneo de secretos. Cada mutación va sola en copia limpia con control previo, PYTHONPATH local y PYTHONDONTWRITEBYTECODE=1. Informa PR, SHA, Quality, evidencia por hallazgo y pendientes. No despliegues ni ejecutes integración, P-15, AWS, celcer ni producción en esta tarea. No promociones a master. Conserva P1 y D4 para etapa 5. Solicita revisión de los cambios antes de cualquier ejecución operativa.
```

### Prompt de continuidad local para Codex

```text
Inicia la etapa 5 local de FrancisU20/CodelabsElectronicInvoicing. Lee AGENTS.md, docs/reviews/block-4c.md completo y el plan vigente. Mantén la etapa 4 abierta por evidencia operativa. Crea el issue «Etapa 5 · Desglose del plan» y rama docs/issue-<n>-stage-5-plan desde origin/dev. Prepara el plan y su PR documental a dev. Conserva el formato de la etapa 4, tareas de hasta unas 700 líneas netas, invariantes, entregable, prueba local, prueba operativa y sección.

T5.1 separa responsabilidades en admission_state y admission_service, rompe el ciclo admission ↔ batches y extrae el rig compartido a tests/fakes sin cambiar contratos ni debilitar pruebas. Prepara su trabajo local separado tras el plan. Desglosa restore-orchestrator, P-02(d,e) para ambos formatos, P-03 secuencia 1, P-05 y P-09 con PITR, P-12 completo, ensayo de restauración y runbooks. Documenta alternativas, costos y riesgos de LIST/GET por emisor, cursor idempotente y concurrencia limitada, retención D4 y orden de recuperación DynamoDB/S3. P1 fija 409 SOURCE_PAYLOAD_EXPIRED tras cierre más 90 días. D4 fija retención mínima de admissions/ de 90 días desde estado final, también para cierres tardíos, cubriendo PITR de 35 días.

No implementes restauración, P1 ni D4 antes del dictamen del plan. Mantén las pruebas baratas de dev como prerrequisito operativo temprano. Agrupa P-15 y las pruebas operativas diferidas en la aceptación final con evidencia y responsables. Producción exige autorización separada de Francisco. Ejecuta los controles locales completos del repositorio antes de publicar. No despliegues, habilites perfiles ni accedas a AWS, celcer o producción. Entrega el plan para revisión y diferencia avance de desarrollo y cierre operativo.
```

## Ratificación del arquitecto sobre la contraverificación

**Dictamen vigente para `5ccda90`: Cambios requeridos, H1–H14.** Se aceptan la contraverificación, sus mutaciones V1–V12 y los hallazgos H10–H14.

- **V10 corrige el dictamen original.** La mutación c08 no es equivalente. En `batch_importer.py:72` la segunda guarda se evalúa después de leer la fila, mientras que la primera (`batch_importer.py:60`) se evalúa antes de pedir la posición. Una lectura lenta cruza el margen entre ambas. H14 la cubre.
- **V7 y H11 se confirman en el código.** `load_metrics.py:31–33` y `load_metrics.py:73–77` comparan cada valor solo contra su tope. No exigen bulk ≤ total, cobertura de ventana ni coherencia entre fuentes.
- **Las dos prompts de esta contraverificación quedan sustituidas.** Desde el 15-12-2026, Francisco delega en Codex la fusión en `dev`, el despliegue en `dev`, las pruebas de integración en `dev` y el cierre de issues. Las condiciones son las siguientes:
  1. PR A (H1, H3–H14) cambia solo pruebas, trazabilidad y reportes. Codex lo fusiona con Quality en verde.
  2. PR B (H2) introduce código desplegable en composición y CDK. Se fusiona y se despliega solo después de la segunda revisión del arquitecto aprobada en este archivo.
  3. Todo despliegue en `dev` sale de un worktree limpio, en un SHA cuyo código de producto tenga revisión aprobada. Para la etapa 4 sirve el merge de PR A, porque 4c no cambia producto. El código de la etapa 5 puede fusionarse en `dev`, pero no se despliega hasta su revisión de bloque.
  4. El preflight H10 debe existir antes de ejecutar cualquier prueba de lote en `dev`. `test_dev_pilot.py` y `test_dev_sqs_recovery.py` no dependen del arnés de lotes y pueden ejecutarse primero.
  5. P-15 (T4.17) se ejecuta en una ventana exclusiva, solo tras la segunda revisión aprobada de PR A y PR B. Al terminar, el contexto se retira por CDK.
- **Issues.**

  | Issue | Cuándo cerrarlo |
  |---|---|
  | #112 | Ya, con este archivo registrado |
  | #114 | Al fusionar PR A |
  | #111 | Tras su prueba en `dev` |
  | #113 | Tras su prueba en `dev` |
  | #115 | Tras P-15 revisado |
  | #83 | Con el cierre operativo de la etapa 4 |
