# Inventario H2 · recuperación entre 1e21bdd y 45ea783

La revisión independiente de este tramo ya integrado es requisito previo al despliegue de recuperación. [Dictamen de 4d](../reviews/block-4d.md) y [orden R3](../reviews/stage-5-plan.md). No se ejecutó ningún corte, restauración ni operación remota de infraestructura.

## Alcance reproducible

`git diff --numstat 1e21bdd 45ea783 -- src infra` arroja 69 rutas, 2.792 inserciones y 173 eliminaciones. Cada ruta se atribuye a los PR que la tocaron mediante `git diff <merge>^1 <merge> -- src infra`. Si hay varios propietarios se muestra en cada intervención y se cuenta una vez en el total. #133, #134, #139, #140 y #146 no aportan cambios en esas carpetas. El segundo padre de #135 ya es 1e21bdd. Sus tres cambios de 4c se excluyen porque ya estaban en el punto de partida.

Las pruebas listadas provienen de las definiciones añadidas en el diff de cada PR contra su primer padre. Las mutaciones son evidencia histórica de los informes a 45ea783, sin repetirlas en este inventario. La ausencia de registro deja un punto de verificación abierto.

## Diferencia de síntesis

Mismo entorno local en ambos extremos con `infra/targets.example.json` y `cdk synth --no-lookups`, sin credenciales. Comparación por identificador lógico de Resources, incluidos hashes del código empaquetado. Cambiar de identificador se cuenta como alta y baja. Estas diferencias no predicen por sí solas el reemplazo físico.

| Stack | Antes → después | Altas | Bajas | Cambios sobre el mismo ID |
|---|---:|---|---|---|
| DevStageinvoicingdevfoundation | 11 → 12 | IAM::ManagedPolicy ×1 | — | S3::Bucket ×1, S3::BucketPolicy ×1 |
| DevStageinvoicingdevoidc | 2 → 2 | — | — | — |
| DevStageinvoicingdevsimulators | 12 → 12 | — | — | — |
| DevStageinvoicingdevstage2 | 199 → 207 | CloudWatch::Alarm ×2, Events::Rule ×1, IAM::Policy ×1, IAM::Role ×1, Lambda::Function ×1, Lambda::Permission ×1, Logs::LogGroup ×1 | — | IAM::Policy ×2, Lambda::Function ×16 |
| EvidenceStageinvoicingevidence | 10 → 10 | — | — | S3::Bucket ×2, S3::BucketPolicy ×2 |
| ProdStageinvoicingcertificationfoundation | 12 → 13 | IAM::ManagedPolicy ×1 | — | S3::Bucket ×1, S3::BucketPolicy ×1 |
| ProdStageinvoicingcertificationstage2 | 184 → 192 | CloudWatch::Alarm ×2, Events::Rule ×1, IAM::Policy ×1, IAM::Role ×1, Lambda::Function ×1, Lambda::Permission ×1, Logs::LogGroup ×1 | — | IAM::Policy ×2, Lambda::Function ×16 |
| ProdStageinvoicingprodoidc | 2 → 2 | — | — | — |
| ProdStageinvoicingproductionfoundation | 12 → 13 | IAM::ManagedPolicy ×1 | — | S3::Bucket ×1, S3::BucketPolicy ×1 |
| ProdStageinvoicingproductionstage2 | 188 → 196 | CloudWatch::Alarm ×2, Events::Rule ×1, IAM::Policy ×1, IAM::Role ×1, Lambda::Function ×1, Lambda::Permission ×1, Logs::LogGroup ×1 | — | IAM::Policy ×2, Lambda::Function ×16 |

- **Foundation.** Ciclo de 400 días para `restores/`, protección de retención en `admissions/` y nueva política administrada de inventario. Revisar por separado la vinculación del operador y su alcance efectivo.
- **Evidence.** Las dos réplicas del diario cambian el ciclo de versiones de admisiones a 120 días y la protección frente al bypass de retención. Revisar el margen de réplica antes del corte.
- **Stage 2.** Barrido diario de admisiones con función, permisos, registro, regla y alarmas. Cambian las políticas de API y reconciliador, además de los paquetes de las funciones. Verificar aislamiento del borrado por versión al barrido y permisos de retención antes de aplicar.
- **OIDC y simuladores.** Sin diferencia de recursos.

