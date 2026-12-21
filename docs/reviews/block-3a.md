# Revisión conjunta del bloque 3a · T3.2, T3.3 y T3.4

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

**Dictamen:** Cambios requeridos.

| PR | Entrega | Commit revisado | Dictamen |
|---|---|---|---|
| #49 | T3.2 · reglas de notas de crédito y RUC del proveedor | `046c87a` | Cambios menores |
| #50 | T3.4 · aislamiento de generaciones y matriz P-09 | `f420c3c` | Cambios requeridos |
| #51 | T3.3 · reentregas y expediente de anulación | `dfc276b` | Cambios requeridos |
| #52 | T3.2 · corrección con turno con permiso | `116f4a6` | Cambios requeridos |

El diseño de los cuatro PRs sigue la arquitectura, la decisión 2.A y el [criterio normativo de T3.2](T3.2-sri-criteria.md). La clasificación de códigos de #52 coincide fila por fila con la matriz de la sección 4 del criterio. Los cambios requeridos son tres defectos de comportamiento y dos pruebas que faltan para proteger invariantes.

## Verificación ejecutada

Cada rama se extrajo con `git archive` en un árbol aislado.

| PR | Ruff | Formato | mypy (`src infra simulators tests`) | pytest `-m "not integration"` |
|---|---|---|---|---|
| #49 | OK | 584 archivos | OK, 499 | 716 passed, 26 deselected |
| #50 | OK | 582 archivos | OK, 498 | 714 passed, 26 deselected |
| #51 | OK | 590 archivos | OK, 506 | 719 passed, 26 deselected |
| #52 | OK | 597 archivos | OK, 512 | 727 passed, 26 deselected |

Las cifras coinciden con los reportes.

**Combinación.** `git merge-tree` sobre `dev` (`46c5c81`) combina #49, #50 y #51 sin conflictos. Al agregar #52 hay conflictos en 11 archivos: `TRACEABILITY.md`, `reports/T3.2.md`, `pilot_api.py`, `scoped_xml_signer.py`, `admission_error.py`, `admission_state.py`, `due_reconciler.py`, `composition/reconcile.py`, `invoice_handler.py`, `m2m_handler.py` y `m2m_route.py`. #52 trae copias idénticas de `credit_invoice_snapshot.py`, `credit_release.py` y `credit_tax_bases.py`, tomadas del commit `046c87a` de #49, pero no sus cambios en `credit_note_limit.py` ni en `credit_note_reference.py`.

**Mutaciones.** Se ejecutaron con `PYTHONPATH` apuntando al árbol mutado y sin `__pycache__`. Una mutación de control (lanzar un error en `ReleaseSeriesTurn.prepare`) hace fallar la suite.

