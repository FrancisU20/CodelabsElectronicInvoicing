# Revisión del bloque 4b · Importación, estado y consulta (T4.7–T4.12)

**Dictamen del bloque:** Cambios requeridos. Cuatro hallazgos mayores: un permiso de IAM que falta en T4.12 (H1, defecto real en AWS) y tres pruebas de casos relevantes (H2 en T4.7, H9 y H10 en T4.8). En H2, H9 y H10 el código es correcto y solo falta demostrarlo. El diseño de fondo es correcto, reutiliza los mecanismos existentes y no reabre decisiones cerradas.
**Commits revisados:** `297e389` (#100), `a4ecd63` (#106), `ac89eb5` (#107), `75c93a3` (#108), `a3104ea` (#109) y `3e6b75f` (#110), apilados linealmente sobre `dev@da8c394`.

| PR | Tarea | Dictamen | Hallazgos |
|---|---|---|---|
| #100 | T4.7 Importador y checkpoints | Cambios requeridos (solo pruebas) | H2 (mayor), H3, H6 |
| #106 | T4.8 Filas, contadores y retención | Cambios requeridos (solo pruebas) | H4, H8, H9 (mayor), H10 (mayor) |
| #107 | T4.9 Despacho masivo | Cambios menores | H5, H6, H7, H8 |
| #108 | T4.10 Consultas y paginación | Cambios menores | H4 (comparte la corrección de T4.8) |
| #109 | T4.11 Feed y conflictos | Aprobado | — |
| #110 | T4.12 Infraestructura de lotes | Cambios requeridos | H1 (mayor) |

## Verificación ejecutada

Worktree aislado y desacoplado, eliminado al terminar. Cada cabecera se verificó contra su base inmediata.

| Cabecera | ruff | format | mypy --strict | pytest -m "not integration" | fab guard (base inmediata) |
|---|---|---|---|---|---|
| `297e389` | OK | 690 | 574 archivos OK | 995 aprobadas, 30 deseleccionadas | sin hallazgos |
| `a4ecd63` | OK | 695 | 578 OK | 1002 | sin hallazgos |
| `ac89eb5` | OK | 698 | 580 OK | 1007 | sin hallazgos |
| `75c93a3` | OK | 704 | 585 OK | 1015 | sin hallazgos |
| `a3104ea` | OK | 706 | 586 OK | 1017 | sin hallazgos |
| `3e6b75f` | OK | 708 | 587 OK | 1026 | sin hallazgos |

- **`fab guard`:** en todos los casos, el único aviso fue la falta de tarjeta de decisión, propio de un HEAD separado.
- **`cdk synth`:** con `infra/targets.example.json`, CDK 2.1149.0, `--no-lookups` y sin credenciales (variables de AWS vacías), la síntesis es correcta. Plantilla revisada:
  - `manifests/`: versión actual a 1 día y no actuales a 1 día, sin filtro de etiquetas;
  - Journal con Object Lock y sin retención por defecto;
  - denegación de `s3:BypassGovernanceRetention` sobre `manifests/*` para cualquier principal;
  - importador con timeout de 300 s, concurrencia reservada 2, `MaximumConcurrency` 2, lote de 1, `ReportBatchItemFailures`, visibilidad de 1.800 s y DLQ a los 5 intentos;
  - alarmas `ImportBacklog` (300 s), DLQ (≥ 1 mensaje) y `StagingSize` (1 GiB por día).
- Quality en SUCCESS en los seis PR, coincidente con lo anterior.
- `052a092` contiene la segunda revisión de 4a idéntica al archivo del revisor.
- Las 31 pruebas citadas en `TRACEABILITY.md` para T4.7–T4.12 existen.

### Accesos reales frente a IAM

Para no deducir permisos a ojo, se instrumentaron el almacén de estado y el de objetos en memoria. Se registraron las operaciones por prefijo de partición dentro de `BatchImporter.process`, `BatchLifecycle.reconcile` y `AdmissionActivator.activate` y `activate_pending`, al ejecutar las pruebas de lotes. Después se compararon con la plantilla sintetizada.

| Componente | Operaciones observadas | ¿Cubiertas por IAM? |
|---|---|---|
| Importador | `GetItem` sobre `BATCH#`, `DOC#`, `FEED#`, `SERIES#` e `ISSUER#…/EXT#`. `Put` sobre `BATCH#`, `DOC#`, `FEED#`, `SERIES#` e `ISSUER#…#<amb>`. `Update` sobre `BATCH#` y `FEED#`. S3 `GetObject` y etiquetas en `admissions/`; versión fijada en `manifests/` | Sí |
| Reconciliador · ciclo de vida | `GetItem` y `Query` sobre `BATCH#`, `Update` sobre `BATCH#`, `GetObject` de `admissions/`, retención en `manifests/` | Sí |
| Activación de lote (reconciliador y `admission-activator`) | **`PutItem` sobre `BATCH#`** (la intención `IMPORT`), `Update` sobre `BATCH#`, `ADMISSION#` e `ISSUER#`, `Put` sobre `IDEM#` | **No** → H1 |

### Mutaciones propias

Una copia del árbol por mutación, sin `__pycache__`, con `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` apuntando a la copia y control positivo previo (1.026 aprobadas).

| # | Mutación | Resultado | Prueba que la detecta / hallazgo |
|---|---|---|---|
| m01 | Reanudación sin comprobar `ITEM#` existente | Detectada | `test_batch_import_recovers_across_checkpoint_without_repeating_rows` |
| m02 | Checkpoint sin condición `importedThrough = n` | Detectada | `test_import_resumes_only_the_activated_version[inline]` |
| m03 | `open` sin decisión `COMMITTED` | **Sobrevive** | H3 |
| m04 | `open` sin revisión de cabecera | **Sobrevive** | H3 |
| m05 | `open` sin `generation_can_process` | **Sobrevive** | H2 (mayor) |
| m06 | Movimiento de fila sin −1 | Detectada | `test_p08_batch_number_conflict_is_visible_after_acceptance` |
| m07 | Movimiento sin condición de identidad `documentId` | **Sobrevive** | H8 |
| m08 | Cierre sin ampliar la retención | Detectada | `test_open_manifest_renews_and_closes_once_after_last_checkpoint` |
| m09 | Renovar a los 89 días | Detectada | la misma |
| m10 | Ciclo de vida sin comprobar el ambiente | **Sobrevive** | H8 |
| m11 | `countsAreFinal` sin `closedAt` | **Sobrevive** | H4 (la prueba de H4 lo cubre) |
| m12 | Cursor de filas sin `clientId` | Sobrevive · equivalente | El lote pertenece a un solo cliente y `confirmed_header` lo exige antes de leer el cursor. Sin acción |
| m13 | `confirmed_header` sin barrera de cliente | Sobrevive · equivalente en HTTP | `M2mHandler._header` aplica la misma barrera antes. Defensa en profundidad. Sin acción |
| m14 | `AdmissionJournal` sin vínculo UUIDv5 ↔ lote y posición | **Sobrevive** | H8 |
| m15 | Lectura por rango sin comprobar `ContentLength` | **Sobrevive** | H8 |
| m16 | Materializador sin barrera `Foreign batch` | Sobrevive · equivalente | El alcance se construye desde el mismo checkpoint en `composition/batch_import.py`. Sin acción |
| m17 | Reserva individual en curso tratada como rechazo de fila | **Sobrevive** | H9 (mayor) |
| m18 | Cierre de devolución sin mover el contador de la fila | **Sobrevive** | H10 (mayor) |
| m19 | Carril interactivo para la fila en el turno | Detectada | `test_returned_bulk_row_uses_its_correction_anchor_and_keeps_the_lane` |
| m20 | `EXT#` de fila con otro hash | Detectada | `test_batch_row_and_individual_route_share_external_id[batch]` |
| m21 | Cierre sin `importedThrough = N` | Detectada | `test_open_manifest_renews_and_closes_once_after_last_checkpoint` |
| m22 | Último checkpoint sin `DONE` | Detectada | `test_p08_batch_number_conflict_is_visible_after_acceptance` |

Resultado: 9 detectadas, 3 equivalentes y 10 supervivientes que se convierten en H2, H3, H4, H8, H9 y H10. Las mutaciones que declaran los reportes de T4.7–T4.12 son coherentes con estas.

## Matriz de cumplimiento

| Requisito | Evidencia | Estado |
|---|---|---|
| Importar solo tras `COMMITTED` | `BatchSource.open` exige cabecera `ACCEPTED`, revisión, generación y decisión `COMMITTED` del propietario (`batch_source.py:34-72`) | Cumple. Dos comprobaciones sin prueba: H2 y H3 |
| Checkpoint idempotente | `BatchCheckpoint.advance` condiciona a `importedThrough = n` y al propietario. `DONE` va en la transacción del último avance (`outbox_publisher.apply_effect`) | Cumple. m02 y m22 detectadas |
| Reanudación sin repetir efectos | `ITEM#` con `attribute_not_exists` en la misma transacción que todos los efectos de la fila. La reanudación salta las filas existentes si coincide el `documentId` | Cumple. m01 detectada |
| Lectura por `VersionId` | `batch_entries` y `row_payload` leen la versión fijada. El rango exige `ContentLength` exacto | Cumple |
| UUIDv5 por posición | `ImportRow.document_id = row_document_id(batchId, position)`. `AdmissionJournal._batch_payload` comprueba el vínculo | Cumple |
| Exclusividad de `externalId` | `EXT#` en `ACTIVE` en la transacción de la fila. `RESERVED` ajeno reintenta. Mismo hash da `DUPLICATE`, otro hash da `REJECTED/BUSINESS_KEY_CONFLICT` | Cumple. Falta la prueba de `RESERVED` → H9 |
| Atomicidad de la fila | Una transacción: `ITEM#`, `DOC#/HEADER`, `EXT#`, índice de número, reserva de nota, `INTENT#`, `COUNTER#`, `HEAD`, `SEQ#` y snapshot | Cumple |
| Contadores ante concurrencia | Cada movimiento condicionado a `rowState` e identidad, con −1 y +1 en la misma transacción. `combine` agrupa eventos dobles | Cumple. Cierre sensible a lecturas parciales: H4. Cierre administrativo sin prueba: H10 |
| Cierre y renovación a 80 y 90 días | `BatchLifecycle` con `GSI_DUE` cada 5 min. `renewAt = activación + 80 días`. Cierre único con `closedAt` y ampliación a cierre + 90 | Cumple |
| Aislamiento | Controlador y servicio exigen cliente, emisor y ambiente. El cursor HMAC liga ambiente, emisor, cliente, lote y filtro | Cumple |
| Despacho masivo sin afectar al interactivo | Filas a `issue-bulk`, cupo masivo del limitador en despacho y autorización, misma cola de autorización y entrega | Cumple. Decisión de carril repetida en tres sitios: H5 |
| Paginación y lectura fuerte | `query_strong` con `ConsistentRead`, filtro en servidor y `LastEvaluatedKey` en página vacía | Cumple |
| P-08 | `errorCode` de numeración en fila, documento, evento y proyección. `REJECTED` previo a la serie se distingue | Cumple |
| IAM | Importador mínimo y sin etiquetado de manifiestos. Retención solo para API y reconciliador | **No cumple** en la activación de lotes: H1 |
| Object Lock, ciclo de vida, DLQ, alarmas y concurrencia | Plantilla sintetizada (arriba) | Cumple |
| Presupuesto S3 | Sin anchor ni decisión por fila. La firma lee la fila por rango de la versión fijada. Por lote: anchor + decisión; con manifiesto, +2 PUT y 2 de retención, más renovaciones | Cumple la respuesta 6 corregida y H5 de 4a |
| Sin GSI, NAT ni costo fijo nuevo | `GSI_DUE` reutilizado, sin VPC. Costo fijo: 3 alarmas nuevas por stack, previstas en el plan | Cumple |

## Invariantes (AGENTS.md §5)

| Inv. | Cómo se intentó romperlo | Resultado |
|---|---|---|
| 1 · Frontera | Importar sin `COMMITTED` (m03) | El código lo impide, pero ninguna prueba lo detecta → H3 |
| 2 · Reserva exclusiva | Intercalar ruta individual y fila; `EXT#` con otro hash (m20); reserva individual en curso (m17) | Cubierto salvo la reserva en curso → H9 (mayor) |
| 7 · Ambientes y generación | Importar con generación vencida en producción (m05) o cabecera de otra revisión (m04) | Sin prueba → H2 (mayor) y H3 |
| 9 · Feed | Doble evento con contadores combinados, resincronización P-08 | Cubierto |
| 10 · Datos personales | Colas con solo identificadores, logs con hash de `intentId` | Cubierto |
| 11 · TTL | Sin TTL en `ITEM#`, `COUNTER#` ni cabecera | Cubierto |
| 13 · Idempotencia | Reentrega del mismo `IMPORT`, caída antes y después del checkpoint (m01, m02, m22) | Cubierto |

## Hallazgos

| # | Severidad | PR | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|---|
| H1 | Mayor | #110 | `infra/state_access.py:61` y `:66` | La activación de un lote escribe la intención `IMPORT` como `PutItem` en `BATCH#<id>` (`admission_state.py:299`). Solo la API tiene `PutItem` sobre `BATCH#*`. La recuperación automática no tiene ese permiso: el reconciliador (`admission_reconciler.py:50`) y `admission-activator`, invocado desde `reconcile.py` ante `CommittedAdmissionOverdue`. En AWS, un lote cuya respuesta se pierde tras `COMMITTED` y que el cliente no reintenta nunca se activa. La alarma se repite y P-02(b) falla por la vía del reconciliador. Las pruebas no lo ven porque el almacén en memoria no aplica IAM, y `test_import_intentions_can_be_published_and_resumed` solo comprueba `GetItem` y `UpdateItem` | Añadir `BATCH` a `PUT` de `"admission-activator"` y de `"reconciler"` en `WORKER_ACCESS` | `test_batch_activation_roles_can_write_the_import_intent`, parametrizada con `api`, `admission-activator` y `reconciler`: cada política concede `dynamodb:PutItem` con `dynamodb:LeadingKeys` que incluye `BATCH#*` y `EnclosingOperation = TransactWriteItems`. Mutación: quitar `BATCH` de `PUT` del reconciliador → falla |
| H2 | Mayor | #100 | `src/invoicing/application/batches/batch_source.py:47` | La comprobación `generation_can_process` del importador (invariante 7) no tiene prueba: m05 sobrevive. P-06 corre en certificación, donde la función devuelve siempre `True` | Sin cambio de código | `test_production_import_rejects_a_stale_activation_generation`: rig en `PRODUCTION`, cabecera con `activationGeneration = g` y perfil del emisor con `g + 1` → `process` no materializa filas, `importedThrough` sigue en 0 y la intención queda `PUBLISHED`. Mutación m05 → falla |
| H3 | Menor | #100 | `batch_source.py:46` y `:64` | Dos comprobaciones defensivas de `open` sin prueba: revisión de la cabecera frente a la intención (m04) y decisión `COMMITTED` del propietario (m03) | Sin cambio de código | `test_import_rejects_uncommitted_or_mismatched_header`, parametrizada: (a) `AdmissionJournal.decision` sin `COMMITTED` y (b) cabecera con `revision = 2` → `ValueError("Inactive…")`, sin filas y con la intención `PUBLISHED`. Mutaciones m03 y m04 → fallan |
| H4 | Menor | #106 y #108 | `batch_lifecycle.py:83` y `batch_queries.py:43` | El cierre y `countsAreFinal` solo comparan los terminales con N. Una `Query` es *read-committed* frente a `TransactWriteItems` y puede ver la mitad de un movimiento. Por ejemplo, `NOT_AUTHORIZED → CLOSED_WITHOUT_CORRECTION` con el +1 visible y el −1 todavía no, mientras queda una fila no terminal. Así se fijaría un `closedAt` irreversible antes de tiempo, con su retención de cierre + 90 | Añadir `counts_are_final(totals, imported, total)` en `batch_counters.py`: `imported == total == terminal_count(totals) == sum(totals.values())`. Usarla en ambos sitios (en `batch_queries` junto con `"closedAt" in header`) | `test_batch_does_not_close_on_an_inconsistent_counter_view`: dos filas, una `AUTHORIZED` y otra `ACCEPTED`, más un +1 directo en `COUNTER#xx#CLOSED_WITHOUT_CORRECTION` → el reconciliador no fija `closedAt` y `GET /v1/batches/{id}` devuelve `countsAreFinal = false`. Añadir en la misma prueba: con ambas filas terminales y contadores coherentes, pero antes del `reconcile`, `countsAreFinal = false` (detecta m11). Mutación: quitar `sum(...)` → falla |
| H5 | Menor | #107 | `outbox_publisher.py:229`, `series_turn_worker.py:69`, `authorization_poller.py:125` | La regla «fila de lote → carril masivo» está repetida en tres sitios con `ROW_IDENTIFIER.fullmatch` | Añadir en `domain/batch_row.py` `is_batch_row(identifier) -> bool` y en `DispatchLane` (o en `domain/dispatch/`) `lane_for(identifier, default)`. Usarlas en los tres sitios y en `batch_counters.transition` | Las pruebas existentes de T4.9 (P-06, devolución y diferido) deben seguir pasando. Mutación: `lane_for` devuelve siempre `default` → falla P-06 |
| H6 | Menor | #100 y #107 | `batch_source.py:10`, `batch_content.py:9` | Se importa la función privada `_destination` de `manifest_admission.py` desde otros módulos | Renombrarla a `manifest_destination` (pública) y actualizar los cuatro usos | Sin prueba nueva |
| H7 | Menor | #107 | `batch_source.py:82` | `BatchSource.rows` solo se usa en pruebas (`test_batch_import.py:65,69`) | Eliminar `rows` y usar `[row.payload["externalId"] for row in source.entries(...)]` en la prueba | Sin prueba nueva |
| H8 | Menor | #106, #107 | `batch_counters.py:85-87`, `batch_lifecycle.py:53`, `admission_journal.py:95`, `s3_object_store.py:149` | Cuatro defensas de integridad o aislamiento sin prueba (m07, m10, m14 y m15) | Sin cambio de código | (a) `test_row_move_rejects_a_header_bound_to_another_row`: `ITEM#` con otro `documentId` → `move_row` y la transacción lanzan `PreconditionFailed`. (b) `test_batch_lifecycle_ignores_another_environment`: `reconcile(key, PRODUCTION)` sobre un lote de certificación → `False`, sin cambios. (c) `test_row_payload_rejects_a_header_with_another_position`: `DOC#/HEADER` con `batchPosition` alterada → `AdmissionError(UNAVAILABLE)`. (d) `test_manifest_range_rejects_a_short_response`: cliente simulado con `ContentLength` distinto del rango → `ValueError`. Mutaciones m07, m10, m14 y m15 → fallan |
| H9 | Mayor | #106 | `batch_materializer.py:47-48` | Si la clave `EXT#` está en `RESERVED` por una admisión individual en curso, la fila debe reintentarse (`IN_PROGRESS` se relanza) y no rechazarse. Ningún caso lo prueba: m17 convierte la espera en un `REJECTED` terminal y todo pasa. Es el cuarto orden de intercalación del invariante 2 | Sin cambio de código | `test_batch_row_waits_for_a_pending_individual_reservation`: POST individual interrumpido tras la reserva (`AFTER_RESERVATION`) → la importación falla sin `ITEM#00001`, con `importedThrough = 0` y la intención `PUBLISHED`. Luego se parametriza: (a) el reconciliador abandona la individual → al reimportar, la fila queda `ACCEPTED` y propietaria de `EXT#`; (b) la individual se confirma → la fila queda `DUPLICATE` con su `existingDocumentId`. Mutación m17 → falla |
| H10 | Mayor | #106 | `close_rejected_case.py:68-74` | El cierre administrativo de una devolución mueve la fila a `CLOSED_WITHOUT_CORRECTION`, terminal según el plan. Ninguna prueba lo comprueba: con m18, el contador se queda en `RETURNED` y el lote no cerraría nunca (se renovaría cada 80 días) | Sin cambio de código | `test_closed_returned_row_counts_as_terminal_and_closes_the_batch`: lote de 2 filas, una `AUTHORIZED` y otra `RETURNED`. Tras `CloseRejectedCase`, `ITEM#` queda `CLOSED_WITHOUT_CORRECTION`, con `RETURNED` −1 y `CLOSED_WITHOUT_CORRECTION` +1. El siguiente `BatchLifecycle.reconcile` fija `closedAt` y `countsAreFinal = true`. Mutación m18 → falla |

### Deuda preexistente o estructural, que no bloquea

- **D2 (crece):** `admission_state.py` llega a 552 líneas y `admission_service.py` a 438. Dividir por responsabilidad en una tarea propia, no en 4b.
- **D4 (nueva, preexistente al bloque):** `admissions/` no tiene regla de expiración, aunque §7.5 fija 90 días tras el estado final. Hoy los anchors individuales no vencen nunca y los manifiestos sí. Véase la propuesta P1.
- **D5:** dependencia en ambos sentidos entre `application/admission` y `application/batches`:
  - `admission_state`, `admission_service`, `document_effects` y `close_rejected_case` importan de `batches`;
  - `batches` importa de `admission`.

  Funciona y no duplica lógica. Resolverlo al dividir D2, moviendo `ImportRow`, `schedule_batch` y los movimientos de contador a un módulo común.

### Calidad

- **Reutilización correcta**, sin componentes paralelos:
  - publicador `apply_effect` con aplazamiento y `DONE` en la misma transacción;
  - `enqueue_turn`, `append_feed`, `prepare_note` y la validación individual;
  - `GSI_DUE` y el reconciliador existentes;
  - `FairQueue`, limitador y carriles;
  - `SignedCursor`, extraído del cursor del feed y compartido por feed y lotes.
- Sin comentarios, bucles, `type: ignore` ni `noqa`. Tipado completo e identificadores en inglés.
- **Cambio aditivo para las seis familias:** `errorCode` aparece ahora también en `GET /v1/documents/{id}` y en el feed para los `CONFLICT` de numeración de documentos individuales. No rompe consumidores.

## Propuestas de cambio de arquitectura

**P1 · Reentrega y corrección de filas después de cierre + 90 días (decide Francisco; no bloquea 4b).**

- **El problema:**
  - `DeliverySource.load` obtiene el destinatario del payload de admisión;
  - para una fila, ese payload es su rango en el manifiesto, que vence a cierre + 90 días;
  - una reentrega (`POST /v1/documents/{id}/deliveries`) pedida después fallará con `UNAVAILABLE` y acabará en DLQ;
  - lo mismo ocurre con la corrección de una nota de crédito de lote.
- **Por qué hoy no pasa con documentos individuales:** su anchor sigue existiendo (D4). Según §7.5, también debería vencer a los 90 días.
- **Recomendación:** mantener §7.5 para ambos canales y que la admisión de una reentrega o corrección compruebe antes si el payload existe. Si no existe, responder `409` con un código propio (por ejemplo `SOURCE_PAYLOAD_EXPIRED`), sin encolar trabajo que nunca terminará.
- **Alternativa rechazada:** copiar el correo del comprador a `DOC#/HEADER`. Conservaría datos personales 7 años en la tabla.
- **Cuándo:** en la etapa 5, junto con D4.

## Respuesta a las decisiones de los reportes

- **T4.8, particiones e intervalo:** 16 particiones de contador y revisión cada 5 min son razonables. Se confirman en T4.17, como propone el reporte. El costo de revisar cada 5 min es una escritura de cabecera más su réplica en `GSI_DUE` por lote abierto. Debe figurar en T4.16.
- **T4.10, filtro de DynamoDB tras el límite:** aceptado. Las páginas vacías con cursor quedan documentadas.
- **T4.12, validación efectiva en `dev`:** H1 muestra por qué hace falta. En 4c, T4.13 debe ejecutar P-02(b) por la vía del reconciliador en `dev`, no solo por reintento del cliente.

## Orden de fusión y conflictos

1. **Ahora, con merge commit (sin squash ni rebase) y comprobando Quality en `dev` después de cada uno:** #100 → #106 → #107 → #108 → #109.
   - H2, H9 y H10 son mayores, pero piden solo pruebas: el código que deben demostrar ya existe y es correcto.
   - H3–H8 son de pruebas o de calidad y no cambian el comportamiento, salvo H4, cuya ventana es mínima.
   - Con la cadencia por bloque, `dev` no se despliega hasta cerrar 4b. Por eso estas correcciones pueden llegar en la rama abierta del bloque sin riesgo, como en 4a.
   - Corregir cada rama apilada obligaría a reapilar cinco PR sin beneficio.
2. **#110 bloqueado.** Codex rebasa `feat/issue-105-batch-infrastructure` sobre `dev` y aplica H1–H10 en esa rama, en commits separados por hallazgo.
   - El rebase debe ser trivial, porque #110 ya contiene la pila.
   - Si hay conflicto en `infra/state_access.py`, gana la versión con `BATCH` en `PUT` del reconciliador y del activador.
3. **Segunda revisión** solo de H1–H10. Después se fusiona #110.

## Qué queda para 4c

- **T4.13:** P-02(a–c) en ambos formatos y recuperación por reconciliador en `dev` (comprueba H1 en AWS).
- **T4.14:** P-09.
- **T4.15:** P-14.
- **T4.16:**
  - escrituras S3 por lote y retención (respuesta 6 corregida y H5 de 4a);
  - escrituras DynamoDB de la revisión cada 5 min por lote abierto.
- **T4.17:** carga de 10.000 filas, con atención a:
  - la relectura del manifiesto desde el byte 0 en cada invocación del importador;
  - la relectura del anchor en línea (≤ 5 MiB) en cada firma de fila;
  - la contención del `HEAD` del feed por emisor;
  - los valores de particiones, intervalo y umbrales de alarmas.
- **Etapa 5:** P-02(d)(e), P-09 con PITR, D4 y P1.

## Condiciones para cerrar 4b

- #100, #106, #107, #108 y #109 fusionados con Quality en verde.
- #110 con H1–H10 corregidos y sus pruebas, mutaciones detectadas y segunda revisión aprobada.
- Este dictamen y su segunda revisión registrados en `dev`.
- Issues de T4.7–T4.12 cerrados con referencia a su PR.
- Sin despliegue hasta entonces. Tras el cierre, el primer despliegue a `dev` es el de 4a + 4b juntos.

## Para Francisco

- **Puedes fusionar ya, en orden:** #100, #106, #107, #108 y #109.
- **#110 queda bloqueado** por H1. Sin esa corrección, la recuperación automática de lotes falla en AWS aunque todas las pruebas pasen.
- **Antes del segundo dictamen**, en #110 también deben llegar las pruebas mayores H2, H9 y H10.
- **Decisión pendiente:** P1 (reentregas después de cierre + 90 días), para la etapa 5.

# Segunda revisión · H1–H10 (PR #110)

**Dictamen:** Aprobado
**Commit revisado:** `1c8c34f90f15218e8e26bcd73fa5d202b5bec3f3`, sobre `origin/dev` = `2aca360` (#100, #106, #107, #108 y #109 fusionados)

Alcance según §6 de CLAUDE.md: solo H1–H10 y los efectos colaterales de sus correcciones.

## Verificación ejecutada

Árbol aislado en `1c8c34f` (worktree temporal, sin credenciales):

| Comprobación | Resultado |
|---|---|
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 709 files already formatted |
| `uv run mypy` | Success: no issues found in 587 source files |
| `uv run pytest -m "not integration"` | 1040 passed, 30 deselected |
| `fab guard --target origin/dev` | Sin hallazgos. Solo el aviso conocido de ficha de decisión en HEAD separado |
| `cdk synth --no-lookups` con `infra/targets.example.json` | Sintetiza. En `DevStage`, las políticas de `admission-activator` y `reconciler` tienen `dynamodb:PutItem` con `LeadingKeys` `BATCH#*` y `EnclosingOperation` `TransactWriteItems` |
| GitHub | #110 abierto, `MERGEABLE`/`CLEAN`, Quality `SUCCESS` en `1c8c34f`. Solo #105 sigue abierto entre los issues de la etapa 4 |

**Alcance del diff `origin/dev...1c8c34f`:** 32 archivos.
- `57575c0`: T4.12.
- `6b15691`: este dictamen, idéntico byte a byte al de la primera revisión.
- `3151169`–`fedfc5c`: un commit por hallazgo, H1 a H10.
- `1c8c34f`: trazabilidad.

No entra nada de otra tarea.

**Pruebas existentes:** ninguna se retiró ni se debilitó. Las únicas líneas eliminadas en `tests/` son de dos tipos:
- **Adaptaciones mecánicas:**
  - `source.rows` → `source.entries`, por H7;
  - `_post` e `ImportRig` reciben `scope` por palabra clave;
  - importaciones reagrupadas.
- **Ampliaciones de parámetros:**
  - `manifests/` en `test_retention`;
  - `batch-importer` en `test_stage2`.

## Mutaciones de la segunda revisión

Cada mutación corre en una copia aislada con `PYTHONPATH` propio, sin `__pycache__` y con `pytest -x`. El control sin cambios pasa (1040). Se repitieron sobre el código nuevo las diez mutaciones que sobrevivieron en la primera revisión y m19, cuyo código cambió por H5. Se agregaron ocho sobre las correcciones (n01–n08).

| Mutación | Hallazgo | Resultado | Prueba que la detecta |
|---|---|---|---|
| m03 abrir sin `COMMITTED` | H3 | Detectada | `test_import_rejects_uncommitted_or_mismatched_header[uncommitted]` |
| m04 abrir con otra `revision` | H3 | Detectada | `test_import_rejects_uncommitted_or_mismatched_header[revision]` |
| m05 abrir sin comprobar generación | H2 | Detectada | `test_production_import_rejects_a_stale_activation_generation` |
| m07 `move_row` sin `documentId` | H8 | Detectada | `test_row_move_rejects_a_header_bound_to_another_row` |
| m10 ciclo de vida en cualquier ambiente | H8 | Detectada | `test_batch_lifecycle_ignores_another_environment` |
| m11 `countsAreFinal` sin `closedAt` | H4 | Detectada | `test_batch_does_not_close_on_an_inconsistent_counter_view` |
| m14 diario sin enlace fila–documento | H8 | Detectada | `test_row_payload_rejects_a_header_with_another_position` |
| m15 rango sin `ContentLength` | H8 | Detectada | `test_manifest_range_rejects_a_short_response` |
| m17 `IN_PROGRESS` tratado como rechazo | H9 | Detectada | `test_batch_row_waits_for_a_pending_individual_reservation[abandoned]` |
| m18 cierre de devuelto sin contador | H10 | Detectada | `test_closed_returned_row_counts_as_terminal_and_closes_the_batch` |
| m19 `series_turn_worker` sin `lane_for` | H5 | Detectada | `test_returned_bulk_row_uses_its_correction_anchor_and_keeps_the_lane` |
| n01 PUT del activador sin `BATCH` | H1 | Detectada | `test_batch_activation_roles_can_write_the_import_intent[admission-activator]` |
| n02 PUT del reconciliador sin `BATCH` | H1 | Detectada | `test_batch_activation_roles_can_write_the_import_intent[reconciler]` |
| n03 `counts_are_final` sin la suma | H4 | Detectada | `test_batch_does_not_close_on_an_inconsistent_counter_view` |
| n04 `counts_are_final` sin terminales | H4 | Detectada | `test_counter_transitions_reject_a_stale_writer_and_keep_first_close` |
| n05 ciclo de vida cierra siempre | H4 | Detectada | `test_batch_does_not_close_on_an_inconsistent_counter_view` |
| n06 `lane_for` devuelve siempre el carril por defecto | H5 | Detectada | `test_held_batch_imports_into_bulk_after_promotion_without_changing_environment[inline]` |
| n07 `authorization_poller` sin `lane_for` | H5 | Detectada | `test_held_batch_imports_into_bulk_after_promotion_without_changing_environment[inline]` |
| n08 `outbox_publisher` sin `lane_for` | H5 | Detectada | `test_held_batch_imports_into_bulk_after_promotion_without_changing_environment[inline]` |

Resultado: 19 de 19 detectadas, más el control. Los mutantes equivalentes de la primera revisión (m12, m13, m16) no cambian.

## Estado de cada hallazgo

| # | Severidad | Estado | Evidencia |
|---|---|---|---|
| H1 | Mayor | **Corregido** | `infra/state_access.py:61,66` añaden `BATCH` al PUT de `admission-activator` y `reconciler`. La síntesis lo confirma. La prueba parametrizada exige `BATCH#*` con `TransactWriteItems` para `api`, activador y reconciliador; n01 y n02 la rompen. La comprobación en AWS queda para T4.13. |
| H2 | Mayor | **Corregido** | La prueba sube `activationGeneration` del perfil de producción después de publicar. La importación falla con `Inactive`, sin fila, sin checkpoint y con la intención `PUBLISHED`. m05 la rompe. |
| H3 | Menor | **Corregido** | Prueba parametrizada: decisión `ABANDONED` y `revision` distinta. m03 y m04 la rompen. |
| H4 | Menor | **Corregido** | `counts_are_final` (`batch_counters.py:116`) exige `imported == total == terminal_count == sum`. Lo usan `BatchLifecycle._update` y `BatchQueries`, que además exige `closedAt`. La prueba con vista inconsistente no cierra y mantiene `countsAreFinal` falso antes y después del ajuste. m11, n03, n04 y n05 la rompen. |
| H5 | Menor | **Corregido** | `is_batch_row` (`domain/batch_row.py`) y `lane_for` (`domain/dispatch/dispatch_lane.py`) sustituyen las cuatro copias. n06, n07, n08 y m19 lo comprueban. Nota sin efecto: `outbox_publisher` compara `lane_for(...) == BULK` en vez de llamar a `is_batch_row`; el comportamiento es equivalente. |
| H6 | Menor | **Corregido** | `manifest_destination` es público. `batch_content` y `batch_source` ya no importan un símbolo privado. |
| H7 | Menor | **Corregido** | `BatchSource.rows` se eliminó junto con su importación sin uso. La única prueba que lo usaba pasó a `entries` sin perder aserciones. |
| H8 | Menor | **Corregido** | Las cuatro pruebas pedidas existen con el nombre indicado. m07, m10, m14 y m15 las rompen. |
| H9 | Mayor | **Corregido** | Con una reserva individual pendiente, la fila falla con `IN_PROGRESS` sin crear `ITEM#` ni avanzar. Después cubre dos ramas: abandono por reconciliador → `ACCEPTED` con la referencia de negocio del lote; confirmación → `DUPLICATE` con `existingDocumentId`. m17 la rompe. |
| H10 | Mayor | **Corregido** | Una fila `RETURNED` cerrada con `CloseRejectedCase` pasa a `CLOSED`, mueve el contador (RETURNED 0, CLOSED 1), el ciclo de vida fija `closedAt` y `countsAreFinal` es verdadero. m18 la rompe. |

**Regresiones:** ninguna. Las correcciones no tocan contratos públicos, GSIs ni recursos con costo fijo. La síntesis solo cambia por la política de H1.

## Decisiones

- **#110:** Aprobado. Francisco puede fusionarlo en `dev` y cerrar #105 con referencia al PR.
- **Registro del dictamen:** esta sección debe llegar a `dev` antes de la fusión o junto con ella. El archivo final se copia sin cambios en la rama de #110, y la copia se verifica con `cmp`.
- **Cierre de 4b:** queda cerrado cuando se cumplan las tres condiciones:
  - #110 fusionado con Quality en verde;
  - #105 cerrado;
  - este dictamen registrado en `dev`.
  
  No hay hallazgos abiertos.
- **4c:** autorizado para el trabajo local. El primer despliegue a `dev` (4a + 4b juntos) y cualquier ejecución contra `dev` requieren la autorización explícita de Francisco en esa tarea.
- **Se mantienen sin cambios:** P1, D4 y las pruebas con restauración siguen en la etapa 5. D2 y D5 siguen como deuda registrada.

## Lineamientos para 4c (T4.13–T4.17)

Reglas comunes:
- un PR por tarea, de hasta unas 700 líneas netas;
- marcadores `arch` y `TRACEABILITY.md` al día;
- `FaultInjector` y reloj controlado, sin `sleep`;
- datos sintéticos únicamente;
- sin GSIs nuevos ni costo fijo.

Cada tarea separa dos tipos de pruebas:
- **Local:** se ejecuta con `pytest -m "not integration"`; es la que cierra el PR.
- **`dev`:** pruebas `integration` y scripts listos que no se ejecutan sin autorización. Su evidencia sanitizada se adjunta después, en el issue de la tarea.

| Tarea | Local (cierra el PR) | `dev` (requiere autorización de despliegue y operación) |
|---|---|---|
| **T4.13** Frontera completa · P-02(a–c) | Ambos formatos, en línea y por manifiesto, con consumidores activos:<ul><li>(a) corte tras cada paso de §4.1; antes de la decisión, ninguna admisión pública, evento, importación, firma ni SOAP;</li><li>(b) respuesta perdida tras el paso 3, recuperada por GET, por el activador y por el reconciliador, con el mismo ID y activación única;</li><li>(c) A y B con distinto transporte y el mismo negocio: un solo ganador, una sola familia `ITEM#` y el manifiesto disponible.</li></ul> | Recuperación (b) real por `admission-activator` y `reconciler` en ambos formatos. Es la comprobación efectiva de H1 con IAM real. Evidencia: `ITEM#00001` y checkpoint creados por el rol, sin `AccessDenied` en logs. |
| **T4.14** Replay de lotes · P-09 | Todo local, con reloj controlado al día 30 y después del vencimiento de `IDEM#`, conservando `BATCHREF#`:<ul><li>la misma y otra `Idempotency-Key` devuelven `202` con `Idempotent-Replay: true`, el mismo ID, `Location`, el estado actual y sin reimportar;</li><li>contenido distinto con transporte nuevo da `409 BUSINESS_KEY_CONFLICT`; con el mismo transporte, `409 IDEMPOTENCY_KEY_REUSED`.</li></ul> | No aplica: el TTL de DynamoDB no es determinista. Basta la regresión local. |
| **T4.15** Orden entre carriles · P-14(a–e) | Filas importadas, tráfico interactivo y una serie de control, con la matriz del plan (1042 y 1043 en la misma serie):<ul><li>la serie de control progresa dentro de los cupos;</li><li>P-14(b) se cierra por consulta;</li><li>la corrección tardía se intercala con una fila ordinaria sin retroceder el cursor ni duplicar el turno;</li><li>`RELEASE_TURN` no se ensaya con lotes.</li></ul> | Rendimiento por serie y evidencia por intento contra los simuladores SOAP de `dev`. |
| **T4.16** Presupuesto | Contar los PUT en origen y las operaciones de retención de un lote en línea y otro por manifiesto, con un almacén que registre las llamadas, por configuración de catálogo (respuesta 6 corregida: 13N + 2 y 14N + 2). Además:<ul><li>la recuperación del PDF y la solicitud repetida reutilizan el pin;</li><li>medir las escrituras DynamoDB de la revisión cada 5 min por lote abierto;</li><li>comparar la síntesis con la base: sin GSI nuevo ni costo fijo.</li></ul> | No requiere `dev`. |
| **T4.17** Ensayo de carga · P-15 | Generador de 10.000 filas sintéticas en varias series y arnés de medición, validados localmente con N pequeño (por ejemplo 200) y reinicio a mitad. | Ejecución completa en `dev`:<ul><li>10.000 filas, caché fría, SOAP simulado y caja concurrente;</li><li>reinicio al llegar a 5.000 filas;</li><li>contadores exactos por estado, cero duplicados fiscales y trazabilidad por fila;</li><li>slots y tasa dentro de los límites de ambiente, emisor y carril;</li><li>STS ≤ 600/s y SSM ≤ 40/s en frío;</li><li>p95 de admisión de caja < 1 s;</li><li>costo por 1.000 frente a T4.16.</li></ul>Medir también: la relectura del manifiesto desde el byte 0 por invocación, la relectura del anchor por firma de fila, la contención del `HEAD` del feed por emisor, el número de particiones de contadores, el intervalo de revisión y los umbrales de alarmas. |

**Etapa 5, sin cambios:** P-02(d)(e), P-03 secuencia 1, P-05 y P-09 con PITR, P1 y D4.

## Para Francisco

- **#110:** puedes fusionarlo cuando esta sección esté en la rama, copiada sin cambios. Después cierra #105.
- **4b:** queda cerrado con esa fusión.
- **Siguiente bloque:** la parte local de 4c puede empezar.
- **Requieren tu autorización expresa:**
  - el primer despliegue a `dev`, de 4a + 4b juntos;
  - las ejecuciones en `dev` de T4.13, T4.15 y T4.17.
- **Riesgo que vigilar en el primer despliegue:** H1 está probado en la síntesis, pero solo T4.13 en `dev` demuestra la recuperación automática con IAM real.