## Controles que faltan en los informes históricos

Estos controles son propuestas para la revisión independiente. No se contabilizan como mutaciones ejecutadas.

| Tarea | Alteración a introducir | Fallo que debe observar la prueba |
|---|---|---|
| T5.2 | Permitir congelar sin drenaje | El corte inseguro se acepta |
| T5.3 | Aceptar una tabla sin el índice requerido | La verificación del destino da paso al corte |
| T5.4 | Ignorar el ETag al guardar el cursor | Un enumerador obsoleto adelanta la pasada |
| T5.9 | Excluir solicitudes previas al corte todavía pendientes | La reentrega desaparece de la recuperación |
| T5.12 | Aceptar origen vencido si S3 lo devuelve | Se pierde el 409 de expiración |
| T5.13 | Omitir la ampliación al cierre | La retención queda por debajo de la ventana final |


## T5.2 · [#131](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/131) · `4bffbf8`

restore-orchestrator con identificador de ensayo, pasos reanudables, evidencia y compuertas manuales. PAUSED_RESTORE fuera de la tabla, agotar caché de 10 s, generación g en S3_ONLY, congelar ERP y series, detener publicadores y renovar workers.

Invariantes y secciones del plan — §7.4.1, §10.4 · 5–8, 12, 13

- `src/invoicing/adapters/s3/evidence_buckets.py`
- `src/invoicing/application/restore/__init__.py`
- `src/invoicing/application/restore/freeze_proof.py`
- `src/invoicing/application/restore/restore_orchestrator.py`
- `src/invoicing/application/restore/restore_run.py`
- `src/invoicing/application/restore/restore_step.py`

**Pruebas**

- `test_freeze_requires_pause_cache_drain_and_manual_evidence`
- `test_restore_freeze_rejects_an_unsafe_ingress`
- `test_restore_resumes_after_an_interruption_without_repeating_completed_steps`

**Mutaciones** · [Evidencia de T5.2](T5.2.md)

El informe no documenta una matriz de mutaciones con resultados por caso. Pendiente de contraste independiente.

## T5.13 · [#132](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/132) · `24a0e85`

R2. GOVERNANCE 97 días al escribir, finalAt atómico, ampliación al cierre y barrido diario por versión. Denegar bypass, réplica a 120 días y delta en §13.

Invariantes y secciones del plan — §7.4–5, §13 · 1, 2, 10, 11

- `infra/evidence_stack.py`
- `infra/stage2_functions.py`
- `infra/stage2_permissions.py`
- `infra/stage2_stack.py`
- `infra/state_access.py`
- `infra/storage.py`
- `src/invoicing/adapters/s3/s3_object_store.py`
- `src/invoicing/application/admission/admission_journal.py`
- `src/invoicing/application/admission/admission_reconciler.py`
- `src/invoicing/application/admission/admission_service.py`
- `src/invoicing/application/admission/admission_sweep.py`
- `src/invoicing/application/admission/close_rejected_case.py`
- `src/invoicing/application/admission/correction_reservation.py`
- `src/invoicing/application/admission/retention_window.py`
- `src/invoicing/application/authorization/authorization_poller.py`
- `src/invoicing/application/batches/batch_lifecycle.py`
- `src/invoicing/application/document_actions/action_admission.py`
- `src/invoicing/application/series/series_turns.py`
- `src/invoicing/composition/admission_sweep.py`
- `src/invoicing/ports/objects/object_store.py`
- `src/invoicing/ports/objects/object_version.py`

**Pruebas**

- `test_admission_sweep_preserves_the_final_window_and_deletes_versions`

**Mutaciones** · [Evidencia de T5.13](T5.13.md)