| PR | Mutación | Resultado |
|---|---|---|
| #49 | No liberar la nota en `CONFLICT` (`series_turns.py`) | Detectada por `test_credit_note_conflict_releases_its_reserved_amount_once` |
| #49 | Quitar el rechazo a consumidor final | Detectada |
| #49 | Quitar el límite por tarifa de `reserve` | Detectada por la prueba de concurrencia por tarifa |
| #49 | No validar el RUC del proveedor | Detectada |
| #50 | Desactivar `generation_can_process` en firmante, despacho y autorización | **Sobrevive: 714 passed** (hallazgo 4) |
| #50 | Prueba P-06 sin la comprobación de generación | **Sobrevive** (hallazgo 4) |
| #52 | Aceptar el claim de otro documento | Detectada |
| #52 | Liberar el permiso como turno ordinario | Detectada por cuatro pruebas |
| #52 | Firmar una corrección sin `grantedSigningRevision` | **Sobrevive: 727 passed** (hallazgo 3) |
| #52 | Tomar el permiso con el contador ocupado | Sobrevive. La condición `idle_condition` de la transacción lo impide de todos modos (hallazgo 9) |

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 1 | Mayor | #51 `src/invoicing/application/document_actions/action_transaction.py:271` | Registrar `CONFIRMED` sobre una nota de crédito (familia 04) solo cambia su estado y envía el aviso. El monto reservado en la factura de origen nunca se libera. Después de anular una nota, la factura pierde ese saldo para siempre y tampoco puede anularse, porque `_cancellation_credit_condition` exige `reservedCreditCents = 0`. | Rebasar #51 sobre `dev` con #49 fusionado. En `_effects`, cuando `state.outcome` es `CONFIRMED` y la serie del documento es `DocumentFamily.CREDIT_NOTE`, agregar `release_credit(<HEADER de la nota leído con lectura fuerte>, state.target)` a la misma transacción que registra el resultado. Usar la función de `credit_release.py`; no escribir otra. La condición `CANCELLATION_STATE = REQUESTED` del parche de resultado garantiza una sola liberación. | `test_confirmed_credit_note_cancellation_releases_the_invoice_balance_once`. Factura de 1,15 con una nota de 1,15 autorizada. Se registra la anulación `CONFIRMED` de la nota. La factura queda con `reservedCreditCents = 0` y `reservedVatBaseCents#…` en 0. Repetir el resultado no decrementa otra vez. Después, la anulación de la factura devuelve 202. |
| 2 | Mayor | #52 `src/invoicing/application/admission/correction_reservation.py:109-118` | La activación de una factura corregida asigna la foto nueva (`credit_invoice_snapshot`), pero no elimina los atributos `invoiceVatBaseCents#<tarifa>` ni `reservedVatBaseCents#<tarifa>` de la revisión anterior. Supongamos que la corrección de un NAT 52 quita una tarifa, por ejemplo una línea mal gravada al 15 % que pasa al 0 %. La base vieja del 15 % sigue en el `HEADER`, y una nota posterior al 15 % pasa el control N2 contra una base que la factura autorizada ya no tiene. Esto viola el numeral 5 de la circular 24-00000002. | En `_activate_header`, agregar a `remove` cada atributo del `HEADER` actual que empiece por `INVOICE_VAT_BASE` o `RESERVED_VAT_BASE` y que no esté en `updates`. Una factura en `RETURNED` o `NOT_AUTHORIZED` no puede tener notas reservadas, porque la reserva exige `AUTHORIZED`, así que retirar esas claves no pierde saldo. | `test_invoice_correction_replaces_the_vat_bases_of_the_previous_revision`. Revisión 1 con una línea al 15 % y NAT 52. La corrección deja solo una línea al 0 % y la revisión 2 se autoriza. Una nota al 15 % devuelve 422 `MODIFIED_DOCUMENT_TAX_RATE_MISMATCH` y una nota al 0 % dentro de la base devuelve 202. |
| 3 | Mayor | #52 `src/invoicing/adapters/signing/scoped_xml_signer.py:85` | La enmienda del Anexo 01 dice: "Solo el dueño del turno concedido por un permiso vigente puede firmarla". Ninguna prueba lo demuestra: con la condición `grantedSigningRevision == request.revision` reemplazada por `True`, pasan las 727 pruebas. El firmante es la frontera que impide que un worker defectuoso firme una revisión sin turno. | No cambia el código. Agregar la prueba. | `test_signer_rejects_a_correction_revision_before_its_grant_is_held`. Tras `_correct`, con el permiso en `PENDING` y el `HEADER` en revisión 2 `RETURNED` sin `grantedSigningRevision`, `rig.signer.sign` de la revisión 2 lanza `SigningError(SIGNING_SCOPE_MISMATCH)`. Después de tomar el turno con permiso, la misma solicitud firma. La mutación anterior debe hacer fallar esta prueba. |
| 4 | Mayor | #50 `scoped_xml_signer.py:89`, `application/dispatch/dispatch_state.py:51`, `application/authorization/authorization_state.py:39` | Ninguna prueba ejercita las tres comprobaciones nuevas: desactivadas las tres, pasan las 714 pruebas. `test_certification_bulk_intent_stays_in_certification_after_promotion` también pasa sin ellas, porque el ambiente fijado al admitir (`SeriesDocument.read`) ya aísla el trabajo de certificación. La unitaria solo cubre la función. Lo que la comprobación agrega sobre el ambiente es frenar el trabajo de producción de una generación anterior (§1.1), y ese caso no tiene prueba. | Mantener el código. Agregar la prueba y conservar la de P-06 como evidencia del aislamiento por ambiente. | `test_previous_generation_production_work_cannot_sign_dispatch_or_authorize`, parametrizada por etapa (firma, despacho, autorización). Un documento de producción se admite con la generación N, se retiene en la etapa y el perfil de producción pasa a N+1. El firmante lanza `SIGNING_SCOPE_MISMATCH`. El worker de despacho devuelve `IGNORED` sin llamar al receptor. El poller devuelve `IGNORED` sin consultar autorización. Desactivar la comprobación de cualquiera de los tres sitios debe hacer fallar su caso. |
| 5 | Menor | #50 `src/invoicing/application/fiscal_generation.py` y sus tres llamadas | El trabajo de una generación anterior se descarta en silencio, sin métrica ni estado. §1.1 dice que ese trabajo "solo se procesa en `CERTIFICATION` o se cancela", y un turno retenido de esa forma no daría ninguna señal. Hoy no se alcanza, porque ningún código incrementa `activationGeneration`, pero la promoción lo hará. | En cada llamada que devuelva `False`, emitir `StaleGenerationWork` con el observador existente. En `docs/reports/T3.4.md`, dejar registrado que el procedimiento de promoción (doble aprobación, todavía no implementado) debe drenar o cancelar el trabajo de producción en curso antes de incrementar la generación. | Extender la prueba del hallazgo 4: cada etapa incrementa `StaleGenerationWork` una vez. |
| 6 | Menor | #51 `action_transaction.py:166` | Si la factura ya tiene un expediente de anulación, la API responde `DOCUMENT_HAS_CREDIT_NOTES`, que describe otra causa. | Crear `CANCELLATION_ALREADY_RECORDED` (422) en `action_transaction.py`, mapearlo en `document_action_handler.py` y usarlo en la línea 166. La 177 conserva `DOCUMENT_HAS_CREDIT_NOTES`. | Caso nuevo en `test_document_actions.py`: un segundo `cancellationRef` sobre la misma factura devuelve 422 `CANCELLATION_ALREADY_RECORDED`. |
| 7 | Menor | #51 `action_transaction.py` (337 líneas) | El archivo supera el umbral de unas 300 líneas y mezcla transacciones con reglas tributarias de anulación. | Mover `_check_cancellation_source`, `_cancellation_credit_condition`, `_require_expirable`, `_weekday_deadline` y `_nominal_deadline`, con sus constantes, a `document_actions/cancellation_rules.py`. | No cambia el comportamiento. La suite completa pasa. |
| 8 | Menor | #52 `src/invoicing/application/admission/close_rejected_case.py:48` | §7 la define como "operación administrativa auditada", pero la fila `CLOSE#rev-<n>` no registra quién la ejecutó. Una invocación directa de Lambda no queda en los eventos de gestión de CloudTrail. | Exigir `operatorRef` en el evento de `composition/close_rejected_case.py`, con el mismo patrón de `EVIDENCE_REFERENCE` (sin datos personales). Guardarlo en la fila de auditoría. | Extender `test_closing_a_case_without_correction_releases_the_credit_note_reservation_once`: la fila guarda `operatorRef`, y un evento sin ese campo lanza `ValueError`. |
| 9 | Menor | #52 `tests/acceptance/test_granted_series_turn.py` | Falta el orden inverso de la exclusión mutua: el número ordinario tiene el turno y luego llega el permiso. Hoy lo protege la condición de la transacción, pero ninguna prueba lo fija. | Agregar el caso. | `test_granted_turn_waits_while_the_next_number_holds_the_turn`. El 1043 toma el turno. `prepare` del permiso del 1042 no devuelve operaciones y programa un reintento. El permiso sigue en `PENDING`. |
| 10 | Menor | #50 `docs/reports/T3.4.md:11-12` | En la matriz P-09, la fila de corrección dice "Pendiente de T3.2", aunque #52 la cubre. La celda de reentrega con contenido distinto queda como pendiente, pero ese caso no puede ocurrir: el cuerpo solo admite `deliveryRequestId` (`action_request.py`, `set(payload) != {reference_field}`). | Al rebasar #52 (el último en fusionarse), completar la fila de corrección con los nombres de sus pruebas. Cambiar la celda de reentrega a "No aplica: el cuerpo solo contiene `deliveryRequestId`". | No aplica. |
| 11 | Menor | #49 `docs/reviews/T3.2-sri-criteria.md` y `docs/reports/T3.2.md` | La copia versionada del criterio no tiene la decisión de Francisco sobre los trámites legales. El reporte no declara sus desviaciones del prompt en N5: no abrió un issue propio, mantuvo `providerRuc` en el perfil y no implementó el nombre reservado ni el límite de 14 campos. Las tres decisiones son correctas: §7.1 fija `providerRuc` en `PROFILE#<env>`, y la API todavía no acepta campos adicionales del cliente. | Reemplazar la copia por la versión actual del checkout principal. En el reporte, sección N5, declarar las tres desviaciones con su razón. Agregar que el nombre reservado `RUC Proveedor` y el máximo de 14 campos del cliente se aplicarán cuando la API acepte campos adicionales. | No aplica. |

