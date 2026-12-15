# Revisión del bloque 4a · Identidad y admisión de lotes (T4.1–T4.6)

**Dictamen del bloque:** Cambios requeridos. Un hallazgo mayor, en T4.6.
**Base:** `origin/dev` `1ef2488`. **Resultado integrado revisado:** `2b178c8` (#96).

| PR | Tarea | SHA | Dictamen |
|---|---|---|---|
| #91 | T4.1 Contrato e identidad | `f1dcb1a` | Cambios menores (H4) |
| #92 | T4.2 Reserva | `e58cf1b` | Aprobado |
| #93 | T4.4 Carga temporal | `5e36748` / `8c1abd7` | Aprobado |
| #94 | T4.3 Decisión y activación | `a803cb7` | Cambios menores (H3) |
| #95 | T4.5 Admisión por manifiesto | `2d26d59` | Cambios menores (H2) |
| #96 | T4.6 Retención y huérfanos | `2b178c8` | **Cambios requeridos (H1)** |

Cada hallazgo se asigna a la tarea que introdujo el código. Los cambios heredados de un PR base no se cuentan dos veces.

## Verificación ejecutada

Árbol `git archive 2b178c8`, entorno aislado, `PYTHONPATH` apuntando a la copia y `PYTHONDONTWRITEBYTECODE=1`.

| Comprobación | Resultado |
|---|---|
| `ruff check .` | Sin hallazgos |
| `ruff format --check .` | 678 archivos formateados |
| `mypy --strict src infra simulators tests` | Sin errores en 564 archivos |
| `pytest -m "not integration"` | 983 aprobadas, 30 excluidas (coincide con los reportes) |
| `fab guard --target origin/dev` (worktree limpio en `2b178c8`, eliminado al terminar) | Sin hallazgos. Solo el aviso de la tarjeta de decisión por usar un HEAD separado. |
| Quality en los seis SHA | SUCCESS |

### Mutaciones propias

Copia aislada, sin `__pycache__`, con un control antes de cada lote de mutaciones.

| # | Mutación | Escenario | Resultado | Prueba que falló |
|---|---|---|---|---|
| 0 | `INLINE_MAX_ROWS = 499` | Control de límite | **Sobrevive** (H4) | — |
| 1 | Omitir la relectura de la reserva antes de `COMMITTED` | Confirmación prematura | Detectada | `test_batch_owner_change_blocks_commit_and_release` |
| 2 | Ignorar a un propietario ajeno en `_claim` | Pérdida de exclusividad | Detectada | `test_superseded_loser_receives_abandoned_after_winner_abandoned[False]` |
| 3 | No comparar `business_reference` del anchor | Replay inconsistente | Detectada | `test_batch_reservation_prevents_redirecting_transport_to_another_reference` |
| 4 | Confirmar el lote después de `dueAt` | Confirmación tardía | **Sobrevive** (H3) | — |
| 5 | Proteger el manifiesto después de `dueAt` | Protección tardía | Detectada | `test_orphan_expires_only_after_lock_and_late_reservation_is_abandoned[after_reservation]` |
| 6 | Activar sin exigir `ADMISSION#.state = PENDING` | Activación de un abandonado | **Sobrevive** (deuda D1) | — |
| 7 | Omitir `extend_retention` | Omisión de retención | Detectada | `test_protection_failure_blocks_commit_then_inline_retry_protects_original_version[extend_retention]` |
| 8 | Omitir `anchored=true` | Omisión de etiquetado | Detectada | ídem |
| 9 | Omitir la relectura de la decisión antes de etiquetar | Carrera corregida en `2b178c8` | Detectada | `test_abandoned_manifest_is_not_retagged_before_a_crash` |
| 10 | El reconciliador no desmarca la etiqueta | Fallo concurrente del reconciliador | Detectada | `test_orphan_expires_only_after_lock_and_late_reservation_is_abandoned[after_manifest_protection]` |
| 11 | No comprobar `CopySourceVersionId` | Sustitución de `VersionId` en la copia | Detectada | `test_manifest_version_mismatch_is_rejected[copy_object]` |
| 12 | No comprobar `VersionId` al leer | Sustitución de `VersionId` en la lectura | Detectada | `test_manifest_version_mismatch_is_rejected[get_object]` |
| 13 | No vincular `uploadId` con su propietario | Aislamiento de staging | Detectada | `test_staging_key_rejects_foreign_uploads[foreign0]` |
| 14 | Omitir la primera coma del digest en flujo | Equivalencia del hash | Detectada | `test_batch_hash_is_ordered_and_independent_of_source` |
| 15 | Aceptar `externalId` repetido en el lote | Duplicados dentro del lote | Detectada | `test_batch_rejects_invalid_envelope_or_rows[changes5]` |
| 16 | Omitir la puerta por familia | Puerta cerrada | Detectada | `test_batch_route_rejects_invalid_input_before_anchor[disabled]` |

La carrera residual de T4.6 no tiene prueba: hoy no existe un punto de inyección entre la relectura de la decisión y `set_tags` (ver H1).

## Matriz de cumplimiento

| Tarea | Entregable | Evidencia | Estado |
|---|---|---|---|
| T4.1 | Sobre `documentType` + `batchExternalId` + una sola fuente | `batch_envelope.py:27-53` | Cumple |
| T4.1 | Una familia, puerta antes del anclaje, varias series | `batch_envelope.py:37-38`, `batch_rows.py:59-60` | Cumple |
| T4.1 | Lote en línea de 1 a 500 filas y ≤ 5 MiB | `batch_envelope.py:41`, `invoice_handler.py:146` | Cumple; falta la prueba del límite 500 (H4) |
| T4.1 | `payloadHash` de `{documentType, rows}` sin datos de la fuente, calculado en flujo | `batch_rows.py:33-54`, `payload_hash.py` | Cumple; equivalencia probada (mutación 14) |
| T4.1 | Validación por fila diferida a política (respuesta 1) | `invoice_request.py` con `defer_policy`, `remission_policy.py` | Cumple; las rutas individuales no cambian (suite completa) |
| T4.1 | `UUIDv5(batchId, position)` con el vector de referencia | `domain/batch_row.py`, vector intacto | Cumple |
| T4.2 | `BATCHREF#` exclusivo con `ADMISSION#` y `BATCH#/HEADER` pendiente | `admission_state.py` `reserve` / `_reserve_header` | Cumple |
| T4.2 | Transporte y referencia del anchor coherentes | `admission_service.py:170-174` | Cumple (mutación 3) |
| T4.3 | Relectura del propietario antes de `decision.json`; `202` solo tras `COMMITTED` | `admission_service.py:259-281` | Cumple (mutación 1) |
| T4.3 | Activación con `IDEM#` + `IMPORT` en `BATCH#`, sin feed | `admission_state.py:245-252`, `document_effects.py:121-142`; `test_batch_route_confirms_one_import_without_advancing_feed` | Cumple |
| T4.3 | Abandono y perdedor sin efectos | `admission_state.py` `abandon`; `test_batch_loser_replays_winner_without_activating_own_anchor` | Cumple |
| T4.4 | URL prefirmada con `If-None-Match`, 300 s, clave por propietario | `batch_uploads.py`, `s3_upload_url_signer.py` | Cumple |
| T4.4 | Logs sin URL ni contenido | `batch_uploads.py` (solo `error_type`) | Cumple |
| T4.5 | Lectura de JSON Lines en flujo, validada antes de `COMMITTED` | `s3_object_store.py:146-157`, `manifest_admission.py:40-45` | Cumple; sin límite de longitud de línea (H2) |
| T4.5 | Copia a `manifests/` antes del paso 1, `VersionId` fijado y verificado | `admission_service.py:193-194`, `s3_object_store.py:159-177` | Cumple (mutaciones 11 y 12) |
| T4.5 | Replay entre formatos | `test_batch_hash_is_ordered_and_independent_of_source` | Cumple |
| T4.6 | GOVERNANCE por versión, 24 h iniciales, ampliación antes del paso 3, `cierre + 90` | `manifest_admission.py` | Cumple el plan, pero el diseño de borrado es defectuoso (H1) |

## Invariantes verificados (AGENTS.md §5)

1, 2, 7, 10, 11 y 13: frontera única, exclusividad, aislamiento por emisor y ambiente, idempotencia, recuperación e intercalaciones con `FaultInjector`. Todos tienen pruebas que detectan su ruptura (mutaciones 1–3, 5, 7–16).

La mutación 6 muestra una condición redundante sin prueba propia. No rompe el invariante, porque la reserva y la decisión ya impiden activar un lote abandonado (deuda D1).

## Decisión de arquitectura · riesgo residual de T4.6

**¿Es reproducible?** Sí. La API relee la decisión, la encuentra vacía y no hay ningún punto de inyección antes de `set_tags(anchored=true)`. En ese hueco el reconciliador escribe `ABANDONED`, pone `anchored=false` y libera la reserva. Después la API etiqueta `anchored=true` y se cae antes de volver a leer la decisión. Se reproduce de forma determinista interceptando esa relectura.

**¿Vulnera la arquitectura?** Sí, y el problema es más amplio que la carrera.
- §7.5 fija la retención del manifiesto como "el mayor entre cierre + 90 días y la retención de su anchor". Eso implica un **límite superior de conservación**, y los manifiestos contienen datos personales de compradores.
- Con el diseño actual, el ciclo de vida solo borra objetos con `anchored=false` (T4.12). Así:
  - **ningún manifiesto confirmado (`anchored=true`) se borra nunca**, aunque no haya carrera;
  - la carrera deja además un manifiesto abandonado para siempre.
- La ampliación a 35 días antes del paso 3 tampoco cubre la retención del anchor que exige §7.5: `admissions/` se conserva 90 días después de su estado final. Ese dato venía de mi respuesta 3; esta decisión lo corrige.

**¿Bloquea #96?** Sí, en H1. No hay confirmación indebida ni pérdida de evidencia fiscal, pero el diseño de borrado no cumple §7.5 y conserva datos personales sin límite.

**Decisión: Object Lock es la única condición de borrado. Las etiquetas dejan de existir.**
1. **Ciclo de vida de `manifests/` en T4.12, sin filtro por etiqueta:**
   - la versión actual expira 1 día después de su creación;
   - las versiones no actuales expiran 1 día después de dejar de ser actuales.

   Object Lock impide borrar una versión antes de su `retain-until`. El ciclo de vida la elimina en su siguiente pasada después de esa fecha. La lectura siempre se hace por `VersionId`, así que un marcador de borrado no afecta al importador.
2. **La copia** queda con GOVERNANCE y `retain-until = copia + 24 h`, sin etiquetas.
3. **Antes del paso 3**, la retención se amplía a `max(actual, ahora + 90 días)`, la retención del anchor según §7.5. Si falla, la respuesta es `503` y no hay `COMMITTED`. Desaparecen `set_tags`, la relectura previa al etiquetado y la compensación.
4. **Al cierre**, la retención pasa a `max(actual, cierre + 90 días)` (T4.8).
5. **Lotes abiertos más de 80 días después del `COMMITTED`:** el reconciliador amplía la retención otros 90 días con una entrada de vencimiento en `BATCH#/HEADER`, reutilizando `GSI_DUE` (T4.8 y T4.12, sin índice nuevo).
6. **El abandono** ya no toca el manifiesto. Un manifiesto protegido y después abandonado se conserva como máximo 90 días.

**Recuperación garantizada:** todo manifiesto tiene un `retain-until` finito y una regla de ciclo de vida que lo alcanza. La carrera ya no puede dejar un objeto sin fin.

**Prueba determinista:** `test_manifest_abandoned_after_protection_expires_with_its_retention`, en `tests/unit/test_manifest_retention.py`.
- `FaultInjector` en `AFTER_MANIFEST_PROTECTION`: reconcilia con el reloj en +16 min, deja `ABANDONED` y lanza `InjectedFault`.
- Asserts:
  - la decisión es `ABANDONED`;
  - la retención es `protección + 90 días`;
  - `objects.expire(key, at=retain_until - 1 s)` lanza `PreconditionFailed`;
  - `objects.expire(key, at=retain_until)` borra la versión.
- Además, `test_committed_manifest_expires_after_its_retention` hace lo mismo con un lote confirmado, sin cierre.

**Permisos, costo y operación:**
- **Permisos:** se retiran `s3:PutObjectTagging` y `s3:GetObjectTagging` de la API y del reconciliador sobre `manifests/*`. Se conservan `s3:PutObjectRetention` y `s3:GetObjectRetention`, y la denegación de `s3:BypassGovernanceRetention`.
- **Costo:** una regla de ciclo de vida más, sin costo fijo, sin NAT y sin GSIs. Por incidente, el peor caso es un manifiesto de 256 MiB durante 90 días, unos USD 0,02.
- **Operación:** los manifiestos vencidos desaparecen solos. No se pueden borrar antes de tiempo: eso exige `BypassGovernanceRetention`, que está denegado.

**¿Ahora o en T4.12?** El código (pasos 2, 3 y 6) se corrige **ahora, en #96**. La regla de ciclo de vida y los permisos son obligatorios en T4.12, y la renovación de lotes abiertos (paso 5) en T4.8.

## Hallazgos

| # | Severidad | PR | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|---|
| H1 | **Mayor** | #96 | `application/admission/manifest_admission.py:28,59-79`; `adapters/s3/s3_object_store.py:159-177`; `admission_reconciler.py:57-58`; `docs/IMPLEMENTATION_PLAN.md` T4.6 y T4.12 | El borrado depende de etiquetas. Los manifiestos confirmados nunca se borran y la carrera residual deja manifiestos abandonados sin fin. La ampliación de 35 días es menor que la retención del anchor de §7.5. | Aplicar la decisión anterior:<ul><li>`ANCHOR_WINDOW = timedelta(days=90)`;</li><li>`copy_manifest` sin `Tagging` ni `TaggingDirective`;</li><li>`protect` solo amplía la retención;</li><li>quitar `abandon`, `set_tags(missing_ok)`, `BEFORE_MANIFEST_TAG` y las pruebas de etiquetas que ya no aplican;</li><li>en el plan, actualizar T4.6 (90 días, sin etiquetas) y T4.12 (ciclo de vida sin filtro y permisos sin etiquetado), y añadir el paso 5 a T4.8.</li></ul> | Las dos pruebas de la decisión. Además, mutaciones: `ANCHOR_WINDOW` en 35 días; omitir la ampliación antes del paso 3. |
| H2 | Menor | #95 | `adapters/s3/s3_object_store.py:146-157`; `batch_envelope.py` | La longitud de una línea del manifiesto no tiene límite. Una sola línea de 256 MiB se carga entera en memoria de la API. | `MANIFEST_MAX_LINE_BYTES = 1 MiB` en `batch_envelope.py`. `lines()` lee cada línea con un límite de `MANIFEST_MAX_LINE_BYTES + 1` y, si lo supera, lanza `ValueError` (400) antes del anchor. | `test_manifest_line_over_limit_is_rejected_before_anchor` y la mutación que quita el límite. |
| H3 | Menor | #94 | `application/admission/admission_service.py:273` | La guarda que impide confirmar un lote después de `dueAt` no tiene prueba (mutación 4). | Sin cambio de código. | `test_batch_commit_after_due_is_rejected`: protección hecha, reloj en `dueAt + 1 ms` antes del paso 3 → 409 `ADMISSION_IN_PROGRESS`, sin `decision.json`. |
| H4 | Menor | #91 | `tests/acceptance/test_batch_contract.py:76` | Solo se prueba que 501 filas se rechazan; aceptar 500 no tiene prueba (mutación 0). | Sin cambio de código. | Caso parametrizado: 500 filas → `202`. |
| H5 | Menor | #96 (documentación) | `docs/IMPLEMENTATION_PLAN.md` T4.16; respuesta 6 de `stage-4-plan.md` | Un lote por manifiesto no suma "+1 PUT", sino **+2 PUT** (la carga del cliente en staging, que paga Codelabs, y `CopyObject`) y **2 `PutObjectRetention`** (paso 3 y cierre), más `HeadObject`, `GetObject` y `GetObjectRetention`. El costo es constante por lote y no depende de N. | Corregir T4.16: "+2 PUT y 2 operaciones de retención por lote con manifiesto; lecturas aparte". | Conteo por configuración en T4.16. |

### Deuda preexistente, que no bloquea

| # | Origen | Observación | Seguimiento |
|---|---|---|---|
| D1 | Etapa 2, condición conservada en T4.3 | La condición `ADMISSION#.state = PENDING` de la activación es redundante con la reserva y la decisión, y no tiene prueba propia (mutación 6). | Cuando se toque la activación: `test_activation_requires_pending_admission_record`, con la reserva intacta y `ADMISSION#` en `ABANDONED` → sin activación. |
| D2 | Todo el bloque | `admission_service.py` (398 líneas) y `admission_state.py` (476) superan las 300 líneas. Se ampliaron archivos que ya existían, como permite el estándar. | Valorar extraer la parte de lotes cuando 4b añada más estados. |
| D3 | T4.3 | `BATCH#/HEADER` reutiliza el atributo `fiscalStatus` para el estado del lote. Funciona con la lectura genérica, pero el nombre no es exacto. | Opcional; no bloquea. |

### Calidad

- **Capas:** `application` solo usa puertos y S3 queda en el adaptador. Los errores son estables (`ValueError` → 400, `ObjectUnavailable` → 503).
- **Sin componentes paralelos:** se reutilizan la puerta por familia, la canonicalización individual (con `defer_policy`), el journal, el activador, el reconciliador, `GSI_DUE` y el limitador.
- **Admisión individual intacta:** la suite completa pasa sin cambios en sus pruebas.
- **Memoria:** el digest se calcula en flujo y solo se acumulan los `externalId` del lote (≤ 10.000), salvo por H2.
- **Seguridad multiempresa:** la clave de staging se deriva del ámbito del llamador y `_pinned` exige la clave destino del emisor y del documento.

## Pendientes legítimos (no son hallazgos)

- **T4.7:** `OutboxIntent` hoy solo acepta intenciones bajo `DOC#` (`outbox_intent.py`). La intención `IMPORT` vive en `BATCH#<batchId>`, así que T4.7 debe aceptar esa partición y enrutar `IMPORT`.
  - Hasta entonces un lote confirmado no se importa. La ruta no está expuesta en `infra/pilot_api.py`.
  - **No desplegar 4a sin 4b.**
- **T4.8:** ampliación al cierre y renovación de lotes abiertos (H1, paso 5).
- **T4.12:**
  - ciclo de vida de `manifests/` sin filtro;
  - permisos sin etiquetado;
  - alarma de tamaño del bucket de staging: la URL prefirmada no limita el tamaño de la carga, que se valida al admitir y caduca a los 7 días.
- **4c (T4.17, P-15):** medir la latencia de admitir un manifiesto de 10.000 filas en la API frente al timeout de API Gateway. Si no cabe, se revisa la validación síncrona.
- **Etapa 5:** P-02 (d)(e) y P-09 con PITR.

## Orden de fusión y conflictos

1. **Sin esperar la corrección:** #91 → #92 → #93 → #94 → #95.
   - Tienen hallazgos menores de pruebas o robustez que se corrigen en #96 sin riesgo para la admisión.
   - Usar **merge commit**, sin squash ni rebase, para conservar los SHAs apilados.
   - Comprobar Quality en `dev` después de cada merge.
2. **Correcciones:** Codex aplica H1 a H5 en la rama de #96, rebasada sobre `dev` con #91–#95 ya fusionados.
   - Si hay conflicto en `manifest_admission.py` o en las pruebas de retención, gana la versión sin etiquetas de H1.
3. **Segunda revisión** de Claude, solo de H1 a H5. Después se fusiona #96.

## Condiciones para cerrar 4a

- #91–#95 fusionados y Quality en verde en `dev`.
- #96 con H1–H5 corregidos, sus pruebas y las mutaciones nuevas detectadas (las de H1 y H2, más las 0 y 4 de esta revisión), segunda revisión aprobada y fusión con Quality en verde.
- Este dictamen y su segunda revisión registrados en `dev`.
- Issues #85–#90 cerrados con referencia a su PR.

## Inicio de T4.7

**Autorizado** en cuanto #95 esté en `dev`, en paralelo con la corrección de #96. Condiciones:
- T4.7 no depende de etiquetas del manifiesto;
- lee siempre por `VersionId`;
- incluye el enrutamiento de `IMPORT` desde `BATCH#`.

---

# Segunda revisión · H1–H5

**Dictamen:** Aprobado. Bloque 4a cerrado en código.
**Commit revisado:** `ae0d356`. PR #96 ya estaba fusionado en `dev` como `da8c394` al iniciar esta revisión; su árbol es idéntico a `ae0d356`, por lo que el dictamen ratifica la fusión.
**Alcance:** solo H1–H5 y sus efectos colaterales, según CLAUDE.md §6.

## Verificación ejecutada

En un worktree limpio sobre `da8c394`, eliminado al terminar:

| Comprobación | Resultado |
|---|---|
| `ruff check .` | All checks passed |
| `ruff format --check .` | 680 archivos formateados |
| `mypy --strict src infra simulators tests` | Sin errores en 565 archivos |
| `pytest -m "not integration"` | 986 aprobadas, 30 deseleccionadas |
| `fab guard --target origin/dev` | Sin hallazgos. Solo el aviso de HEAD separado sin tarjeta de decisión, propio del worktree de revisión |

Coincide con `docs/reports/T4.6.md`. El reporte es veraz.

### Mutaciones propias

Una copia por mutación, sin `__pycache__`, con `PYTHONPATH` a la copia y control previo sin cambios (986 aprobadas).

| Mutación | Resultado | Prueba que la detecta |
|---|---|---|
| `ANCHOR_WINDOW` en 35 días | Detectada | `test_protection_failure_blocks_commit_then_inline_retry_protects_original_version` (el reporte nombra además las dos de expiración) |
| Omitir la ampliación antes del paso 3 | Detectada | la misma |
| Quitar la comprobación de longitud de línea | Detectada | `test_manifest_line_over_limit_is_rejected_before_anchor` y `test_manifest_stream_limits_bytes_before_decoding_or_reading_the_whole_line` |
| `readline(-1)`, lectura sin límite | Detectada | `test_manifest_stream_limits_bytes_before_decoding_or_reading_the_whole_line` |
| `readline(límite)` en vez de `límite + 1` | Detectada | la misma |
| `INLINE_MAX_ROWS = 499` | Detectada | `test_batch_inline_row_limit[500-202]` |
| Quitar `epoch_ms(now) > deadline` | Detectada | `test_batch_commit_after_due_is_rejected` |
| Copia con retención de 90 días en vez de 24 h | Detectada | `test_post_batch_interrupted_copy_leaves_only_short_lived_orphan[admission.after_manifest_copy]` |

8 de 8 detectadas. Las dos supervivientes de la primera revisión atribuibles a 4a (499 filas y guarda de vencimiento) quedan cubiertas; la tercera era D1, deuda preexistente.

## Verificación de hallazgos

| # | Estado | Evidencia |
|---|---|---|
| H1 | Corregido | `manifest_admission.py`: `ANCHOR_WINDOW = 90 días`; `protect` solo amplía la retención y responde 503 ante `ObjectUnavailable` o `PreconditionFailed`. Sin `abandon`, `BEFORE_MANIFEST_TAG` ni la segunda lectura de decisión. `copy_manifest` sin `Tagging` ni `TaggingDirective`. El reconciliador ya no toca el manifiesto. `set_tags` pierde `missing_ok` y se conserva para el anchor de `admissions/` y la entrega, que lo siguen usando. Las dos pruebas pedidas existen y prueban la expiración un segundo antes (rechazada) y al vencer (permitida) |
| H2 | Corregido | `manifest_lines.py` lee con `readline(1 MiB + 1)` y rechaza antes de decodificar. El adaptador S3 y el fake comparten el lector. La prueba del adaptador usa un `StreamingBody` real con contenido multibyte y comprueba que no se lee la línea completa. La de admisión comprueba 400 sin objetos en `admissions/` ni en `manifests/` |
| H3 | Corregido | `test_batch_commit_after_due_is_rejected`: protección hecha, reloj en vencimiento + 1 ms → 409 `ADMISSION_IN_PROGRESS` sin `decision.json` |
| H4 | Corregido | `test_batch_inline_row_limit` parametrizada: 500 → 202 y 501 → 400 por la ruta HTTP |
| H5 | Corregido | T4.16: +2 PUT y 2 operaciones de retención por lote con manifiesto, con lecturas y renovaciones aparte. T4.5, T4.6, T4.8 y T4.12 del plan y `TRACEABILITY.md` actualizados según la decisión de arquitectura |

**Efectos colaterales revisados.**
- Retirar `abandon` del reconciliador no cambia la liberación de la reserva ni el `decision.json` ABANDONED. Las pruebas de abandono y reconciliación tardía siguen en verde.
- La importación `application → adapters` de `manifest_lines` sigue el precedente existente de `evidence_buckets.py` y `scoped_xml_signer.py`. No invierte la dirección hexagonal.
- `infra/` todavía no concede ningún permiso sobre `manifests/*`; llega con T4.12. Los permisos de etiquetado existentes son de `admissions/*` y de etapa 2.

**Observación, no hallazgo.** El límite de 1 MiB cuenta el salto de línea, como declara el reporte. Debe constar así cuando se publique el contrato de integración del manifiesto.

## Riesgo residual de retención

Queda acotado como decidió la primera revisión.
- Ningún manifiesto puede borrarse antes de su `retain-until`.
- Ninguno queda conservado más de 90 días después de su última ampliación, porque la regla de ciclo de vida no depende de etiquetas.
- Peor caso, abandono tras la protección: 90 días de conservación, sin efecto en invariantes y con costo despreciable.

Dependencias, que no son hallazgos de 4a:
- **T4.8** conecta `extend_closed_manifest` (cierre + 90 días) y la renovación de lotes abiertos más de 80 días con `GSI_DUE`.
- **T4.12** crea el ciclo de vida sin filtro de `manifests/`, sin permisos de etiquetado y con la denegación de `BypassGovernanceRetention`.

Hasta entonces se mantiene la regla: **no desplegar 4a sin 4b**.

## T4.4 incorporada mediante #95

Confirmado.
- Los commits `8321921` y `8c1abd7`, equivalentes reescritos de #93, son ancestros de `dev`.
- De los 23 archivos que tocaba #93 (`5e36748` frente a `1ef2488`), 16 son idénticos en `dev`.
- En los otros 7, todas las líneas añadidas por #93 están presentes en `dev`. La única excepción es la fila T4.1 de `TRACEABILITY.md`, sustituida por H4 al añadir `test_batch_inline_row_limit`.
- `tests/unit/test_batch_uploads.py`, `s3_upload_url_signer.py` y `batch_uploads.py` son idénticos.

Cerrar #93 como redundante fue correcto.

## Respuestas

1. **¿Autorizo fusionar #96?** Sí. Ya está fusionado (`da8c394`). Ratifico la fusión: el árbol fusionado es el revisado.
2. **¿Queda cerrado el bloque 4a?** Sí, en código. Para cerrarlo administrativamente faltan dos cosas:
   - registrar en `dev` esta versión del dictamen, en un commit de solo documentación;
   - cerrar el issue #90 enlazando este archivo.

   La deuda D1–D3 sigue registrada y no bloquea.
3. **¿Algún impedimento arquitectónico para 4b?** No. Se mantienen las condiciones ya fijadas:
   - T4.7 enruta `IMPORT` desde `BATCH#`, lee por `VersionId` y no depende de etiquetas;
   - T4.8 amplía la retención al cierre y renueva lotes abiertos;
   - T4.12 aplica el ciclo de vida sin filtro y los permisos de la decisión.
4. **¿Qué correcciones adicionales son estrictamente necesarias?** Ninguna de código. Solo el registro de este dictamen y el cierre de #90.

## Para Francisco

- Nada que desplegar: el despliegue a `dev` espera el cierre de 4b (importación, cierre y ciclo de vida).
- PR #98 (`feat/issue-97-ride-layout`) no pertenece al bloque 4a y no fue revisado aquí.
- La rama de T4.7 (`feat/issue-99-batch-importer`) parte de `b7071f1`, anterior a #96, y su trabajo en curso modifica `manifest_admission.py`. Debe actualizarse sobre `dev` (`da8c394`) antes de su PR. Ante un conflicto, se conserva la versión sin etiquetas y sin `abandon`.