El informe no documenta una matriz de mutaciones con resultados por caso. Pendiente de contraste independiente.

## T5.3 · [#136](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/136) · `36312e8`

Restaurar en tabla nueva y validar índices, TTL, Streams, IAM, PITR y nueva generación de feed. Mantener destino aislado.

Invariantes y secciones del plan — §6.1, §7.1, §7.4.2 · 7, 9–11

- `src/invoicing/adapters/dynamodb/dynamo_table_recovery.py`
- `src/invoicing/application/restore/restore_orchestrator.py`
- `src/invoicing/application/restore/table_restore.py`
- `src/invoicing/ports/state/table_recovery.py`

**Pruebas**

- `test_restore_rotates_the_destination_feed_once_without_touching_the_source`
- `test_restore_refuses_expiring_business_records`
- `test_restore_gate_requires_the_complete_destination_inventory`
- `test_restore_requires_the_original_point_when_the_destination_exists`

**Mutaciones** · [Evidencia de T5.3](T5.3.md)

El informe no documenta una matriz de mutaciones con resultados por caso. Pendiente de contraste independiente.

## T5.12 · [#137](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/137) · `5e29b8f`

P1 tras T5.13. Usar finalAt o closedAt + 90 días aunque el objeto siga presente. Preservar el replay resuelto.

Invariantes y secciones del plan — §4.1, §7.5, §9, §10.5 · 1, 10, 13

- `infra/stage2_alarms.py`
- `src/invoicing/application/admission/admission_error.py`
- `src/invoicing/application/admission/admission_service.py`
- `src/invoicing/application/admission/prepare_correction.py`
- `src/invoicing/application/admission/source_payload.py`
- `src/invoicing/application/document_actions/action_admission.py`
- `src/invoicing/composition/api.py`
- `src/invoicing/composition/reconcile.py`
- `src/invoicing/handlers/document_action_handler.py`
- `src/invoicing/handlers/invoice_handler.py`

**Pruebas**

- `test_source_payload_rejection_precedes_action_anchor`
- `test_source_payload_expiry_preserves_resolved_replay`
- `test_action_resumed_after_anchor_rechecks_source_window`

**Mutaciones** · [Evidencia de T5.12](T5.12.md)

El informe no documenta una matriz de mutaciones con resultados por caso. Pendiente de contraste independiente.

## T5.9 · [#138](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/138) · `313a85d`

Recuperar solicitudes no terminales desde deliveries/ incluso si la factura es AUTHORIZED. Reponer intención, preservar deliveryRequestId y conciliar por tag.

Invariantes y secciones del plan — §7.1, §7.4, §10.5, §17 · 8, 10, 12, 13

- `src/invoicing/application/delivery/deliver_notice.py`
- `src/invoicing/application/delivery/delivery_attempt_index.py`
- `src/invoicing/application/delivery/delivery_journal.py`
- `src/invoicing/application/document_effects.py`
- `src/invoicing/application/restore/restore_deliveries.py`

**Pruebas**

- `test_restore_authorized_redelivery_reconciles_lost_reply_by_attempt_tag`
- `test_restored_redelivery_allows_only_one_marked_successor_without_evidence`

**Mutaciones** · [Evidencia de T5.9](T5.9.md)

El informe no documenta una matriz de mutaciones con resultados por caso. Pendiente de contraste independiente.

## T5.10 · [#141](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/141) · `4476bfa`

Conmutar a g+1 S3_THEN_TABLE antes del catch-up. Drenar g durante timeout + 60 s. C1 enumera g y generaciones pendientes sin descartar ULID menores.

Invariantes y secciones del plan — §7.4, §10.4, §17 · 7, 8, 10, 13

- `src/invoicing/adapters/email/ssm_email_control.py`
- `src/invoicing/application/delivery/suppression_replay.py`
- `src/invoicing/application/restore/ingress_cutover.py`
- `src/invoicing/application/restore/restore_orchestrator.py`
- `src/invoicing/ports/services/restore_control.py`