## Respuestas a las preguntas de los reportes

**#49. ¿Se aprueba el 503 para facturas históricas sin base por tarifa?** Sí. En producción no hay facturas emitidas antes de este cambio. En `dev`, el 503 solo afecta a facturas sintéticas anteriores a #49, así que no hace falta reconstruir las bases desde el diario. Antes de la salida a producción se confirma que ningún `HEADER` de producción carece de `vatBasesRecorded`.

**#50. ¿Se aprueba la prueba con una intención bulk retenida como evidencia local, para repetirla sobre un lote importado en la etapa 4?** Sí, con el hallazgo 4. Esa prueba acredita el aislamiento por ambiente. El aislamiento por generación necesita su propia prueba.

**#51, pregunta 1. ¿Se aprueba registrar el resultado del portal por la misma ruta, con identidad de negocio propia y la constancia del emisor como evidencia?** Sí. La Res. 25-00000014, art. 2, deja la anulación exclusivamente en el portal del SRI. La plataforma solo lleva el expediente, y `CANCELRESULT#` le da replay y conflicto propios.

**#51, pregunta 2. ¿Se aprueba que `EXPIRED` requiera evidencia del portal y que el conteo de lunes a viernes solo descarte resultados prematuros?** Sí. Los feriados no se pueden calcular localmente, así que el portal es la fuente.

