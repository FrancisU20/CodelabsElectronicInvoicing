# Revisión del bloque 4c · Aceptación y costo (T4.13–T4.17)

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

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
- Se revisaron el plan, los anexos 01 y 02, §4.1, §6–8, §13, §16–17, la trazabilidad y los [lineamientos de 4b](block-4b.md#lineamientos-para-4c-t413t417). Para el presupuesto se aplican la [respuesta 6 corregida](stage-4-plan.md#respuesta-6-corregida-sustituye-a-la-anterior) y H5 de [4a](block-4a.md). No se usaron credenciales, servicios reales ni pruebas de integración.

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

## Segunda revisión de 4c · PR A #121, PR B #122 y rutas #123

**Dictamen: Cambios requeridos solo para P-15 (H15 y H16).**
- **PR B #122 (`b242477`):** aprobado para fusión.
- **Corrección de rutas #123 (`18f052b`):** aprobada.
- **Despliegue de la etapa 4 en `dev` y pruebas previas a P-15:** autorizados con las condiciones de abajo.

**Commits revisados:**

| Revisión | Commit | Estado |
|---|---|---|
| PR A | `5f40fe6` (merge de `be92c76`) | Fusionado |
| PR B | `7bcdb28`, actualización local `b242477` | Abierto |
| Corrección de rutas | `18f052b` (merge de `05b1e59`) | Fusionado |
| Head de `dev` | `116bd31` | Incluye el plan y T5.1 |

### Verificación ejecutada

| Comprobación | `116bd31` | `b242477` |
|---|---|---|
| `ruff check` | Sin hallazgos | Sin hallazgos |
| `ruff format --check` | 744 archivos | 745 archivos |
| `mypy --strict src infra simulators tests` | 614 archivos | 615 archivos |
| `pytest -m "not integration"` | 1.088 aprobadas, 37 excluidas | 1.095 aprobadas, 37 excluidas |

**Más comprobaciones:**
- **`b242477` frente a `7bcdb28`:** comparé ambos diffs. Solo cambian las rutas de importación a `application/batch_checkpoint.py` y `application/import_row.py`, y los auxiliares compartidos de T5.1. Sin cambios de comportamiento.
- **`fab guard --target origin/dev` sobre `b242477`:** un `fail` (eliminación de `tests/integration/load_restart.py`) y dos `warn` (`test_dev_batch_load.py` con 7−/2+ y falta de ficha). La excepción se resuelve abajo.
- **`cdk synth --no-lookups`** con `infra/targets.example.json` y sin credenciales:
  - **sin contexto, en ambos árboles:** `INVOICING_IMPORT_HALT_AT_ROW` aparece solo en el código empaquetado, en ninguna plantilla;
  - **con `-c invoicing:loadRestartRun=abcdef0123456789`:** aparece solo en la plantilla de Stage 2 de `DevStage`;
  - **paquete:** contiene solo `invoicing` y dependencias, sin `tests/` del repositorio;
  - **rutas:** Stage 2 de dev sintetiza 20 rutas con `RouteKey` únicas.
- **Integración:** no ejecuté ninguna prueba de integración ni accedí a AWS.

### Estado de H1–H14

| Hallazgo | Estado | Evidencia |
|---|---|---|
| H1 | Resuelto | `simulate_batch_role` simula los tres roles con `LeadingKeys` `BATCH#<run>`. Con `EnclosingOperation` espera `allowed`; sin ella, `implicitDeny`. La fase `prepare` invoca al activador dentro de `COMMITTED_ALERT`. Para el reconciliador, la atribución se declara indeterminada (T4.13 y TRACEABILITY:298). Mutación A1 detectada. |
| H2 | Resuelto en PR B | Ver la sección de PR B. Mutaciones B1–B6 detectadas. |
| H3 | Resuelto salvo H15 y H16 | `load_telemetry.py` obtiene cada métrica de Logs, CloudTrail, S3 (versiones y evidencia), muestreo del limitador e historial de alarmas, filtrados por ventana. A2 detectada. |
| H4 | Resuelto | `[0, 5000]` aceptado (`test_batch_load.py:139`). |
| H5 | Resuelto | `receipt` exige un único par `RECEIVED` y admite R1. A8 detectada. |
| H6 | Resuelto | El rendimiento por serie se acredita en P-15 (`seriesPerSecond`). P-14 en dev acredita orden y evidencia. |
| H7 | Resuelto | TRACEABILITY:285, 291, 297 y 298 marcan `test_dev_*` como preparadas y pendientes. |
| H8 | Resuelto | `set_tags` = 1 sobre `anchor.json`. A10 (c18) detectada. |
| H9 | Resuelto | `describe_alarm_history` falla si una alarma DLQ entra en `ALARM`. A14 detectada. |
| H10 | Resuelto | `preflight` exige emisor sintético, certificación, `profile` y `permits` con lectura fresca, el mismo simulador en los dos carriles y el poller, y control de correo. Sin escrituras ni invocaciones ante un desvío. A7 detectada. |
| H11 | **Parcial** | Coherencia `bulk ≤ issuer ≤ environment`, cobertura por segundo y límites 600/601 y 40/41 cubiertos (A3, A4). Una fuente sin cobertura todavía acredita: ver H15. |
| H12 | Resuelto | Hay tráfico masivo correlacionado en la ventana de caja, la serie se valida con `AccessKey.decode` y se concilian las recepciones. A9, A12 y A13 detectadas. |
| H13 | Resuelto | `test_batch_delivery_budget_tracks_actual_notice_variants` compara las dos variantes reales del worker. A11 (V11) detectada. |
| H14 | Resuelto | Lectura lenta (A5, V10) y reentrega de 1043 (A6b, V12) detectadas. |

### Hallazgos nuevos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H15 | Mayor para P-15 | `tests/integration/load_metrics.py:43–46`; `load_telemetry.py:91–97` | `_cold_budget` omite la comprobación cuando la lista está vacía. `_trail` devuelve `[]` ante `AccessDenied` o sin eventos atribuibles. Reproducción: `LoadMetrics(..., sts_seconds=[], ssm_seconds=[], ...)` pasa `measure(200, …)` con `stsPeak = ssmPeak = -1`. T4.17 exige «verificar en frío los presupuestos del firmante de 600/s a STS y 40/s a SSM». Una fuente ausente no puede acreditar. | En `measure`, `assert self.sts_seconds and self.ssm_seconds, "Signer sources unavailable"` antes de `_cold_budget`. Elimina la rama `if seconds:` de `_cold_budget` y valida siempre longitud y límites. Mantén el `print` de `_trail` para diagnóstico. | Ampliar `test_load_telemetry_builds_metrics_from_window_sources`: tras `iter_denied()`, `pytest.raises(AssertionError, match="Signer sources")` sobre `source.build(path).measure(2, timings)`. Ampliar `test_load_measurement_enforces_every_second_and_reports_budget_delta` con `replace(metrics, sts_seconds=[])` y `replace(metrics, ssm_seconds=[])`, ambos fallan. Mutación: restaurar `if seconds:` debe romper ambas. |
| H16 | Mayor para P-15 | `tests/integration/load_telemetry.py:71–101` | CloudTrail entrega eventos con retraso. AWS indica unos 5 minutos de media, sin garantía. Si `verify` corre al terminar la ventana, se cuentan menos llamadas y un pico real > 600/s puede verse como ≤ 600. El error favorece la aceptación. | Añadir a `LoadTelemetry` el campo `now: Callable[[], datetime]`, por defecto `lambda: datetime.now(UTC)`, y la constante `CLOUDTRAIL_SETTLE = timedelta(minutes=15)`. Al inicio de `build`: si `now() < EndTime + CLOUDTRAIL_SETTLE`, `raise ValueError("CloudTrail window not settled")`. | `test_load_telemetry_waits_for_cloudtrail_settlement`: con `now` = fin + 14 min falla; con fin + 15 min construye. Mutación: quitar la comprobación debe romperla. |
| H17 | Menor | `tests/integration/load_sampling.py:52` | `_read(dev, environment, f"SHARD#0#{second}")` fija el shard 0. Hoy es correcto porque CERTIFICATION usa 1 shard (§8), pero al subir `shards` se contarían menos llamadas sin que nada falle. | `_snapshot` recibe `limits: DispatchSettings = CERTIFICATION_LIMITS` y suma `_read` sobre `range(limits.shards)`. | `test_limiter_sample_sums_every_environment_shard`: almacén en memoria con filas `SHARD#0#s` y `SHARD#1#s` y `limits` con `shards=2` → `sample[3]` y `sample[5]` suman ambas. Mutación: volver a `SHARD#0` debe romperla. |

**Observación sin acción.** Quitar la guarda `counter.in_flight` en `series_turns.py:211–212` sobrevive a toda la suite (A6, A6d). Es equivalente, porque la transacción de `_open_gap` exige `counter.idle_condition()`. La mutación V12 como fue definida (consumir en vez de reintentar) sí se detecta (A6b, A6c).

### PR B #122 · H2 con D1-A

**Aprobado para fusión, en su versión rebasada `b242477`.**
- **Puerta:** `restart_run` exige `DEPLOYMENT_ENVIRONMENT=dev`, `FiscalEnvironment.CERTIFICATION` y el valor exacto `<16 hex>:5000`. Un valor malformado falla y no se ignora.
- **CDK:** añade la variable solo cuando `deployment == "dev"` y existe el contexto, que se valida con la misma expresión.
- **Aislamiento:** `ImportHalt.open` selecciona la corrida solo con `count == 10.000` y `batchExternalId == run`. La selección se reinicia en cada intención. La fila de corte exige un `externalId` igual a `<run>-<posición−1>` y `span`. Un lote ajeno con las mismas filas no se detiene.
- **Corte:** el fallo se inyecta en `AFTER_CHECKPOINT`, cuando el checkpoint de la fila 5.000 ya es durable. `remaining()` devuelve exactamente el margen, así que el importador no toma más filas.
- **Registros:** `manifest_read` (offset y `resumedAt`) y `checkpoint_cut` incluyen solo `runHash` y valores numéricos. `_logs` los lee por `runHash`.
- **Sin parches:** el handler sigue siendo el normal y `tests/integration/load_restart.py` desaparece.
- **Precisiones de D2:** se conservan. P-15 solo acredita con las fuentes de la tabla de D2, con H15 y H16 corregidos.
- **Mutaciones B1–B6 detectadas, cada una en copia aislada con control previo:** sin puerta dev, sin puerta fiscal, cualquier lote, CDK en cualquier stage, corte antes del checkpoint y sin margen.

#### Excepción de `fab guard` para `tests/integration/load_restart.py`

La regla `tests_integrity` marca como `fail` cualquier archivo eliminado bajo `tests/`. El archivo de `116bd31` no contiene funciones de prueba:
- su AST solo tiene `HalfwayStop`, `_read_offsets` y `handler`;
- en `b242477` ya no lo importa ningún módulo;
- su comportamiento lo cubren `test_load_resumes_halfway_with_exact_counters_and_row_links`, `test_import_halt_requires_a_selected_dev_certification_run`, `test_import_halt_ignores_another_batch_with_matching_rows` y `test_load_restart_switch_exists_only_in_dev_with_context`.

Su eliminación la ordena H2. **Excepción concedida, limitada a esa ruta y a esa regla.**
- **Sin cambios en el control:** no se modifica `fab`, no se añade una lista de permitidos al repositorio y no se reescribe la eliminación.
- **Registro:** la descripción de #122 enlaza esta sección y pega la salida de `fab guard` en esta forma exacta:

  | Severidad | Regla | Ruta |
  |---|---|---|
  | `fail` | `tests` | `tests/integration/load_restart.py` |
  | `warn` | `tests` | `tests/integration/test_dev_batch_load.py`, explicado por el cambio de la comprobación del handler |
  | `warn` | `scope` | Sin ficha |

- **Más registro:** la ficha local de la rama registra la línea `Approved test-helper removal: tests/integration/load_restart.py — docs/reviews/block-4c.md`.
- **Cualquier otro `fail` bloquea la fusión.**
- **Seguimiento opcional en CodelabsAgentVerse:** que la regla distinga módulos `test_*.py` de auxiliares sin definiciones de prueba. Esto queda fuera de este repositorio.

### Corrección de rutas #123

**Aprobada.**
- **Identidades:** `ROUTE_BINDINGS` fija las once identidades `PilotRoute0–10` con el mismo `RouteKey` y el mismo scope que el catálogo de `0901892`, el último con exactamente once rutas. Es coherente con el diagnóstico de `stage-4-dev-evidence.md`: las acciones documentales estaban en `PilotRoute8–10`.
- **Rutas nuevas:** las ocho entran como `PilotRoute11–18`.
- **Síntesis:** 20 rutas únicas en Stage 2 de dev, incluida la de Brevo.
- **Mutaciones:** C1 (cambiar la identidad de `PilotRoute10`) es detectada por `test_stage_two_upgrade_preserves_existing_route_identities`.
- **Límite:** no puedo comprobar la plantilla desplegada sin AWS. Esa comprobación es la condición 2 de abajo.

### Respuesta sobre la atribución en P-02(b)

Las cuatro variantes de `test_dev_recovers_committed_batch_without_client_retry` acreditan la recuperación sin reintento del cliente. La capacidad de escritura de cada rol la acredita `test_dev_batch_roles_can_write_the_import_intent`. No se exige atribuir de forma determinista la escritura del reconciliador: el monitor puede adelantarse y ambos caminos son correctos según §7.1. Con las dos pruebas verdes, #111 se cierra.

### Condiciones para reintentar el despliegue de la etapa 4

1. **SHA de despliegue = merge de #122 en `dev`.**
   - Fusiona #122 antes de cualquier PR de código de producto de T5.2 en adelante. Ese SHA contiene #121, #123, el plan, T5.1 (aprobado en [stage-5-plan.md](stage-5-plan.md)) y PR B.
   - Comprueba con `git log --oneline <merge>^1..<merge>` que no entra nada más.
   - Los PR que solo tocan pruebas o documentos, como H15–H17, pueden entrar antes o después: no se empaquetan.
   - Despliega desde un worktree limpio en ese SHA.
2. **Antes de desplegar Stage 2, ejecuta `cdk diff` en dev sin contexto.** Debe mostrar:
   - ningún cambio en `PilotRoute0–10`;
   - `PilotRoute11–18` solo como altas;
   - ningún reemplazo de tablas, buckets, colas ni funciones;
   - ninguna variable `INVOICING_IMPORT_HALT_AT_ROW`.

   Si aparece algo distinto, no despliegues y registra el diff sanitizado.
3. **Orden:** Foundation, sin cambios esperados. Simulators, sin cambios. Stage 2.
4. **Pruebas en dev, en este orden y con el segundo emisor sintético:**
   1. `test_dev_pilot.py` y `test_dev_sqs_recovery.py`.
   2. El preflight H10, que se ejecuta dentro de `DevBatch.open`.
   3. `test_dev_batch_roles_can_write_the_import_intent`.
   4. `test_dev_recovers_committed_batch_without_client_retry` en sus cuatro variantes.
   5. `test_dev_measures_mixed_series_with_attempt_evidence`.

   Si una prueba falla, diagnostica antes de tocar código (entorno o código). Una corrección de producto necesita revisión antes de redesplegar.
5. **Evidencia:** sanitizada en `docs/reports/stage-4-dev-evidence.md`, en #111 y en #113. Cierra #111 tras los pasos 3 y 4, y #113 tras el paso 5.

### Condiciones de P-15 (T4.17)

**P-15 queda autorizada sin una tercera revisión cuando se cumplan todas estas condiciones:**
1. **H15, H16 y H17 fusionados** en un PR solo de pruebas, con las pruebas nombradas. El informe debe mostrar, por cada mutación indicada, el control verde y la mutación detectada.
2. **Pruebas previas verdes:** etapa 4 desplegada en el SHA de la condición 1 de despliegue, con los pasos 1 a 5 aprobados.
3. **Ventana exclusiva en dev:**
   - sin otras pruebas ni clientes;
   - CloudTrail `LookupEvents` legible para el rol que ejecuta la verificación, comprobado antes del envío (si falta, se aborta);
   - simuladores con latencia SOAP reducida;
   - cuatro series de 2.500 filas y una serie de caja independiente;
   - `run` de 16 hexadecimales en minúscula.
4. **Despliegue con contexto:** solo Stage 2 de dev, desde el mismo SHA con `-c invoicing:loadRestartRun=<run>`. `cdk diff` debe mostrar como único cambio la variable del importador.
   - Arranque en frío: el redespliegue crea versiones nuevas, así que la caché del firmante empieza vacía. Compruébalo con `Init Duration` en Logs.
5. **Fases:** `submit`, `sample` y `cashier` concurrentes; `verify` al menos 15 minutos después del fin de la ventana (H16).
   - El intervalo de caja distribuye las 20 muestras en toda la importación.
   - Se acredita el corte con `checkpointCut = 5000`, la reanudación y el `IMPORT` `DONE`.
6. **Retirada del contexto:** al terminar, pase o falle, redespliega Stage 2 sin contexto desde el mismo SHA y verifica la ausencia de la variable. Si la importación no progresa, conserva la evidencia, retira el contexto y detente sin purgar ni alterar checkpoints.
7. **Evidencia:** solo agregados y huellas, sin claves de acceso, ARN, IDs de cuenta ni datos personales.
8. **Cierre:** #115 se cierra con la evidencia, después de que yo revise los resultados de P-15. #83 se cierra con el cierre operativo de la etapa 4.

### Mutaciones de esta revisión

Cada mutación usa una extracción independiente con `git archive`, `PYTHONPATH=<copia>/src:<copia>` y `PYTHONDONTWRITEBYTECODE=1`, sin `__pycache__`. Cada una tiene control previo en verde.

| ID | Commit | Mutación | Resultado |
|---|---|---|---|
| A1 | `116bd31` | Simulación positiva sin `EnclosingOperation` | Detectada |
| A2 | `116bd31` | `_inside` siempre verdadero | Detectada |
| A3 | `116bd31` | STS hasta 601/s | Detectada |
| A4 | `116bd31` | Sin coherencia entre contadores | Detectada |
| A5 | `116bd31` | Sin la segunda guarda (V10) | Detectada |
| A6 / A6d | `116bd31` | Quitar la guarda `in_flight` | Sobrevive. Equivalente por `idle_condition` |
| A6b / A6c | `116bd31` | Consumir 1043 sin reintento (V12) | Detectada |
| A7 | `116bd31` | Preflight sin `permits` | Detectada |
| A8 | `116bd31` | Aceptar dos pares `RECEIVED` | Detectada |
| A9 | `116bd31` | Sin tráfico masivo concurrente | Detectada |
| A10 | `116bd31` | Sin etiqueta del anchor (c18) | Detectada |
| A11 | `116bd31` | Aviso autorizado duplicado (V11) | Detectada |
| A12 | `116bd31` | Serie sin validar | Detectada |
| A13 | `116bd31` | Recepciones extra aceptadas | Detectada |
| A14 | `116bd31` | Historial DLQ ignorado | Detectada |
| B1–B6 | `b242477` | Puertas y corte de `ImportHalt` y CDK | Las seis detectadas |
| C1 | `18f052b` | Identidad de `PilotRoute10` | Detectada |

## Revisión de P-15 · contención del feed en el importador

**Dictamen: Cambios requeridos (H18 y H19).** El intento de P-15 no se acepta ni se repite hasta que el importador conserve su avance bajo contención. La causa queda identificada y reproducida en local.

**Base revisada:** `origin/dev@863d798`. Producto desplegado en dev: `446b8d8`. Fuentes leídas:
- [T4.17](../reports/T4.17.md#intento-en-dev-del-15-de-diciembre);
- [evidencia de la etapa 4](../reports/stage-4-dev-evidence.md#reintento-del-15-de-diciembre--446b8d8);
- los dos últimos comentarios de #115.

### Verificación ejecutada

| Comprobación | Resultado en `863d798` |
|---|---|
| `ruff check` / `ruff format --check` | Sin errores; 759 archivos formateados |
| `mypy --strict src infra simulators tests` | Sin errores en 626 archivos |
| `pytest -m "not integration"` | 1106 aprobadas, 37 excluidas |
| Reproducción local del fallo | Con `ImportRig` y `BatchMaterializer` reales, una sola escritura concurrente sobre la cabecera del feed entre la lectura y la transacción de la fila 2 produce `PreconditionFailed`. `ITEM#00001` queda persistido e `importedThrough` = 0. Coincide con lo observado en dev. |

No ejecuté nada contra AWS. Las cifras de dev provienen del informe y de #115.

### 1. Causa y alcance

**Causa: contención optimista sobre la cabecera del feed del emisor, sin reintento por fila y con pérdida del avance de toda la invocación.**

- **El feed es un secuenciador único por emisor y ambiente.** `document_effects.py:34-75` lee `FEED#<env>#<issuerId>/HEAD` con lectura fuerte y condiciona la transacción a `lastSeq = n` (`_advance_feed_head`, `:128-132`), como exige §6.1.
- **Toda transición fiscal del emisor escribe en esa cabecera.** La usan la firma, el despacho, la autorización, los turnos de serie, la entrega y la activación (15 llamadas a `append_feed`).
- **Cada fila importada también la escribe.** `AdmissionState.batch_document` (`admission_state.py:136-167`) añade `append_feed(…ACCEPTED…)` a la transacción de la fila.
- **Así se produce el conflicto.** En cuanto las primeras filas importadas empiezan a firmarse y despacharse, esos trabajadores avanzan `lastSeq` entre la lectura del importador y su `TransactWriteItems`.
  - La condición falla (`ConditionalCheckFailed`). `DynamoStateStore.transact` emite `FeedWriteConflict` (`dynamo_state_store.py:95-102`) y lanza `PreconditionFailed` (`:112-113`).
  - El primer fallo ocurrió 4 s después del inicio, con 72 filas escritas, cuando ya había autorizaciones en curso. Eso coincide con este mecanismo.
  - Con una sola publicación (`publishCount=1`) no había otro importador sobre el lote, así que el escritor concurrente fue el pipeline fiscal del mismo emisor.
- **Por qué no hay reintento por fila.** `BatchSource.materialize` (`batch_source.py:71-79`) hace una sola transacción por fila y deja propagar la excepción.
- **Por qué se pierde el avance de toda la invocación.**
  - `BatchImporter._materialize` (`batch_importer.py:68-77`) calcula `through` solo cuando termina `deque(map(write, ready))`.
  - La excepción atraviesa `prepare`, `OutboxPublisher.apply_effect` (`outbox_publisher.py:114`) y `consume` (`intent_batch.py:59-65`), que registra `intent_consumer_failure`. No se confirma ningún checkpoint.
  - Las filas ya escritas quedan confirmadas (cada una es atómica), pero `importedThrough` sigue en 0.

**Impacto:**
- **Corrección: sin pérdida.**
  - Cada fila con su evento de feed es todo o nada.
  - `lastSeq` condicionado y `SEQ#` con `attribute_not_exists` mantienen el feed sin huecos ni duplicados.
  - El reintento omite las filas existentes con el mismo `documentId` (`batch_source.py:72-76`).
  - `importedThrough` es una cota inferior obsoleta, nunca una sobreestimación.
  - El cierre del lote exige `importedThrough == rowCount` (`batch_lifecycle.py:68-70`), así que no hay cierre prematuro.
  - Las 76 filas son documentos legítimos.
- **Progreso: inanición del importador.**
  - Cada intento avanza solo hasta la siguiente colisión. Con la carga de P-15 fueron 72 filas y después 4.
  - El reintento depende de la visibilidad de SQS (6 × 300 s = 1.800 s) o de la republicación del reconciliador.
  - Cada intento relee el manifiesto y hace un `GetItem` fuerte por cada fila ya escrita. Con miles de filas eso consume el margen de la invocación antes de escribir: el coste crece de forma cuadrática.
  - Con `MAX_RECEIVES = 5` el mensaje acaba en la DLQ.
  - **No es un bloqueo permanente:** cada fallo del importador implica que otro escritor sí confirmó. Pero el lote de 10.000 filas no termina en un tiempo acotado.
- **Visibilidad para el cliente.** `GET` del lote muestra `importedThrough = 0` con contadores de 76 filas. Es coherente con la semántica de cota inferior, pero no informa del avance real.
- **Alcance.** Afecta a cualquier lote de un emisor con tráfico fiscal concurrente, incluida su propia emisión. No depende de `ImportHalt` ni del contexto de P-15: el contexto solo cambia `remaining` y el corte en 5.000.

### Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H18 | Bloqueante para P-15 y el cierre de la etapa 4 | `batch_importer.py:68-77` | Un fallo en la fila k descarta el avance de las filas ya confirmadas de la invocación | Ver «Corrección», puntos 2 y 3 | `test_import_checkpoints_committed_rows_when_contention_persists`, `test_import_without_progress_fails_without_advancing_the_checkpoint` |
| H19 | Mayor | `batch_source.py:71-79` | Sin reintento por fila ante un conflicto optimista, aunque basta con releer la cabecera | Ver «Corrección», punto 1 | `test_import_retries_a_row_after_a_concurrent_feed_write` (dos variantes) y `test_concurrent_importers_keep_a_contiguous_checkpoint` |
| H20 | Menor, se decide en #83 | `infra/stage2_alarms.py:28` | La alarma `FeedWriteConflict` con umbral 1 se dispara con conflictos optimistas normales de un emisor activo | Sin cambio ahora. P-15 debe registrar la suma y la tasa de `FeedWriteConflict` y el número de `RowContention`. Con esos datos, en el cierre operativo (#83) la alarma pasa a basarse en `IntentConsumerFailure` con `RowContention`, o en una tasa | Agregados en `docs/reports/T4.17.md` |

### 2. Corrección: progreso bajo concurrencia sin perder atomicidad, idempotencia ni continuidad del feed

No cambia el feed, el esquema ni la infraestructura. Solo cambian `batch_source.py` y `batch_importer.py`, y se añade un tipo.

1. **Reintento acotado de la fila completa (H19).**
   - Nuevo `src/invoicing/application/batches/row_contention.py` con `class RowContention(RuntimeError)`.
   - En `BatchSource`:
     - añadir `ROW_WRITE_ATTEMPTS = 3`;
     - mover el cuerpo actual de `materialize` a `_write(row, effects) -> bool`. Hace la lectura fuerte de la fila (`True` si existe con el mismo `documentId`; `ValueError` si pertenece a otro), luego `effects(row)` y luego `transact`. Captura `(PreconditionFailed, WriteConflict)` y devuelve `False`;
     - `materialize` pasa a ser `if not any(starmap(self._write, repeat((row, effects), ROW_WRITE_ATTEMPTS))): raise RowContention()`.
   - Cada intento repite todas las lecturas, cabecera del feed incluida. Nunca se reutilizan operaciones calculadas en un intento anterior.
   - Sin `sleep` ni backoff: el conflicto es optimista y una relectura inmediata ve el `lastSeq` vigente.
   - Si el fallo viene de otro importador que escribió la misma fila, el reintento la encuentra y la omite.
   - `ImportHalt` no cambia. Como `super().materialize` lanza la excepción antes de calcular `_stopped`, una fila del corte que no se confirma nunca activa el corte.
2. **Checkpoint parcial al agotar los intentos (H18).** En `BatchImporter._materialize`:

   ```python
   progress: deque[int] = deque(maxlen=1)
   try:
       progress.extend(map(write, ready))
   except RowContention:
       if not progress:
           raise
   ```

   - `through` se calcula como hoy.
   - Si hubo avance, `_checkpoint` devuelve `advance(through)` con `retry_at = now`. `OutboxPublisher._defer_effect` confirma en una sola transacción el avance condicionado a `importedThrough = position` y la versión de la intención, y republica.
   - Si no hubo avance, la excepción se propaga por la vía actual: métrica `IntentConsumerFailure` con `error_type=RowContention`, reintento SQS y DLQ. Así, una condición que falle siempre no puede convertirse en un bucle de republicación silencioso.
   - Una fila con `REJECTED`/`DUPLICATE` cuenta como confirmada, igual que hoy.
3. **Invariantes que se conservan:**
   - `importedThrough` solo avanza al máximo prefijo contiguo confirmado por esta invocación. Las escrituras son secuenciales y se detienen en la primera fila no confirmada, que nunca se salta, así se preserva el orden de secuenciales por serie.
   - El avance es monótono, por la condición `importedThrough = position`.
   - Si dos importadores trabajan sobre el mismo lote, uno pierde la condición del checkpoint y devuelve `RETRY` sin daño.
   - La continuidad del feed queda intacta: cada intento calcula `n+1` desde una lectura fresca y la transacción sigue siendo única.
   - Los errores de integridad (`ValueError`), así como `AdmissionError` `IN_PROGRESS` y `UNAVAILABLE`, se propagan como hoy, sin checkpoint parcial.

**Por qué no agrupar filas ni particionar el feed ahora.** Un feed particionado rompería el contrato de secuencia única de §6.1 y H-31. Agrupar varias filas con secuencias consecutivas en una transacción, como `following`, reduciría la contención, pero añade complejidad que hoy no está justificada. Queda como optimización condicionada a los datos de P-15: se reabre solo si el tiempo de importación supera el presupuesto por la tasa de escrituras en la cabecera del feed.

### 3. ¿Checkpoint parcial ante conflictos?

**Sí, con tres condiciones:**
1. Solo el prefijo contiguo confirmado.
2. En la misma transacción que difiere la intención (`_defer_effect`), condicionado a `importedThrough` y a la versión.
3. Solo ante `RowContention` con avance mayor que cero.

**No** ante errores de integridad ni con avance cero. En esos casos el fallo debe ser visible y acotado por la DLQ, no silencioso.

### 4. Pruebas y mutaciones obligatorias

**Pruebas.** Van en `tests/acceptance/test_batch_import.py`, salvo la 5, que va junto a las pruebas de `ImportHalt` en `tests/acceptance/test_batch_load.py`.
- Usan `ImportRig` con `BatchMaterializer(rig.service(), rig.scope).effects` real, envuelto por un `RowEffects` de prueba. En las posiciones y los intentos configurados, ese envoltorio confirma un avance ajeno de `HEAD` (`lastSeq + 1` condicionado) después de calcular los efectos. Así se fuerza la intercalación sin `sleep`.
- La variante `WriteConflict` usa `rig.store.arm_write_conflicts(1)`.

1. **`test_import_retries_a_row_after_a_concurrent_feed_write`**, parametrizada en `precondition` y `write_conflict`. Un conflicto en la fila 2.
   - Resultado `APPLIED` en una invocación.
   - `importedThrough == rowCount`.
   - Un `ITEM#` por posición.
   - Un evento de feed `ACCEPTED` por fila.
   - Secuencias `SEQ#` contiguas desde 1 hasta `lastSeq`, incluido el evento ajeno.
2. **`test_import_checkpoints_committed_rows_when_contention_persists`**. La fila 2 falla en los 3 intentos.
   - Resultado `RETRY`.
   - `importedThrough == 1`.
   - `ITEM#00002` ausente.
   - Intención con versión incrementada y un mensaje republicado en `rig.queue`.
   - Una segunda invocación sin contención termina con `APPLIED` y `importedThrough == 2`, y no vuelve a llamar a `effects` para la fila 1.
3. **`test_import_without_progress_fails_without_advancing_the_checkpoint`**. La fila 1 falla en los 3 intentos.
   - `pytest.raises(RowContention)`.
   - `importedThrough == 0`.
   - Versión de la intención sin cambios.
   - Ningún `ITEM#`.
4. **`test_concurrent_importers_keep_a_contiguous_checkpoint`**. Mientras A calcula la fila 2, el envoltorio de A ejecuta completo un importador B sobre la misma intención.
   - B termina con `APPLIED`.
   - La transacción de A falla, su reintento encuentra la fila y A termina con `RETRY`.
   - Un `ITEM#` por posición.
   - Un evento de feed por fila.
   - `importedThrough == rowCount`.
   - Intención `DONE` una sola vez.
5. **`test_load_halt_cuts_only_after_the_contended_row_commits`**. Usa `ImportHalt` con `position=100` y 200 filas, como las pruebas actuales. La fila 100 falla en los 3 intentos de la primera invocación.
   - Resultado `RETRY`, `importedThrough == 99`, sin `InjectedFault` ni `checkpoint_cut`.
   - La segunda invocación confirma la fila 100 y lanza `InjectedFault` en `AFTER_CHECKPOINT` con `importedThrough == 100`.

**Mutaciones.** Cada una en una copia limpia, con control previo en verde, `PYTHONPATH` a la copia, `PYTHONDONTWRITEBYTECODE=1` y sin `__pycache__`. Todas deben detectarse.

| # | Mutación | Debe fallar |
|---|---|---|
| M1 | `ROW_WRITE_ATTEMPTS = 1` | Prueba 1, las dos variantes |
| M2 | Capturar solo `PreconditionFailed` | Prueba 1 `write_conflict` |
| M3 | Calcular `effects(row)` una vez fuera de los intentos y reutilizar sus operaciones | Prueba 1 `precondition` |
| M4 | Quitar `except RowContention` de `_materialize` | Prueba 2 |
| M5 | Ante contención, avanzar a la posición de la fila fallida | Prueba 2 |
| M6 | Quitar `if not progress: raise` | Prueba 3 |
| M7 | Seguir con la fila siguiente tras la fallida (filtrar en lugar de detener) | Prueba 2 |
| M8 | En `ImportHalt`, calcular `_stopped` antes de `super().materialize` | Prueba 5 |

Las pruebas actuales siguen verdes sin cambiar ninguna aserción, en especial `test_batch_import_recovers_across_checkpoint_without_repeating_rows` y `test_resume_rejects_a_row_owned_by_another_document`. `fab guard` no puede tener ningún `fail`.

### 5. Recuperación del lote existente y repetición de P-15

**Mientras dev siga en `446b8d8`:**
- No se toca el lote: sin purga, sin cancelación y sin editar checkpoints, filas ni series.
- El código antiguo seguirá avanzando a saltos y puede llevar el mensaje a la DLQ tras cinco recepciones. Es esperado y no requiere acción.

**Despliegue de la corrección.**
1. **Rama.** Crear la rama `fix/issue-115-import-feed-contention` desde `9277183`, el merge de #130.
   - Entre `446b8d8` y `9277183` solo cambian pruebas.
   - Así el SHA desplegable no incluye T5.2 ni T5.13, que no se despliegan hasta la revisión de sus bloques.
   - La rama se fusiona en dev sin conflictos: T5.2 y T5.13 no tocan estos archivos.
2. **Revisión y fusión.** Codex abre el PR a dev y lo fusiona con Quality en verde. El despliegue espera mi revisión de la corrección, que se limita a H18–H20 y M1–M8.
3. **SHA de despliegue.** Es el head de la rama revisada, nunca el head de dev.
   - `git diff --stat 446b8d8 <head> -- src infra` debe mostrar solo `batch_importer.py`, `batch_source.py` y `row_contention.py`.
   - `cdk diff` sin contexto: solo cambios de código en las funciones de Stage 2. Sin IAM, sin reemplazos y sin `INVOICING_IMPORT_HALT_AT_ROW`.
   - Foundation y Simulators sin diferencias.

**Drenaje del lote antiguo con el código corregido, sin intervención:**
- **Reanudación.** La siguiente entrega del mensaje, o la republicación del reconciliador, omite las filas existentes y avanza `importedThrough` con checkpoints parciales.
- **Durante el drenaje se vigila:**
  - `importedThrough` muestreado cada pocos minutos, nunca decreciente;
  - ausencia de `intent_consumer_failure` con `PreconditionFailed`;
  - `RowContention` y `FeedWriteConflict` solo como agregados.
- **Al terminar debe cumplirse:**
  - `IMPORT` `DONE`;
  - `importedThrough = rowCount`;
  - `closedAt` y `countsAreFinal`;
  - 10.000 `ITEM#`;
  - todas las filas en estado terminal;
  - un número por documento en cada serie;
  - secuencias del feed contiguas en la ventana.
- **Evidencia.** Se registra en `docs/reports/stage-4-dev-evidence.md` como «recuperación bajo contención». No es evidencia de P-15.

**DLQ.** Si hay mensajes del `IMPORT` de este lote, se reenvían a la cola de origen después de `DONE`, sin purgar, y se verifica que se reconozcan como `ALREADY_DONE` o `IGNORED`. Al final: DLQ en 0, alarmas de DLQ en `OK` y las doce colas vacías.

**Repetición de P-15.** Rigen las ocho condiciones de P-15, con estos cambios:
- **SHA.** El de la corrección desplegada, con `-c invoicing:loadRestartRun=<run nuevo>`. En `cdk diff`, el único cambio es la variable.
- **Series.** Cuatro series nuevas, en cuatro establecimientos exclusivos, y una de caja. Todas inicializadas con corte cero antes de admitir (lección de P-14). Las series del intento anterior no se reutilizan.
- **Alarma `FeedWriteConflict`.** Si está en `ALARM` durante la ventana, no invalida el ensayo (H20). Una DLQ en `ALARM` sí lo invalida.
- **Agregados adicionales en `T4.17.md`:**
  - suma de `FeedWriteConflict`;
  - número de `RowContention`;
  - invocaciones del importador y sus `resumedAt`. La reanudación tras el corte debe partir de 5.000; las demás, de checkpoints parciales crecientes;
  - tasa de avance de `lastSeq` del emisor durante la ventana.
- **Cierre.** #115 sigue abierto hasta que revise los resultados.

### 6. Continuidad en paralelo con la etapa 5

**Sí.** Los carriles A, B y C del [plan de la etapa 5](stage-5-plan.md) continúan, se fusionan en dev y no se despliegan hasta la revisión de sus bloques.
- **Prioridad.** La corrección H18–H19 va primero en revisión y en uso de dev.
- **Archivos.** No se solapan con T5.2 ni T5.13. Si T5.12 (P1) toca `batch_source.py` o `batch_importer.py`, se rebasa sobre la corrección después de fusionarla.
- **Restauración.** T5.5 y T5.6 reactivarán admisiones y por tanto importaciones; con esta corrección no heredan la inanición.
- **Revisiones de bloque.** Las de 5a y 5b no dependen de P-15.
- **Cierre de la etapa 4.** El cierre operativo (#83) y el de #115 sí dependen de la repetición de P-15.

### Propuestas de cambio de arquitectura

Ninguna ahora. §6.1 se mantiene. H20 (semántica de la alarma de conflictos del feed, §11) se decide en #83 con los datos de P-15.

### Directriz para Codex

```text
Repositorio FrancisU20/CodelabsElectronicInvoicing. Lee AGENTS.md y docs/reviews/block-4c.md, sección «Revisión de P-15 · contención del feed en el importador». No escribas que Claude aprobó nada salvo que exista el archivo del dictamen y lo enlaces.

1. Registra este dictamen:
   - rama docs/issue-115-p15-review desde origin/dev;
   - copia docs/reviews/block-4c.md tal cual y verifícalo con cmp;
   - abre el PR documental y fusiónalo.
2. Corrección:
   - rama fix/issue-115-import-feed-contention desde 9277183 (no desde el head de dev);
   - implementa exactamente los puntos 1 y 2 de «Corrección»: RowContention, ROW_WRITE_ATTEMPTS = 3, BatchSource._write y materialize con starmap/repeat, y el checkpoint parcial con deque y except RowContention;
   - ImportHalt no cambia;
   - pruebas 1 a 5 con sus nombres exactos;
   - mutaciones M1–M8, cada una con control verde previo y detectada.
   PR a dev con «Refs #115». Fusiónalo con Quality en verde. No despliegues hasta que exista mi revisión de la corrección en docs/reviews/block-4c.md.
3. Tras esa revisión, sigue el punto 5 del dictamen: SHA del head de la rama, comprobaciones de diff, drenaje del lote antiguo, DLQ sin purgar y repetición de P-15 con series nuevas y los agregados adicionales.
4. La etapa 5 continúa en paralelo según el punto 6, sin despliegues.

Antes de cada push: ruff check, ruff format --check, mypy --strict src infra simulators tests, pytest -m "not integration", fab guard --target origin/dev, cdk synth --no-lookups con infra/targets.example.json sin credenciales y escaneo de secretos.
Código en inglés, sin comentarios, sin bucles, sin else tras return, un tipo por archivo.
Sin secretos, IDs de cuenta, ARN ni datos personales.
Nunca master ni prod.
Si SSO caduca, detente y pide solo eso.
Máximo dos rondas por puerta.

Informe final:
- PR y SHA;
- tabla de mutaciones;
- SHA desplegado y resumen del cdk diff;
- evidencia del drenaje;
- resultados de P-15 con los agregados;
- un bloque «Para Claude» que pida (1) la revisión de la corrección antes del despliegue y (2) la revisión de los resultados de P-15.
```

## Revisión de H18–H19 · corrección de la contención del feed (#135)

**Dictamen: Aprobado.**
- Se autoriza desplegar `1e21bdd` en dev, recuperar el lote anterior y repetir P-15 según las secciones 5 y 6 de la revisión de P-15.
- **No se autoriza desplegar el head de dev (`313a85d`).** Contiene T5.2, T5.3, T5.9, T5.12 y T5.13, que esperan la revisión de sus bloques.

**Commits revisados:**

| Revisión | Commit | Estado |
|---|---|---|
| Corrección (#135) | `1e21bdd` sobre `9277183` | Fusionada en dev con `08c2d82` |
| Producto desplegado | `446b8d8` | Sin cambios hasta el despliegue |
| Head de dev | `313a85d` | Incluye #136 (T5.3), #137 (T5.12) y #138 (T5.9) |

### Verificación ejecutada

| Comprobación | `1e21bdd` | `313a85d` |
|---|---|---|
| `ruff check` / `ruff format --check` | Sin errores; 748 archivos | Sin errores; 777 archivos |
| `mypy --strict src infra simulators tests` | Sin errores en 617 archivos | Sin errores en 641 archivos |
| `pytest -m "not integration"` | 1104 aprobadas, 37 excluidas | 1140 aprobadas, 37 excluidas |
| `git diff --stat 446b8d8 1e21bdd -- src infra` | Solo `batch_importer.py` (+7/−1), `batch_source.py` (+18/−5) y `row_contention.py` (nuevo) | — |
| `git diff 446b8d8 9277183 -- src infra` | Vacío | — |
| Archivos de la corrección en `313a85d` | Idénticos a `1e21bdd`, incluidos `import_halt.py`, `contended_rows.py` y las dos pruebas de aceptación | — |
| `cdk synth --no-lookups`, destinos de ejemplo, sin credenciales | Comparado con `446b8d8`: Foundation, OIDC, Simulators y Evidence son idénticos. En las tres Stage 2 solo cambian las 16 `AWS::Lambda::Function` y solo en `Code.S3Key` y la ruta del asset. Dentro del paquete solo cambian los tres archivos de la corrección; las demás diferencias son rutas de compilación en shebangs y `RECORD`. Sin `INVOICING_IMPORT_HALT_AT_ROW`. | — |

Las cifras de pruebas coinciden con el informe (1.104 y 1.140).

### Comprobación punto por punto

| # | Requisito | Resultado |
|---|---|---|
| 1 | H18 y H19 según el dictamen | **Cumple.** `RowContention` es un tipo propio. `ROW_WRITE_ATTEMPTS = 3`. `materialize` usa `any(starmap(self._write, repeat(...)))`, sin bucles. `_materialize` usa `deque(maxlen=1)` con `extend` y `except RowContention`, exactamente como se indicó. |
| 2 | Reintento de la fila completa con lectura fresca | **Cumple.** Cada intento de `_write` relee la fila con lectura fuerte, vuelve a llamar a `effects(row)` (y con ello lee de nuevo la cabecera del feed) y construye una transacción nueva. Se capturan `PreconditionFailed` y `WriteConflict`; ninguna otra excepción. La mutación M3 (reutilizar efectos) se detecta. |
| 3 | Checkpoint solo sobre el prefijo contiguo confirmado | **Cumple.** `extend` conserva la última posición confirmada antes de la excepción y la escritura se detiene en la primera fila no confirmada. `advance` sigue condicionado a `importedThrough = position`. M5 (incluir la fila fallida) y M7 (saltarla) se detectan. |
| 4 | Propagación sin avance | **Cumple.** Con avance cero se relanza `RowContention`. La intención queda idéntica (`rig.intent() == intent`) y no hay `ITEM#`. M6 se detecta. |
| 5 | Idempotencia, atomicidad, feed y dos importadores | **Cumple.** Una fila existente con el mismo `documentId` se omite; con otro documento, `ValueError` como antes. Cada fila sigue siendo una única transacción. Las pruebas comprueban `SEQ#` contiguas, `lastSeq` exacto, un evento `ACCEPTED` por fila y un `ITEM#` por posición. Con dos importadores, B termina en `APPLIED`, A termina en `RETRY` y hay una sola transición a `DONE` (`version == intent.next_version`). |
| 6 | `ImportHalt` sin cambios | **Cumple.** `git diff 446b8d8 1e21bdd -- src/invoicing/composition/import_halt.py` está vacío. La prueba 5 demuestra que el corte solo ocurre después de confirmar la fila 100. M8 se detecta. |
| 7 | Ninguna aserción existente debilitada | **Cumple.** En `tests/`, entre `9277183` y `1e21bdd`, la única línea eliminada es un import que se reformateó en varias líneas. El resto son adiciones: cuatro pruebas en `test_batch_import.py` y una en `test_batch_load.py` (cinco nombres y siete variantes, porque dos están parametrizadas), más el auxiliar `tests/fakes/contended_rows.py`. |
| 8 | Mutaciones M1–M8 | **Reproducidas de forma independiente**; tabla abajo. |
| 9 | Diff desplegable | **Cumple**, según la tabla de verificación. |

**Trazabilidad.** `docs/architecture/TRACEABILITY.md` asocia las cinco pruebas a §6.1, §7.1, §7.5 y P-15, y `docs/reports/T4.17.md` registra la corrección y sus mutaciones. La afirmación del informe sobre M7 es correcta: solo la variante `middle` (tres filas) distingue saltar una fila de detenerse.

### Mutaciones reproducidas

Cada mutación en una copia independiente extraída con `git archive 1e21bdd`, con `PYTHONPATH` a la copia (comprobé que el módulo importado era el de la copia), `PYTHONDONTWRITEBYTECODE=1` y `-p no:cacheprovider`. Se ejecutaron `test_batch_import.py` y `test_batch_load.py`. Control: 29 aprobadas.

| # | Mutación | Resultado | Pruebas que fallan |
|---|---|---|---|
| M1 | `ROW_WRITE_ATTEMPTS = 1` | Detectada, 6 | Prueba 1 (las dos variantes), prueba 2 (`last` y `middle`), prueba 3, prueba 5 |
| M2 | Capturar solo `PreconditionFailed` | Detectada, 1 | Prueba 1 `write_conflict` |
| M3 | Calcular los efectos una vez y reutilizarlos en los intentos | Detectada, 6 | Prueba 1 (ambas), prueba 2 (ambas), prueba 3, prueba 5 |
| M4 | Quitar `except RowContention` | Detectada, 3 | Prueba 2 (ambas), prueba 5 |
| M5 | Ante contención, avanzar a la fila fallida | Detectada, 3 | Prueba 2 (ambas), prueba 5 |
| M6 | Quitar `if not progress: raise` | Detectada, 1 | Prueba 3 |
| M7 | Saltar la fila fallida y continuar | Detectada, 3 | Prueba 2 `middle`, prueba 3, prueba 5 |
| M8 | En `ImportHalt`, calcular `_stopped` antes de `super().materialize` | Detectada, 1 | Prueba 5 |

### Hallazgos

Ninguno.

**Observaciones que no bloquean y no requieren cambios:**
- **Aserción de versión.** `test_import_checkpoints_committed_rows_when_contention_persists` comprueba `deferred.version >= intent.next_version`, no una igualdad, porque la republicación puede incrementar la versión otra vez. El diferimiento queda demostrado igualmente por los dos mensajes en `rig.queue`, por la posición y por la ausencia de `ITEM#00002`.
- **Throttling de DynamoDB.** Si una transacción se cancela con un motivo distinto de `ConditionalCheckFailed` o `TransactionConflict` (por ejemplo `ThrottlingError`), sigue propagándose sin checkpoint parcial, igual que antes. Está fuera del alcance de H18–H19. En P-15, si aparece `intent_consumer_failure` con un `error_type` distinto de `RowContention`, se registra como agregado y se detiene la corrida según la condición 6.

### Autorización y condiciones

1. **SHA de despliegue: `1e21bdd`**, en un worktree limpio.
   - No se despliegan `08c2d82` ni `313a85d`.
   - Se comprueba de nuevo `git diff --stat 446b8d8 1e21bdd -- src infra` (tres archivos).
2. **`cdk diff` sin contexto contra dev:**
   - Foundation, OIDC y Simulators sin diferencias.
   - En Stage 2, solo las 16 funciones Lambda con cambio de código (`S3Key`) y metadatos del asset.
   - Sin IAM, sin reemplazos, sin recursos nuevos ni eliminados y sin `INVOICING_IMPORT_HALT_AT_ROW`.
   - Cualquier otra diferencia detiene el despliegue.

   Se despliega solo Stage 2 y después se comprueba que la plantilla desplegada es igual a la sintetizada.
3. **Recuperación del lote anterior (huella `f9efe4a9a443`):** según la sección 5 de la revisión de P-15, sin intervención manual sobre checkpoints, filas, series ni colas.
   - Criterios de progreso: `importedThrough` no decreciente y ausencia de `intent_consumer_failure` con `PreconditionFailed`.
   - Criterios de cierre: `IMPORT` `DONE`, `importedThrough = rowCount`, `closedAt`, `countsAreFinal`, 10.000 `ITEM#`, filas en estado terminal, un número por documento y `SEQ#` contiguas.
   - DLQ: reenvío a la cola de origen sin purgar, después de `DONE`.
4. **Repetición de P-15:** según las ocho condiciones de P-15 y los cambios de la sección 5. El contexto se aplica sobre `1e21bdd`, con series nuevas inicializadas y los agregados adicionales. `FeedWriteConflict` en `ALARM` no invalida la ventana; una DLQ en `ALARM` sí.
5. **#115 y #83** siguen abiertos hasta que revise los resultados de P-15.
6. **Etapa 5:** continúa sin desplegar. Las revisiones de los bloques 5a y 5b siguen pendientes.

### Prompt para Codex

```text
Repositorio FrancisU20/CodelabsElectronicInvoicing. Lee AGENTS.md y docs/reviews/block-4c.md, secciones «Revisión de P-15 · contención del feed en el importador» y «Revisión de H18–H19 · corrección de la contención del feed (#135)». No escribas que Claude aprobó nada salvo que exista el archivo del dictamen y lo enlaces.

AUTORIZACIÓN PERMANENTE DE FRANCISCO:
- Fusiona en dev tus PR documentales con Quality en verde (merge commit, sin force push).
- Despliega en dev y ejecuta pruebas integration en dev con el perfil codelabs-invoicing-dev. Antes de cada operación, aws sts get-caller-identity. Si SSO caducó, detente y pide solo eso.
- Decide los detalles técnicos sin preguntar, dentro de los dictámenes.

LÍMITES:
- Nunca master, prod, celcer ni producción del SRI.
- El único SHA desplegable es 1e21bdd. Nunca despliegues 08c2d82 ni el head de dev: la etapa 5 no tiene autorización de despliegue.
- Sin purgas, cancelaciones ni edición manual de checkpoints, filas, series o colas.
- Máximo dos rondas por puerta.
- Sin secretos, IDs de cuenta, ARN ni datos personales en commits, issues o reportes; solo agregados y huellas.

PASO 0 · Registrar el dictamen
- Rama docs/issue-115-h18-h19-review desde origin/dev.
- Copia docs/reviews/block-4c.md tal cual desde el checkout principal y verifica con cmp.
- PR documental con «Refs #115». Fusiónalo.

PASO 1 · Despliegue de 1e21bdd
- Worktree limpio en 1e21bdd.
- git diff --stat 446b8d8 1e21bdd -- src infra: solo batch_importer.py, batch_source.py y row_contention.py.
- cdk diff sin contexto contra dev:
  - Foundation, OIDC y Simulators sin diferencias;
  - en Stage 2, solo las 16 funciones Lambda con cambio de código y metadatos del asset;
  - sin IAM, sin reemplazos, sin recursos nuevos ni eliminados y sin INVOICING_IMPORT_HALT_AT_ROW.
  Cualquier otra diferencia: detente y repórtala.
- Despliega solo Stage 2. Verifica UPDATE_COMPLETE y que la plantilla desplegada es igual a la sintetizada.

PASO 2 · Recuperación del lote anterior (huella f9efe4a9a443)
- Sin intervención: deja que la entrega SQS o el reconciliador lo retome.
- Muestrea importedThrough cada pocos minutos. Debe ser no decreciente y no debe aparecer intent_consumer_failure con PreconditionFailed. RowContention y FeedWriteConflict, solo como agregados.
- Si aparece un error_type distinto de RowContention, detente y repórtalo.
- Al terminar verifica:
  - IMPORT DONE e importedThrough = rowCount;
  - closedAt y countsAreFinal;
  - 10.000 ITEM#;
  - todas las filas en estado terminal;
  - un número por documento en cada serie;
  - SEQ# contiguas en la ventana.
- DLQ: si hay mensajes de este IMPORT, después de DONE reenvíalos a la cola de origen con un move task, sin purgar. Comprueba que se reconozcan como ALREADY_DONE o IGNORED.
- Estado final: DLQ en 0, alarmas de DLQ en OK y las doce colas vacías.
- Evidencia en docs/reports/stage-4-dev-evidence.md, sección «Recuperación bajo contención» (no es P-15). PR documental y fusiona.

PASO 3 · Repetición de P-15
Aplica las ocho «Condiciones de P-15 (T4.17)» con los cambios de la sección 5 de la revisión de P-15:
- Ventana exclusiva y CloudTrail LookupEvents legible, comprobado antes del envío.
- Despliega solo Stage 2 desde 1e21bdd con -c invoicing:loadRestartRun=<run nuevo de 16 hexadecimales en minúscula>. En cdk diff, el único cambio es la variable del importador. Confirma el arranque en frío con Init Duration.
- Cuatro series nuevas en establecimientos exclusivos (2.500 números cada una) y una serie de caja, todas inicializadas con corte cero antes de admitir. No reutilices las del intento anterior.
- Fases submit, sample y cashier concurrentes. verify al menos 15 minutos después del fin de la ventana. Debe acreditar checkpointCut = 5000, la reanudación desde 5000 e IMPORT DONE.
- Una alarma FeedWriteConflict en ALARM no invalida la ventana; una DLQ en ALARM sí.
- Agregados adicionales:
  - suma de FeedWriteConflict;
  - número de RowContention;
  - invocaciones del importador con sus resumedAt (5000 tras el corte; las demás, checkpoints parciales crecientes);
  - tasa de avance de lastSeq del emisor;
  - error_type distintos de RowContention, si los hay.
- Al terminar, pase o falle, retira el contexto, redespliega Stage 2 sin contexto desde 1e21bdd y verifica que la variable no está.
- Evidencia agregada en docs/reports/T4.17.md y en #115. PR documental y fusiona.
- No cierres #115 ni #83.

EN PARALELO · Etapa 5
- Continúa los carriles según docs/reviews/stage-5-plan.md, fusionando en verde y sin desplegar.
- Al completar 5a (T5.2–T5.8) o 5b (T5.9–T5.13), detén ese carril y pide la revisión del bloque.

Antes de cada push: ruff check, ruff format --check, mypy --strict src infra simulators tests, pytest -m "not integration", fab guard --target origin/dev, cdk synth --no-lookups con los destinos de ejemplo sin credenciales y escaneo de secretos.
Código en inglés, sin comentarios, sin bucles, sin else tras return, un tipo por archivo.

Informe final en español:
- PR y SHA.
- SHA desplegado y resumen del cdk diff de cada despliegue.
- Evidencia del drenaje.
- Resultados de P-15 con todos los agregados.
- Issues cerrados y abiertos.
- Bloque «Para Claude» con el texto exacto para pedir:
  (1) la revisión de los resultados de P-15;
  (2) cuando corresponda, la revisión de los bloques 5a y/o 5b.
```

## Diferencia del `cdk diff` antes de desplegar `1e21bdd`

**Dictamen: esperada y autorizada, solo en dev.** Se autoriza desplegar Stage 2 de dev desde `1e21bdd` con:
- la actualización de código de las **18** funciones;
- la sustitución de la `AWS::Lambda::Version` anterior de `client-codelabs` por una nueva;
- el avance del alias `active` a esa versión.

Se mantienen las demás condiciones de la revisión de H18–H19. El head de dev sigue sin autorización de despliegue.

**Origen de la diferencia con mi revisión anterior.** Cité 16 funciones porque mi síntesis usó `infra/targets.example.json`, que no activa los dos componentes exclusivos de dev:
- **`template-publisher`:** `Stage2Stack._wire_template_publisher` lo crea solo si el destino es `dev` y hay `devTemplatePublisherRoleArn` (`infra/stage2_functions.py:23` y `:76-79`).
- **`client-codelabs`:** `Stage2Stack._wire_client_mapper` lo crea solo si el destino es `dev` y hay `devCodelabsInvoiceIssuer` (`infra/stage2_functions.py:21` y `:63-67`).

Los destinos privados de dev definen ambos, así que esa Stage 2 tiene 16 + 2 = 18 funciones, todas con el mismo `lambda_.Code`.

### Verificación ejecutada

Sinteticé `446b8d8` y `1e21bdd` con `cdk synth --no-lookups`, sin credenciales, usando un destino sintético: la plantilla de ejemplo más `devCodelabsInvoiceIssuer` y `devTemplatePublisherRoleArn` ficticios con el formato que valida `Stage2Settings`.

| Stack | Resultado |
|---|---|
| Foundation, OIDC y Simulators de dev; Evidence; Foundation y OIDC de prod | Idénticas |
| Stage 2 de dev | 18 `AWS::Lambda::Function`, todas solo con cambio del hash del asset (`Code.S3Key`, `aws:asset:path`). Una `AWS::Lambda::Version` eliminada (`clientcodelabsCurrentVersion…b1a6cda8…`) y una añadida (`clientcodelabsCurrentVersion…54284f20…`), ambas sin `DeletionPolicy`. El único cambio que no es de hash es `CodelabsMapperAlias.FunctionVersion`, que pasa de la versión antigua a la nueva. Sin IAM, sin otras altas o bajas, sin cambios fuera de `Resources` y sin `INVOICING_IMPORT_HALT_AT_ROW`. |
| Stage 2 de certification y production | 16 funciones, solo cambio de hash |

El resultado coincide con el `cdk diff` real informado.

### Por qué es el comportamiento esperado

- **Asset compartido.** Las 18 funciones usan el mismo asset, y cualquier cambio en `src/` cambia su hash. El código de `client-codelabs` y `template-publisher` no cambia: `git diff 446b8d8 1e21bdd -- src` solo toca los tres archivos de la corrección. Su comportamiento es idéntico.
- **Versión nueva.** `create_codelabs_mapper` usa `worker.current_version`. CDK nombra esa versión con un hash de la configuración de la función, código incluido. Al cambiar el asset hay versión nueva, la anterior desaparece del template y el alias pasa a la nueva. Es el diseño de `currentVersion`.
- **Precedente.** Lo mismo ocurrió en el despliegue de `446b8d8` («la retirada de la versión previa del adaptador», [evidencia de la etapa 4](../reports/stage-4-dev-evidence.md#reintento-del-15-de-diciembre--446b8d8)).
- **Sin impacto para los consumidores.**
  - La API invoca el adaptador por el ARN del alias (`api.add_environment(INVOICE_MAPPER_ARN, mapper.function_arn)` sobre el `Alias`), nunca por un número de versión.
  - CloudFormation crea la versión nueva y actualiza el alias antes de borrar la anterior en la limpieza. Si falla, el rollback devuelve el alias a la versión anterior, que todavía existe.
  - Al no tener `DeletionPolicy`, la versión antigua se elimina en la limpieza. Nada más la referencia: sin concurrencia aprovisionada ni event source mappings.
- **Rollback de código.** Volver a `446b8d8` crearía una versión nueva con ese código; no hace falta conservar la anterior.

### Condiciones del despliegue

1. **SHA y alcance.** `1e21bdd` desde un worktree limpio; solo Stage 2 de dev.
2. **`cdk diff` real.** Debe coincidir exactamente con lo informado:
   - Foundation, OIDC y Simulators sin diferencias;
   - 18 funciones solo con `Code.S3Key` y `aws:asset:path`;
   - una `AWS::Lambda::Version` de `client-codelabs` sustituida;
   - `FunctionVersion` del alias `active` actualizado;
   - sin IAM, sin otras altas, bajas o reemplazos y sin variable de corte.

   Cualquier otra diferencia detiene el despliegue.
3. **Después del despliegue:**
   - `UPDATE_COMPLETE`;
   - plantilla desplegada igual a la sintetizada;
   - el alias `active` apunta a la versión nueva;
   - una invocación del piloto que use el adaptador pasa. Basta `test_dev_pilot.py`, después de confirmar `UPDATE_COMPLETE`.
4. **Redespliegues con contexto para P-15.** Solo deben añadir la variable del importador. Como el adaptador no recibe esa variable, no debe aparecer otra versión nueva en ese `cdk diff`. Si aparece, se detiene.
5. **Después:** recuperación del lote, repetición de P-15 y etapa 5 en paralelo, sin cambios respecto de la revisión de H18–H19.

### Prompt para Codex

```text
Repositorio FrancisU20/CodelabsElectronicInvoicing. Lee AGENTS.md y docs/reviews/block-4c.md, secciones «Revisión de P-15 · contención del feed en el importador», «Revisión de H18–H19 · corrección de la contención del feed (#135)» y «Diferencia del cdk diff antes de desplegar 1e21bdd». No escribas que Claude aprobó nada salvo que exista el archivo del dictamen y lo enlaces.

AUTORIZACIÓN PERMANENTE DE FRANCISCO:
- Fusiona en dev tus PR documentales con Quality en verde (merge commit, sin force push).
- Despliega en dev y ejecuta pruebas integration en dev con el perfil codelabs-invoicing-dev. Antes de cada operación, aws sts get-caller-identity. Si SSO caducó, detente y pide solo eso.
- Decide los detalles técnicos sin preguntar, dentro de los dictámenes.

LÍMITES:
- Nunca master, prod, celcer ni producción del SRI.
- El único SHA desplegable es 1e21bdd. Nunca despliegues 08c2d82, b208e4c ni el head de dev: la etapa 5 no tiene autorización de despliegue.
- Sin purgas, cancelaciones ni edición manual de checkpoints, filas, series o colas.
- Máximo dos rondas por puerta.
- Sin secretos, IDs de cuenta, ARN ni datos personales en commits, issues o reportes; solo agregados y huellas.

PASO 0 · Registrar el dictamen
- Rama docs/issue-115-cdk-diff-review desde origin/dev.
- Copia docs/reviews/block-4c.md tal cual desde el checkout principal y verifica con cmp.
- PR documental con «Refs #115». Fusiónalo.

PASO 1 · Despliegue de 1e21bdd (solo Stage 2 de dev)
- Worktree limpio en 1e21bdd.
- git diff --stat 446b8d8 1e21bdd -- src infra: solo batch_importer.py, batch_source.py y row_contention.py.
- cdk diff sin contexto. Debe coincidir exactamente con:
  - Foundation, OIDC y Simulators sin diferencias;
  - 18 AWS::Lambda::Function solo con Code.S3Key y aws:asset:path;
  - una AWS::Lambda::Version de client-codelabs sustituida;
  - FunctionVersion del alias active actualizado;
  - sin IAM, sin otras altas, bajas o reemplazos y sin INVOICING_IMPORT_HALT_AT_ROW.
  Cualquier otra diferencia: detente y repórtala.
- Despliega solo Stage 2.
- Verifica:
  - UPDATE_COMPLETE;
  - plantilla desplegada igual a la sintetizada;
  - el alias active apunta a la versión nueva.
- Ejecuta test_dev_pilot.py después de confirmar UPDATE_COMPLETE.

PASO 2 · Recuperación del lote anterior (huella f9efe4a9a443)
- Sin intervención: deja que la entrega SQS o el reconciliador lo retome.
- Muestrea importedThrough cada pocos minutos. Debe ser no decreciente y no debe aparecer intent_consumer_failure con PreconditionFailed. RowContention y FeedWriteConflict, solo como agregados.
- Si aparece un error_type distinto de RowContention, detente y repórtalo.
- Al terminar verifica:
  - IMPORT DONE e importedThrough = rowCount;
  - closedAt y countsAreFinal;
  - 10.000 ITEM#;
  - todas las filas en estado terminal;
  - un número por documento en cada serie;
  - SEQ# contiguas en la ventana.
- DLQ: si hay mensajes de este IMPORT, después de DONE reenvíalos a la cola de origen con un move task, sin purgar. Comprueba que se reconozcan como ALREADY_DONE o IGNORED.
- Estado final: DLQ en 0, alarmas de DLQ en OK y las doce colas vacías.
- Evidencia en docs/reports/stage-4-dev-evidence.md, sección «Recuperación bajo contención» (no es P-15). PR documental y fusiona.

PASO 3 · Repetición de P-15
Aplica las ocho «Condiciones de P-15 (T4.17)» con los cambios de la sección 5 de la revisión de P-15:
- Ventana exclusiva y CloudTrail LookupEvents legible, comprobado antes del envío.
- Despliega solo Stage 2 desde 1e21bdd con -c invoicing:loadRestartRun=<run nuevo de 16 hexadecimales en minúscula>.
  - En cdk diff, el único cambio es la variable del importador. No debe aparecer otra versión de client-codelabs; si aparece, detente.
  - Confirma el arranque en frío con Init Duration.
- Cuatro series nuevas en establecimientos exclusivos (2.500 números cada una) y una serie de caja, todas inicializadas con corte cero antes de admitir. No reutilices las del intento anterior.
- Fases submit, sample y cashier concurrentes. verify al menos 15 minutos después del fin de la ventana. Debe acreditar checkpointCut = 5000, la reanudación desde 5000 e IMPORT DONE.
- Una alarma FeedWriteConflict en ALARM no invalida la ventana; una DLQ en ALARM sí.
- Agregados adicionales:
  - suma de FeedWriteConflict;
  - número de RowContention;
  - invocaciones del importador con sus resumedAt (5000 tras el corte; las demás, checkpoints parciales crecientes);
  - tasa de avance de lastSeq del emisor;
  - error_type distintos de RowContention, si los hay.
- Al terminar, pase o falle, retira el contexto, redespliega Stage 2 sin contexto desde 1e21bdd y verifica que la variable no está y que el cdk diff posterior está vacío.
- Evidencia agregada en docs/reports/T4.17.md y en #115. PR documental y fusiona.
- No cierres #115 ni #83.

EN PARALELO · Etapa 5
- Continúa los carriles según docs/reviews/stage-5-plan.md, fusionando en verde y sin desplegar.
- Al completar 5a (T5.2–T5.8) o 5b (T5.9–T5.13), detén ese carril y pide la revisión del bloque.

Antes de cada push: ruff check, ruff format --check, mypy --strict src infra simulators tests, pytest -m "not integration", fab guard --target origin/dev, cdk synth --no-lookups con los destinos de ejemplo sin credenciales y escaneo de secretos.
Código en inglés, sin comentarios, sin bucles, sin else tras return, un tipo por archivo.

Informe final en español:
- PR y SHA.
- SHA desplegado y resumen del cdk diff de cada despliegue.
- Evidencia del drenaje.
- Resultados de P-15 con todos los agregados.
- Issues cerrados y abiertos.
- Bloque «Para Claude» con el texto exacto para pedir:
  (1) la revisión de los resultados de P-15;
  (2) cuando corresponda, la revisión de los bloques 5a y/o 5b.
```