**Pruebas**

- `test_cutover_applies_lower_ulid_persisted_after_seal_and_prior_generations`
- `test_complaint_after_sealed_count_blocks_both_providers_in_restored_table`
- `test_cutover_rejects_unverified_target_and_partial_suppression_replay`
- `test_ssm_transition_rechecks_current_value_and_requires_fresh_confirmation`

**Mutaciones** · [Evidencia de T5.10](T5.10.md)

| Mutación aislada | Control aprobado | Fallos |
|---|---:|---:|
| Reducir el margen de 60 a 58 segundos | 1 | 1 |
| Omitir las generaciones previas | 1 | 1 |
| Aceptar un conteo incompleto de C1 | 1 | 1 |

## T5.4 · [#142](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/142) · `f3e6e1c`

R1. Enumerar por ambiente y emisor desde S3, hasta cuatro emisores simultáneos. LastModified desde PITR − 15 min y at desde PITR − 5 min. Plan COMMITTED inmutable por (at, admissionKey), cursor por ETag y segundo listado.

Invariantes y secciones del plan — §4.1, §6.2, §7.4.3 · 1, 2, 7, 10

- `infra/foundation_stack.py`
- `infra/restore_access.py`
- `infra/storage.py`
- `src/invoicing/adapters/s3/s3_object_store.py`
- `src/invoicing/application/restore/admission_discovery.py`
- `src/invoicing/application/restore/object_pages.py`
- `src/invoicing/application/restore/plan_line.py`
- `src/invoicing/application/restore/restore_deliveries.py`
- `src/invoicing/ports/objects/listing_view.py`
- `src/invoicing/ports/objects/object_page.py`
- `src/invoicing/ports/objects/object_store.py`
- `src/invoicing/ports/objects/stored_object.py`

**Pruebas**

- `test_resolution_rejects_decision_digest_that_differs_from_anchor`
- `test_restore_discovers_committed_windows_and_restarts_with_conditional_cursor`
- `test_restore_inventory_rejects_a_count_change_during_freeze`
- `test_restore_listing_skips_head_and_matches_the_cursor_etag`
- `test_inventory_policy_is_scoped_to_restore_coordinator`

**Mutaciones** · [Evidencia de T5.4](T5.4.md)

El informe no documenta una matriz de mutaciones con resultados por caso. Pendiente de contraste independiente.

## T5.11 · [#143](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/143) · `2b4a615`

C2 sobre g+1 hasta una pasada sin pendientes. Fusionar listas desde PITR menos una hora, conciliar UNCERTAIN y SENT. Reapertura por proveedor.

Invariantes y secciones del plan — §10.4–5, §12, §17 · 8, 10, 12, 13

- `src/invoicing/application/delivery/delivery_attempt_index.py`
- `src/invoicing/application/delivery/suppression_replay.py`
- `src/invoicing/application/restore/delivery_evidence.py`
- `src/invoicing/application/restore/ingress_cutover.py`
- `src/invoicing/application/restore/mail_reopening.py`
- `src/invoicing/application/restore/provider_list.py`
- `src/invoicing/application/restore/restore_deliveries.py`
- `src/invoicing/application/restore/restore_orchestrator.py`

**Pruebas**

- `test_c2_repairs_an_interrupted_suppression_before_a_clean_pass`
- `test_barrier_after_c2_blocks_ready_worker_until_reconciled`
- `test_provider_requires_its_complete_list_and_merges_global_suppressions`
- `test_only_the_provider_with_an_unresolved_attempt_stays_paused`

**Mutaciones** · [Evidencia de T5.11](T5.11.md)

| Mutación aislada | Control aprobado | Fallos |
|---|---:|---:|
| Convertir en solo lectura la reparación de C2 | 1 | 1 |
| Aceptar una lista incompleta | 1 | 1 |
| Ignorar intentos pendientes de cada proveedor | 2 | 2 |

## T5.5 · [#144](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/144) · `eb2d858`