**#52, pregunta 1. ¿Se aprueba identificar el cierre por la referencia de evidencia y dejarlo solo por invocación administrativa?** Sí, con el hallazgo 8.

**#52, pregunta 2. ¿Se aprueban el aviso a las 22 horas y la incidencia a las 24, sin bloquear la rectificación?** Sí. El plazo del art. 9 de la Res. 233 corre desde el primer rechazo y la norma no prohíbe rectificar después. Bloquear empeoraría el incumplimiento.

**#52, pregunta 3. ¿Se confirma que las notas corregidas conservan las bases por tarifa y la reserva entre revisiones?** Sí. Si una nota necesita cambiar su importe, se cierra el expediente, lo que libera la reserva una vez, y se emite una nota nueva.

## Orden de fusión y resolución de conflictos

1. **#49:** aplicar el hallazgo 11 y fusionar primero.
2. **#50:** aplicar los hallazgos 4 y 5 y fusionar.
3. **#51:** rebasar sobre `dev`, aplicar los hallazgos 1, 6 y 7 y fusionar.
4. **#52:** rebasar al final sobre `dev` y aplicar los hallazgos 2, 3, 8, 9 y 10. Reglas para resolver los conflictos:
   - Eliminar sus copias de `credit_invoice_snapshot.py`, `credit_release.py` y `credit_tax_bases.py`, que ya llegan idénticas con #49.
   - En `admission_state.py`, conservar la foto y las bases de #49 junto con la corrección de #52.
   - En `scoped_xml_signer.py`, conservar `generation_can_process` de #50 y la condición de permiso de #52. La comprobación de generación también rige para la firma de una corrección.
   - En `pilot_api.py`, `m2m_route.py`, `m2m_handler.py`, `invoice_handler.py`, `admission_error.py`, `due_reconciler.py` y `composition/reconcile.py`, unir las rutas, los códigos y los reconciliadores de #51 y #52 sin perder ninguno.
   - En `TRACEABILITY.md` y `docs/reports/T3.2.md`, conservar las filas y secciones de ambos.

Cada PR corre la suite completa antes de fusionarse. La segunda revisión se hará sobre los cuatro commits finales y repetirá la tabla de mutaciones, más una por cada hallazgo corregido.

## Propuestas de cambio de arquitectura

Ninguna. La enmienda de #52 a ADR 014, §7.2 y el Anexo 01 es la decisión 2.A ya aprobada por Francisco.

## Para Francisco

- No hay nada que desplegar todavía. `creditNoteEnabled` y `correctionEnabled` siguen en `false`.
- Fusiona solo en el orden de arriba y después de la segunda revisión.
- Siguen pendientes las pruebas 5 y 7 del criterio en `celcer` con tu certificado (NAT 52 corregido y el 1042 después del 1044). Te doy los pasos cuando #52 esté aprobado.
- Siguen abiertos O3 (audiencia del segundo cliente), que se cierra antes del próximo despliegue en `dev`, y #38 (demora del despacho `SIGNED`), que se cierra antes de la aceptación de la etapa 3 en `dev`. Ver «Condiciones del despliegue en dev».

## Segunda revisión · #49 y #50

| PR | Commit revisado | Hallazgos verificados | Dictamen |
|---|---|---|---|
| #49 | `23e6843` | 11 | Aprobado |
| #50 | `f98273d` | 4 y 5 | Aprobado |

### Verificación ejecutada

Árboles aislados con `git archive` y un entorno sincronizado con el `uv.lock` de la rama.

| PR | Ruff | Formato | mypy | pytest `-m "not integration"` |
|---|---|---|---|---|
| #49 | OK | 585 archivos | OK, 499 | 716 passed, 26 deselected |
| #50 | OK | 584 archivos | OK, 500 | 717 passed, 26 deselected |

`git merge-tree --write-tree --merge-base=origin/dev 23e6843 f98273d` combina las dos ramas sobre dev `46c5c81` sin conflictos.

### Hallazgos