Reponer ADMISSION, reserva y HEADER ausentes. Activar COMMITTED + PENDING aunque ya exista. Importar con versión fijada e IDs determinísticos.

Invariantes y secciones del plan — §4.1, §7.4, §7.5, §17 · 1, 2, 13

- `src/invoicing/application/admission/admission_anchor.py`
- `src/invoicing/application/admission/admission_journal.py`
- `src/invoicing/application/restore/restore_admissions.py`

**Pruebas**

- `test_restore_activates_committed_admissions_once_without_client`
- `test_restore_rechecks_active_reservation_before_advancing_cursor`

**Mutaciones** · [Evidencia de T5.5](T5.5.md)

| Mutación | Casos que fallaron |
|---|---|
| Omitir la reposición | Los tres cortes previos a reserva |
| Omitir la activación | Los seis cortes de individual, línea y manifiesto |
| Omitir la comparación del dueño | Reserva ACTIVE con ownerAdmissionKey ajeno |

## T5.6 · [#145](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/145) · `1305295`

Conciliar A restaurado frente a B confirmado. Liberar solo RESERVED de A con su propietario tras ABANDONED o SUPERSEDED. Bloquear doble commit o evidencia incompleta.

Invariantes y secciones del plan — §6.2, §7.4, §17 · 1, 2, 6, 13

- `src/invoicing/application/admission/abandonment_writes.py`
- `src/invoicing/application/admission/admission_state.py`
- `src/invoicing/application/restore/admission_discovery.py`
- `src/invoicing/application/restore/restore_admissions.py`
- `src/invoicing/domain/states/admission_record_state.py`

**Pruebas**

- `test_restore_activates_the_committed_winner_after_abandonment`
- `test_restore_preserves_superseded_owner_decision`
- `test_restore_blocks_when_the_owner_cannot_be_released`
- `test_restore_release_is_conditional_at_write_time`
- `test_restore_owners_gate_rechecks_the_winner_without_repairing_it`

**Mutaciones** · [Evidencia de T5.6](T5.6.md)

| Mutación | Evidencia de detección |
|---|---|
| Retirar ownerAdmissionKey del borrado | Carrera con tercer propietario |
| Retirar RESERVED del borrado | Carrera con estado ACTIVE |
| Aceptar COMMITTED para liberar | Doble commit |
| Forzar ABANDONED | Pérdida de SUPERSEDED |
| Omitir la resolución del conflicto | P-02(e) en las tres variantes |
| Iniciar OWNERS en el cursor final | No detecta el cambio de dueño tras ADMISSIONS |

## T5.7 · [#147](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/147) · `45ea783`

Reconstruir identidad, turnos, permisos, nextToDispatch y lastDispatchedDate desde claim, firma, intentos y conciliación ERP.

Invariantes y secciones del plan — §5.1, §7.2–4, §17 · 3–7, 13

- `src/invoicing/application/admission/correction_reservation.py`
- `src/invoicing/application/restore/erp_entry.py`
- `src/invoicing/application/restore/erp_series.py`
- `src/invoicing/application/restore/restore_series.py`
- `src/invoicing/application/restore/series_evidence.py`
- `src/invoicing/application/restore/verified_dispatch.py`
- `src/invoicing/application/signing/sign_invoice.py`

**Pruebas**

- `test_restore_rebuilds_the_pending_correction_before_racing_the_next_turn`
- `test_restore_does_not_qualify_a_series_without_last_dispatch_evidence`
- `test_restore_reconciles_an_already_authorized_correction_as_done`

**Mutaciones** · [Evidencia de T5.7](T5.7.md)

| Mutación | Casos que fallan |
|---|---|
| Omitir el control del claim | claim ausente |
| No crear permiso pendiente | Corrección antes de competir por 1043 |
| Dejar el cursor en el último número transmitido | Corrección pendiente y corrección autorizada |
| No marcar DONE el permiso consumido | Corrección autorizada |
| Omitir la congelación efectiva | Los siete casos |