- **11 (#49):** el criterio de la rama es idéntico a la versión actual, y `block-3a.md` también. `docs/reports/T3.2.md` declara las tres decisiones de alcance de N5. Cerrado.
- **4 (#50):** con los tres controles de generación desactivados, la mutación G1 hace fallar los tres casos de `test_previous_generation_production_work_cannot_sign_dispatch_or_authorize` (firma, despacho y autorización): 3 failed, 714 passed. Antes sobrevivía con 714 aprobadas. El control positivo pasó en el mismo árbol. La prueba verifica que ni el receptor ni el autorizador del SRI se invocan. Cerrado.
- **5 (#50):** `StaleGenerationWork` se incrementa en los tres puntos, y la prueba exige exactamente un incremento por etapa. `docs/reports/T3.4.md` registra que la promoción debe drenar o cancelar el trabajo en curso, incluidos los turnos retenidos. Cerrado.

### Efecto colateral revisado

Antes, el trabajo de una generación anterior en despacho o autorización cerraba el intento como `DONE` sin efecto, y el documento quedaba detenido sin rastro. Ahora `StaleFiscalGeneration` sale antes de la transición, el worker devuelve `IGNORED`, el consumidor borra el mensaje de SQS y el intento sigue `PUBLISHED`. El reencolado lo volverá a publicar y la métrica sonará de nuevo hasta que alguien drene el trabajo. Es el comportamiento correcto: el trabajo detenido queda visible y nunca llega al SRI. La única entrada a `DispatchState.context` es `SeriesTurnWorker._prepare`, dentro del `try`, así que la excepción no escapa por otro camino.

## Segunda revisión · #51

| PR | Commit revisado | Hallazgos verificados | Dictamen |
|---|---|---|---|
| #51 | `ab9f952`, fusionado en dev como `f84457b` (mismo árbol) | 1, 6 y 7 | Aprobado. No requiere un PR correctivo. |

**Verificación sobre `f84457b`:** Ruff OK, formato de 602 archivos, mypy OK sobre 514 archivos y 736 pruebas aprobadas (26 deseleccionadas).

**Mutaciones en un árbol copiado.** El control positivo pasó con 736 aprobadas.

| Mutación | Resultado |
|---|---|
| Quitar `_confirmed_credit_release` de la confirmación | Falla `test_confirmed_credit_note_cancellation_releases_the_invoice_balance_once` |
| Devolver `DOCUMENT_HAS_CREDIT_NOTES` para un expediente existente | Falla `test_second_cancellation_reference_is_rejected_when_a_case_is_already_recorded`. La evidencia de T3.3 cubre la reversión limpia. |
| Quitar `guard_credit_reservation` de la reserva de nota (reubicada en el rebase) | Falla `test_credit_note_and_cancellation_cannot_reserve_the_same_invoice[False]` |

- **1:** la liberación ocurre en la misma transacción que registra `CONFIRMED`, condicionada a `cancellationState = REQUESTED`, así que no puede repetirse. La condición de `release_credit` exige la factura `AUTHORIZED`, que se conserva porque una factura con saldo reservado no admite anulación. Cerrado.
- **6:** `CANCELLATION_ALREADY_RECORDED` (422) está mapeado. `DOCUMENT_HAS_CREDIT_NOTES` queda solo para el saldo reservado. Cerrado.
- **7:** `action_transaction.py` baja a 293 líneas y `cancellation_rules.py` tiene 76. Las reglas se movieron sin cambios. Cerrado.

**Efectos del rebase revisados (commit `2ec11e6`).** Todo `StatePatch` lleva sus condiciones en `any_condition`, así que `guard_credit_reservation` combina cada condición de `reserve` de #49 con las tres alternativas de anulación, sin perder ninguna. Un `HEADER` de factura sin `tipoIdentificacionComprador` responde 503, igual que la regla ya aprobada para facturas previas a #49. El registro `IDEM#…/REQUEST` ya estaba en `dfc276b`.

## Directriz para cerrar #52

**Orden.**
1. Rebasar sobre dev `f84457b` con las reglas de resolución de este dictamen. #52 no debe tocar `credit_invoice_snapshot.py`, `credit_release.py` ni `credit_tax_bases.py`: en esos tres archivos prevalece dev. En `scoped_xml_signer.py` quedan la comprobación de generación con su métrica y la condición de permiso.
2. Correr la suite completa sobre el rebase antes de tocar los hallazgos, y anotar la cifra en el reporte.
3. Aplicar los hallazgos 2, 3, 8, 9 y 10. El hallazgo 2 debe retirar tanto `invoiceVatBaseCents#` como `reservedVatBaseCents#` de las tarifas que ya no estén en la revisión nueva.
4. Agregar la prueba C1. Es una condición de integración, no un hallazgo nuevo: después del rebase, la corrección de una nota de crédito toca reservas reales de #49. `prepare_correction.py` ya rechaza el cambio de total, de tarifas, de factura modificada o de comprador, pero ninguna prueba lo demuestra.
   - **Prueba:** `test_credit_note_correction_cannot_change_amount_rates_or_modified_invoice`, parametrizada por `total`, una tarifa y `MODIFIED_DOCUMENT_ID`.
   - **Aserción:** responde `422 DOCUMENT_NOT_CORRECTABLE`, y `reservedCreditCents` y `reservedVatBaseCents#` de la factura no cambian.
5. Copiar este dictamen y actualizar `TRACEABILITY.md`, `docs/reports/T3.2.md` y la matriz P-09 de `docs/reports/T3.4.md`.

**Evidencia para aprobar la fusión.**
- El SHA final y Quality en verde sobre ese SHA, no sobre uno anterior.
- La lista de los 11 conflictos, con la resolución de cada uno.
- `git diff --stat origin/dev...<sha> -- src/invoicing/application/admission/credit_invoice_snapshot.py src/invoicing/application/admission/credit_release.py src/invoicing/application/admission/credit_tax_bases.py` vacío.
- Ruff, formato, mypy (`src infra simulators tests`), pytest `-m "not integration"` (al menos 736 más las pruebas de #52 y las nuevas), `cdk synth` y `fab guard --target origin/dev`.
- Una tabla de mutaciones con control positivo, `PYTHONPATH` apuntando al árbol mutado y sin `__pycache__`. Cada mutación se aplica sola y debe hacer fallar la prueba indicada:

| Mutación | Debe fallar |
|---|---|
| H2: conservar las claves de IVA ausentes | `test_invoice_correction_replaces_the_vat_bases_of_the_previous_revision` |
| H3: reemplazar la condición `grantedSigningRevision` del firmante por `True` | `test_signer_rejects_a_correction_revision_before_its_grant_is_held` |
| H8: aceptar el cierre sin `operatorRef` | La prueba del hallazgo 8 |
| H9: quitar `idle_condition` al tomar el permiso | `test_granted_turn_waits_while_the_next_number_holds_the_turn` |
| C1-a: `_same_tax_bases` siempre `True` | `test_credit_note_correction_cannot_change_amount_rates_or_modified_invoice` (caso de tarifa) |
| C1-b: quitar `total` de los campos comparados | La misma prueba (caso de total) |
| Repetición: aceptar el claim de otro documento | Una prueba de #52 |
| Repetición: liberar el permiso como turno ordinario | Una prueba de #52 |
| Repetición G1: desactivar las tres comprobaciones de generación | Los tres casos de `test_previous_generation_production_work_cannot_sign_dispatch_or_authorize` |

Con esa evidencia hago la segunda revisión de #52 sobre el SHA final. Si el dictamen es Aprobado, Francisco puede fusionar.

## Condiciones del despliegue en dev

La instrucción aplicable es la del plan (`docs/IMPLEMENTATION_PLAN.md:79`) y del cierre de las etapas 0 a 2. O3 bloquea el despliegue y #38 bloquea la aceptación de la etapa 3, no el despliegue. La frase anterior de este dictamen los agrupaba por error. #38 necesita un despliegue en dev para investigarse con datos.

Francisco autoriza el despliegue cuando se cumplan estas condiciones:
1. **#52 fusionado y aprobado.** Así se despliega el bloque 3a completo con un solo diff.
2. **O3 cerrado.** El inventario privado incluye en `stage2.devAudiences` la audiencia gestionada y la del segundo cliente. La salida sanitizada de `cdk diff DevStage/invoicing-dev-stage2 --exclusively --method template --no-lookups --profile codelabs-invoicing-dev` muestra que `M2mJwt` conserva las dos audiencias, sin retirar ninguna.
3. **Diff revisado.** El `cdk diff` de los stacks de dev solo muestra lo esperado del bloque: las rutas de entregas, anulaciones y correcciones, la Lambda `close-rejected-case` y los permisos de `action_transaction`. No hay reemplazos de tablas, buckets ni colas.
4. **Perfiles sin habilitar.** `creditNoteEnabled` y `correctionEnabled` siguen en `false` en los perfiles de dev.

**Cierre de #38, antes de la aceptación de la etapa 3 en dev.** Se cumplen los criterios del issue:
- una correlación sanitizada de publicación, consumo y primer resultado de la intención de despacho, que identifica la frontera donde se detuvo;
- si hubo defecto, una prueba con intercalación determinista y su corrección;
- una corrida en dev donde el documento avanza de `SIGNED` a `AUTHORIZED` sin intervención, con una sola recepción;
- y un replay que conserva la admisión, el secuencial y la evidencia fiscal.

## Segunda revisión · #52

| PR | Commit revisado | Hallazgos verificados | Dictamen |
|---|---|---|---|
| #52 | `9d4308b`, base dev `f84457b` | 2, 3, 8, 9, 10 y la condición C1 | Aprobado |

Con esta revisión, el bloque 3a queda **Aprobado** en sus cuatro PRs.

### Verificación ejecutada

- Árbol aislado con `git archive` y entorno sincronizado con `uv.lock`: Ruff OK, formato de 615 archivos, mypy OK sobre 527 archivos y 760 pruebas aprobadas (26 deseleccionadas).
- Quality pasó en GitHub sobre `9d4308b`, y GitHub marca el PR como fusionable.
- El diff de `credit_invoice_snapshot.py`, `credit_release.py` y `credit_tax_bases.py` contra dev está vacío.
- `cdk synth` no lo repetí; tomo la evidencia del reporte.

### Mutaciones repetidas por el revisor

Se hicieron en un árbol copiado, con un control previo que pasó 760 pruebas.

| Mutación | Resultado |
|---|---|
| H2: no retirar las claves de IVA obsoletas | Falla `test_invoice_correction_replaces_the_vat_bases_of_the_previous_revision` |
| H3: condición `grantedSigningRevision` → `True` | Falla `test_signer_rejects_a_correction_revision_before_its_grant_is_held` |
| H9: sin `idle_condition` al tomar el turno | Fallan `test_granted_turn_waits_while_the_next_number_holds_the_turn` y `test_granted_turn_and_next_number_never_hold_the_turn_together` |
| C1-a: `_same_tax_bases` siempre `True` | Falla el caso `[rate]` |
| C1-b: sin `total` en los campos comparados | Falla el caso `[total]` |
| G1: sin la comprobación de generación en el firmante | Falla el caso `[sign]` de `test_previous_generation_production_work_cannot_sign_dispatch_or_authorize` |
| Validar el formato de `operatorRef` → `False` | Sobrevive (ver observación) |

### Hallazgos

- **2:** `_obsolete_header_fields` retira `invoiceVatBaseCents#` y `reservedVatBaseCents#` de las tarifas ausentes. `updates` es `credit_invoice_snapshot` de la revisión corregida, que trae `reservedVatBaseCents#` en 0 para cada tarifa nueva, así que una nota posterior puede reservar. En la corrección de una nota, el snapshot está vacío y las claves `noteVatBaseCents#` no coinciden con los prefijos, así que no se tocan. Cerrado.
- **3:** el firmante exige `grantedSigningRevision == request.revision` para `RETURNED` o `NOT_AUTHORIZED`, y después aplica `generation_can_process` con su métrica. Cerrado.
- **8:** cumplido tal como se especificó: un evento sin `operatorRef` lanza `ValueError` y la fila `CLOSE#rev-<n>` lo guarda. Cerrado.
- **9:** cerrado.
- **10:** la matriz P-09 de T3.4 completa la fila de corrección y marca como no aplicable el contenido distinto de la reentrega. Cerrado.
- **C1:** los tres casos responden `422 DOCUMENT_NOT_CORRECTABLE` y conservan el saldo y la base por tarifa de la factura. `prepare_correction.py` no necesitó cambios. Cerrado.

### Rebase revisado

- Las uniones de los 11 conflictos conservan todo lo de dev. Las líneas retiradas de `admission_state.py` son la reorganización de la activación: la reserva de crédito sigue envuelta en `guard_credit_reservation` dentro de la misma transacción.
- El ajuste de `AdmissionJournal` para conservar los anchors de `ActionRequest` queda cubierto por las pruebas de #51, que pasan.

### Observación (sin acción en esta tarea)

`close_rejected_case.handler` acepta `operatorRef` vacío o con caracteres inválidos, y es `CloseRejectedCase.execute` quien lo rechaza. Ninguna prueba fija ese rechazo. El origen es mi especificación del hallazgo 8, que solo pedía cubrir la ausencia del campo. Si se vuelve a tocar el archivo, conviene agregar el caso `operatorRef=""` a la prueba existente.

## Diff de Stage 2 en dev · cambios fuera de la lista esperada

Codex detuvo la fase A por cuatro cambios que no estaban en la lista. Los cuatro se explican por código ya fusionado o por el cierre de O3. La lista esperada que escribí estaba incompleta: tomaba como base el bloque 3a y no el último despliegue en dev (`9c41d29`).

| Cambio | Origen | Veredicto |
|---|---|---|
| Ruta `POST /v1/issuers/{issuerId}/credit-notes` | `infra/pilot_api.py`, PR #44 (T3.1), fusionado después del último despliegue. El flag `creditNoteEnabled` la mantiene cerrada. | Esperado |
| Regla `M2mEvents` ampliada | `token_event_pattern(pool_id, clients)` en `infra/m2m_events.py` usa las mismas audiencias que `M2mJwt`. Al cerrar O3 entra el segundo cliente. El change set manual de issue #27 solo había tocado `M2mJwt`, y esto corrige esa deriva. | Esperado |
| Alarma `M2mClient1` | `monitor_m2m` crea una alarma por cliente de `stage2.devAudiences`. Es la misma causa. | Esperado |
| Alias `active` del adaptador de Codelabs a una versión nueva | `create_codelabs_mapper` publica `current_version` del paquete compartido. Cualquier cambio en `src/` cambia el hash y crea una versión nueva. `codelabs_invoice_mapper.py` y sus importaciones no cambian desde `9c41d29`, así que el comportamiento es el mismo. | Esperado. La versión anterior se elimina (ver la corrección de abajo). |

El despliegue puede continuar con estos cuatro cambios añadidos a la lista esperada. Cualquier otro cambio vuelve a detenerlo.

**Corrección.** Supuse que CDK retenía la versión anterior por defecto. En `aws-cdk-lib` 2.278.0, `VersionOptions.removal_policy` vale `RemovalPolicy.DESTROY` por defecto, y Codex comprobó que el diff la marca como `destroy`.

En dev se acepta la eliminación. La reversión es redesplegar `invoicing-dev-stage2` desde `9c41d29` con la misma configuración privada, lo que vuelve a publicar una versión con el código anterior y devuelve el alias. Antes de desplegar se registran el número de la versión anterior y su `CodeSha256`.

Retenerla exigiría un despliegue previo que agregue `Retain` a la versión ya desplegada, porque CloudFormation aplica la política de la plantilla vigente al retirar un recurso. Seguimiento: antes de crear un adaptador de cliente fuera de dev, decidir la política de retención de sus versiones.

## Revisión del despliegue en dev · PR #53

**Dictamen:** Aprobado como evidencia del despliegue (`c19ea1c`). El PR solo cambia documentación. Es veraz, no expone ARNs, identificadores ni audiencias, y su copia de este dictamen coincide con la del checkout principal.

El despliegue cumplió las condiciones:
- O3 se conservó.
- El diff coincidió con el aprobado.
- Los flags siguen ausentes y `activationGeneration` sigue en 1.
- Solo se actualizó `invoicing-dev-stage2`.
- El humo dio 202 / 403 / 422 / replay / 404 según el contrato.

La aceptación de la etapa 3 en dev sigue bloqueada por tres puntos.

### D1 · Mensaje en la DLQ del reconciliador (bloquea la aceptación)

La DLQ del reconciliador tiene un mensaje anterior al despliegue. Un mensaje ahí significa que una ejecución programada del reconciliador falló en todos sus reintentos. El reconciliador es lo que vuelve a publicar los intentos `PUBLISHED` cuyo plazo venció. Si estaba fallando, un intento detenido no se reencola, que es justo el síntoma de #38. Hay que identificar la ejecución y su error antes de seguir:
- `SentTimestamp`;
- los atributos `RequestID`, `ErrorCode` y `ErrorMessage` del mensaje;
- el log de esa ejecución, con su tipo de error.

No se borra ni se redirige la DLQ.

### D2 · 54 segundos entre el envío y el resultado de recepción (#38)

La solicitud quedó archivada a las 00:06:43 y su resultado a las 00:07:37, con un solo ingreso en el simulador. Para una recepción simulada son 54 s sin explicación. Hay que comparar con los logs del worker de despacho y del simulador:
- cuándo recibió y respondió el simulador;
- si la ejecución del worker terminó por tiempo (`Task timed out` o la duración de las líneas `REPORT`);
- si hubo una segunda entrega de SQS que recuperó el envío por `_recover_sending`.

Si el worker agotó su tiempo después de enviar, esa es la frontera de #38.

### D3 · La métrica de tokens no cuenta la autenticación Basic (seguimiento, fuera del bloque 3a)

`token_event_pattern` (`infra/m2m_events.py:20`) filtra por `additionalEventData.requestParameters.client_id`. Con autenticación HTTP Basic, la forma habitual de `client_credentials`, CloudTrail registra el cliente en `additionalEventData.clientId` y la regla no ve el evento. `M2mTokensIssued` y las alarmas `M2mClient<n>` quedan ciegas para los clientes que usan Basic. Viene de la etapa 2 y no lo introdujo este bloque.

**Corrección propuesta:**
- una segunda `CfnRule` sobre el mismo grupo de logs que filtre `additionalEventData.clientId` y tome el cliente de esa ruta en su `input_transformer`, o un patrón `$or` con dos destinos;
- una prueba unitaria del patrón con un evento sanitizado de cada forma;
- verificación en dev: un token pedido con Basic incrementa `M2mTokensIssued` con su `ClientId`.

### Próximos pasos

1. Investigación de solo lectura de D1 y D2 en dev. Si confirma un defecto, se abre su corrección con una prueba de intercalación determinista, como exige #38.
2. Issue propio para D3, después de que Francisco apruebe el borrador.
3. Pruebas 5 y 7 en `celcer` con el certificado de Francisco, después de cerrar D1 y D2.
