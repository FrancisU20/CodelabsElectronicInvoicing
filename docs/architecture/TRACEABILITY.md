# Trazabilidad de arquitectura

El [ADR 013](decisions/dev_celcer.md#mapa-operativo) determina dónde se ejecuta cada prueba. Las referencias a dev con simuladores, al ensayo de recuperación y al piloto de certificación en producción acreditan cobertura histórica. No son destinos de despliegue.

| Sección | Módulo o función | Pruebas | Tarea |
|---|---|---|---|
| §2 §4.1 | `require_vat_rates`, `InvoiceBody` | `tests/acceptance/test_vat_rate_policy.py`, `tests/acceptance/test_buyer_address.py` | Mejoras de comprobantes |
| §7.2 | `AdmissionService`, `InitializeSeries`, `BatchMaterializer` | `test_every_other_family_takes_its_number_automatically`, `test_late_batch_row_is_rejected_without_taking_a_number` | Mejoras de comprobantes |
| §3 §9 §11 | `ApiDomain`, `create_pilot_api`, `create_alarms` | `tests/unit/infrastructure/test_api_domain.py`, `test_backup_mail_alarm_watches_credit_failures_and_silence` | Mejoras de comprobantes |
| §4.1 §7.2 §7.4 §15 ADR 014 | `InitializeSeries`, `AdmissionState`, `SeriesTurns`, `RestoreSeries` | `tests/acceptance/test_series_numbering.py` | [#259](../reports/issue-259-series-numbering.md) |
| §7.2 §15 ADR 015 | `ChangeSeriesNumbering`, `composition.initialize_series` | `test_converted_series_continues_from_its_cut_and_then_locks`, `test_unused_series_reverts_to_the_original_counter_and_converts_again`, `test_used_series_cannot_change_numbering`, `test_different_cut_blocks_conversion`, `test_reserved_number_blocks_conversion`, `test_series_used_after_the_check_keeps_its_numbering`, `test_reversal_reports_a_number_assigned_after_the_check`, `test_numbering_change_requires_authorization_and_reports_write_conflicts` | [#259 · Cambio de modalidad](../reports/issue-259-series-conversion.md) |
| §9 §10.5 | `BrandedInvoiceLayout` | `test_branded_detail_keeps_a_four_digit_quantity_on_one_line` | [#259 · Cambio de modalidad](../reports/issue-259-series-conversion.md) |
| §6 §7.3 §9 §15 · ADR 015 | `M2mHandler`, `InvoiceHandler`, `create_pilot_api`, `PilotPermissions` | `test_pilot_role_admits_a_credit_note`, `test_pilot_role_corrects_a_returned_invoice`, `test_pilot_role_resends_and_cancels_a_credit_note`, `test_pilot_role_admits_every_other_family`, `test_pilot_role_admits_only_inline_batches_of_its_series`, `test_late_date_is_rejected_without_taking_the_number`, `test_pilot_rejects_other_series`, `test_pilot_changes_documents_only_for_its_managed_client` | [#259 · C107](decisions/production_pilot.md#c107--ciclo-de-vida-de-la-factura) |
| §4.1 §7.4 §9 §15 · ADR 015 | `M2mHandler`, `InvoiceHandler`, `read_package`, `Stage2Topology`, `blockers` | `test_invoice_pilot_checks_series_before_replay_and_revocation_before_admission`, `test_invoice_pilot_limits_writes_on_source_and_restored_table`, `test_closed_pilot_rejects_invoice_settings_on_the_live_api`, `test_invoice_pilot_requires_a_bound_api_before_io` | [#259 · C106](../reports/issue-259-pilot-opening.md) |
| §1.1 · ADR 013 · A6 | `create_app`, `deployment_policy`, `deploy-prod.yml` | `test_certification_pilot_isolates_interactive_issuance`, `test_production_role_can_only_read_bootstrap_version`, `test_production_workflows_verify_claims_and_build_without_deploying` | [#259 · Retiro](../reports/issue-259-retire-certification.md) |
| §9 §10.2 §11 · ADR 015 | `wire_mail`, `wire_brevo_reconciliation`, `_api_key`, `_has_contingency` | `test_pilot_balance_reads_the_same_parameter_and_rejects_a_foreign_path`, `test_pilot_loads_send_secret_only_when_fallback_is_selected`, `test_preflight_rejects_split_credentials_and_mixed_scopes`, `test_preflight_rejects_unsafe_brevo_access` | [#259 · C103](../reports/issue-259-pilot-mail.md) |
| §1.1 §1.2 §9 · C090 | `replica_version_actions`, `replica_storage` | `test_version_acl_read_matches_only_production_replication_sources` | T5.17 · #259 |
| §1.1 §1.2 §9 · [Base de producción](decisions/production_foundation.md) | `production_policy.policies`, `restrict_production`, `verified_keys` | `tests/unit/infrastructure/test_production_permissions.py` | T5.17 · #259 |
| §5.1 §7.3 §8 ADR 004 | `SoapCircuit`, `SoapLimiter`, `DispatchCompletion`, `AuthorizationPoller` | `test_three_issuers_share_recovery_probes_without_blocking_authorization`, `test_repeated_outage_backs_off_to_five_minutes`, `test_late_probe_result_cannot_change_the_replacement_lease`, `test_open_circuit_preserves_escalation_without_counting_a_query`, `test_receipt_timeout_and_authorization_outage_recover_without_resending`, `test_conflicting_failure_replay_keeps_exactly_one_successor_request`, `test_unreadable_compressed_response_is_uncertain` | #77 |
| §7.1 §8 · Acuse de cola | `OutboxIntent.retry_persisted`, `intent_batch.consume` | `test_retry_distinguishes_publication_from_persisted_work`, `test_consume_shortens_visibility_of_early_unpersisted_retries` | #77 |
| §5.1 §7.2 §7.3 ADR 014 P-14(f) | `SoapReceiver`, `AttemptResult`, `DispatchCompletion`, `SeriesEvidence` | `test_processing_receipt_requires_signed_access_key`, `test_processing_receipt_advances_once_before_delayed_authorization`, `test_reconcile_codes_keep_the_turn_even_with_other_returned_codes`, `test_restore_reconciles_an_already_authorized_correction_as_done` | #77 |
| §1.1 §11 · Único dev y auditoría | `infra/app.py`, `infra/ci_oidc_stack.py` | `test_default_dev_contains_only_audit_and_deployment_identity`, `test_existing_trail_omits_dev_audit_stack`, `test_dev_role_isolate_deploy_permissions_from_prod_and_evidence` | #77 |
| §9 §11 · Seguimiento en dev-celcer | `CelcerReadAuth`, `_sample_control` | `test_celcer_read_auth.py`, `test_scheduled_celcer_skips_mail_sampling_and_keeps_reconciliation`, `test_dev_celcer_contains_only_new_dev_resources` | #77 |
| §11 · Alertas de dev | `infra/stage2_alarms.py` | `test_dev_has_no_alarms_and_keeps_the_operations_topic`, `test_dev_celcer_contains_only_new_dev_resources` | #77 |
| §1.1 §7.3 §9 ADR 013 | [Dev fiscal](decisions/dev_celcer.md), Runtime, Stage2Stack, CertificateScope | `test_dev_celcer.py`, `test_dev_celcer_stack.py` | #77 |
| §7.4 · Procedencia PITR | [#225](../reports/issue-225.md), RestoreEvidence y DynamoTableRecovery | `test_restore_reuses_creation_proof_after_summary_disappears`, `test_validate_rejects_unproven_or_replaced_destination` | #225 |
| §4.1 §6.1 §7.3 §7.4 §9 P-11 | [A5](decisions/feed_sequencing.md), `stage_events`, `FeedProjector`, `TableRestore` | `test_feed_sequencer.py`, `test_restore_table.py`, `test_stage2.py` | #175 |
| §1.1 | `infra.stage2_target`, `infra.pilot_api`, `infra.stage2_queues` | `tests/unit/infrastructure/test_certification_pilot.py` | T3.12 · #77 |
| §2.2 | `access_key.AccessKey.encode` | `tests/unit/test_access_key.py` | T0.2 |
| §2.2 | `civil_date.civil_date` | `tests/unit/test_civil_date.py` | T0.2 |
| §6.1 | `feed_sequence.encode_feed_sequence` | `tests/unit/test_feed_sequence.py` | T0.2 |
| Anexo 01 §A1 | `hashing.payload_hash.payload_hash`, `hashing.scaled_decimal.ScaledDecimal` | `tests/unit/test_payload_hash.py` | T0.2 |
| Anexo 01 §A2 | `hashing.admission_key.AdmissionKey.encode` | `tests/unit/test_admission_key.py` | T0.2 |
| Anexo 01 §A3 | `batch_row.row_document_id` | `tests/unit/test_batch_row.py` | T0.2 |
| Anexo 01 §A4 | `states.fiscal_status.FiscalStatus.apply`, `states.delivery_status.DeliveryStatus.apply`, `states.intent_status.IntentStatus.apply` | `tests/unit/test_transitions.py` | T0.2 |
| §7.2, §7.3 | `ports.objects.object_store.ObjectStore` | `tests/contracts/test_object_store.py` | T0.3 |
| §4.1, §6.1, §6.2, §7.1, §7.2 | `ports.state.state_store.StateStore` | `tests/contracts/test_state_store.py` | T0.3 |
| §3, §7.1 | `ports.messaging.queue.Queue` | `test_queue_publish_preserves_repeated_intent_references` | T0.3 |
| §10.4 | `ports.services.control_params.ControlParams` | `test_read_email_control_returns_current_parameter_or_fails_closed` | T0.3 |
| §1.1, §5.1 | `ports.services.sri_client.SriClient` | `test_sri_client_rejects_other_environment_and_preserves_distinct_outcomes`, `test_sri_client_receive_preserves_every_returned_code_and_response` | T0.3 |
| §1.1, §1.2 | `infra.certification_policy`, `infra.certification_resources` | `tests/unit/infrastructure/test_certification_permissions.py` | #77 · permisos |
| §10.1 | `ports.services.email_sender.EmailSender` | `test_email_sender_send_preserves_uncertain_attempt` | T0.3 |
| §9 | `ports.services.xml_signer.XmlSigner` | `test_xml_signer_sign_returns_bytes_for_bound_request` | T0.3 |
| §2.2 | `ports.services.clock.Clock` | `test_clock_now_exposes_utc_and_advances_without_waiting` | T0.3 |
| §7.2 | `ports.services.fault_injector.FaultInjector` | `test_fault_injector_hit_raises_once_at_armed_point` | T0.3 |
| Anexo 02 §A6, §1.2 | `infra.ci_oidc_stack.CiOidcStack`, `infra.deployment_policy` | `tests/unit/infrastructure/test_oidc.py` | T0.4 |
| §7.1, §12 | `infra.foundation_table.create_table` | `test_foundation_enables_pitr_and_one_keys_only_due_index` | T0.4 |
| §7.5, §12 | `infra.storage.create_bucket`, `infra.replication`, `infra.evidence_stack.EvidenceStack` | `tests/unit/infrastructure/test_foundations.py` | T0.4 |
| §7.5, §12 | Réplica entre cuentas en `us-east-1` | `test_prod_replicates_to_same_region_evidence` | T0 operativa |
| §10.4, §12 | `docs/runbooks/accounts.md` y `infra.foundation_stack.FoundationStack` | `test_foundations_leave_email_control_outside_cloudformation` | T0.4 |
| §1.1 §1.2 · ADR 013 | `infra.bootstrap_policy.execution_policy`, `bucket_grants` | `tests/unit/infrastructure/test_bootstrap_policy.py` contrasta el almacenamiento y el inventario de restauración con la base sintetizada de Celcer | T0.4 · [#259](../reports/issue-259-celcer-bootstrap.md) |
| §2.2, ADR 011 | `tools.spike_sign_and_send`, `tools.xades_spike` | `tests/unit/test_xades_spike.py` y comparación local documentada en `docs/reports/T0.5.md` | T0.5 |
| §1.1, §5.1, §17 P-04 y P-14 (parcial) | `simulators.sri`, `simulators.dynamo_store` | `tests/unit/simulators/test_sri.py`, `test_dynamo_store.py` | T0.6 |
| §10.1, §17 P-12 y P-13 (parcial) | `simulators.email` | `tests/unit/simulators/test_email.py` | T0.6 |
| §1.1, §10.1 | `invoicing.adapters.sri_soap.dev_dispatcher_auth`, `invoicing.adapters.email.simulated_email_sender` | `tests/unit/adapters/test_dev_dispatcher_auth.py`, `test_simulated_email_sender.py` | T0.6 |
| §1.1, §9 | `infra.simulator_stack` | `tests/unit/infrastructure/test_simulators.py` | T0.6 |
| §4.1, §6.1, §17 P-02 (a)(b) | `AdmissionService`, `AdmissionJournal`, `AdmissionState` | `test_post_recovers_same_document_after_interruption`, `test_post_honors_abandonment_during_final_reservation_read` | T2.1 |
| §4.1, §7.5 | `ObjectStore.set_tags` | `test_set_tags_preserves_immutable_object_version` | T2.1 |
| §4.1, §6.2, §17 P-02 (c) | `AdmissionService._reserve_and_commit`, `InvoiceHandler` | `test_post_supersedes_interleaved_anchor_and_replays_winner`, `test_post_returns_retry_after_for_write_conflict_before_commit`, `test_post_preserves_commit_if_activation_conflicts` | T2.1 |
| §6.2, §7.1, §17 P-09 (parcial) | `AdmissionService._business_replay` | `test_post_replays_documents_past_transport_ttl_and_preserves_conflict_precedence` | T2.1 |
| §1.1, §4.1 | `AdmissionService.read`, `InvoiceHandler` | `test_get_hides_an_admission_from_other_issuers_and_environments` | T2.1 |
| Anexo 01 §A3 | `InvoiceHandler.handle` | `test_get_passes_opaque_document_identifier_to_the_lookup` | T2.1 |
| §4.1, §6.2, §7.1, §7.5 | `AdmissionService._business_replay`, `FoundationStack` | `test_post_replays_active_business_key_after_journal_expiry`, `test_foundation_expires_transport_items` | T2.1 |
| §4.1, §6.1, §17 P-02 (a)(b) | `AdmissionState._feed`, `AdmissionService._activate` | `test_post_sequences_feed_and_recovers_activation_that_loses_the_feed_race` | T2.1 |
| §4.1, §6.2, §17 P-02 (c) | `AdmissionService._reserve_and_commit` | `test_post_refuses_commit_when_reservation_vanishes_before_decision` | T2.1 |
| §4.1, §7.1 | `AdmissionReconciler.reconcile`, `AdmissionActivator` | `test_reconciler_abandons_pending_admission_after_due`, `test_reconciler_activates_committed_admission_instead_of_abandoning`, `test_activator_recovers_committed_admission_before_due` | T2.2 |
| §4.1, §6.2 | `AdmissionService._resolve_superseded` | `test_superseded_loser_receives_abandoned_after_winner_abandoned`, `test_superseded_loser_uses_replacement_reservation_without_abandonment_evidence` | T2.2 |
| §7.1, Anexo 02 | `StateStore.query_due`, `DueReconciler.reconcile_shard` | `test_due_index_query_returns_only_sparse_items_up_to_now`, `test_reconciler_ignores_admission_before_due`, `test_reconciler_ignores_unknown_projection_without_stopping_page` | T2.2 |
| §3, §7.1, §17 P-03 (parcial) | `OutboxPublisher` | `test_reconciler_republishes_unfinished_delivery_and_applies_local_effect_once`, `test_outbox_recovers_expired_claim_after_queue_failure`, `test_outbox_returns_retry_when_delivery_precedes_publish_confirmation`, `test_local_effect_can_complete_after_failed_republication_lease_expires` | T2.2 |
| §7.1 | `OutboxPublisher.complete_effect` | `test_local_effect_applies_once_when_two_deliveries_race` | T2.2 |
| §7.1, §7.2, §8, §11 | Republicación fiscal con retraso, permisos por cola y correlación de consumo y diferimiento | `test_slot_deferral_is_redriven_after_its_retry_delay_without_the_reconciler`, `test_deferral_keeps_reconciler_as_fallback_after_the_scheduled_delivery`, `test_standard_queues_have_visibility_batch_failure_and_dlq`, `test_p14_waiting_for_a_slot_keeps_the_following_number_out`, `test_consume_retries_if_progress_was_not_persisted` | Issue #38 |
| §2, §2.2, §6.2, §7.2 | Esquema ATS y firma de retención en fixture; valores y bytes de familias existentes | `test_withholding_ats_schema_and_xades_signature`, `test_credit_note_admission_digest_and_xml_keep_original_contract`, `test_invoice_admission_key_digest_xml_and_replay_keep_original_contract` | T3.5 · parte 1 |
| §2, §2.2, §4.1, §6, §6.2, §7.2, §7.3, §9 P-07 | Admisión ATS 2.0.0 por la ruta M2M, replay, perfil por emisor y ambiente, serie y firma 07 | `test_withholding_ats_schema_and_xades_signature`, `test_withholding_is_rejected_with_403_when_profile_disables_it`, `test_credit_note_family_gate_preserves_its_disabled_code`, `test_withholding_replays_the_same_committed_admission`, `test_withholding_claims_and_signs_through_the_shared_worker`, `test_withholding_gate_is_scoped_to_issuer_and_environment`, `test_withholding_rejects_unsupported_or_invalid_inputs`, `test_withholding_accepts_supported_inputs`, `test_withholding_accepts_the_continental_date_after_midnight`, `test_credit_note_route_uses_the_existing_m2m_write_scope` | T3.5 · parte 2 |
| §2, §9, §10.2, §10.5 | RIDE con nombres de sustento e impuesto, etiqueta del total según familia y envío al destinatario de admisión | `test_withholding_ride_lists_each_support_and_total`, `test_withholding_template_uses_profile_title_and_total`, `test_withholding_is_delivered_by_the_shared_worker` | T3.5 · parte 3 |
| §2, §4.1, §6.2, §7.2, §9 P-05 | Redondeo y corrección del 07 con clave original, control de identidad y perfil | `test_withholding_accepts_supported_inputs`, `test_withholding_correction_reissues_with_the_same_access_key`, `test_withholding_correction_requires_the_family_gate`, `test_withholding_correction_preserves_policy_and_identity` | T3.5 · parte 3 |
| §7.1, §7.3, §8, §11 | Registro y envío en una ejecución, manejo de entrega antes de confirmar publicación | `test_signed_document_is_sent_in_the_same_pass_that_registers_the_attempt`, `test_consume_reprocesses_a_message_delivered_before_publication_was_confirmed` | Issue #59 |
| §7.1, §8, §11 | Visibilidad acotada para el primer consumo de una publicación pendiente | `test_consume_shortens_visibility_of_a_first_pending_delivery`, `test_sqs_message_visibility_uses_the_event_source_queue_url` | Issue #59 · hallazgo 5 |
| §4.1, §7.4 | `AdmissionState.abandon` | `test_reconciler_never_deletes_reservation_owned_by_another_admission` | T2.2 |
| §1.1 | `AdmissionState.pending`, `OutboxIntent.read` | `test_reconcilers_skip_records_from_another_environment` | T2.2 |
| Anexo 01 §A4 | `AdmissionRecordState.apply`, `ReservationState.apply`, `AdmissionState`, `OutboxPublisher`, `SeriesTurnState.apply`, `GapResolutionState.apply` | `test_activation_rejects_an_undeclared_reservation_transition`, `tests/acceptance/test_outbox_reconciliation.py` y `tests/acceptance/test_series_turn.py` | T2.3 |
| §7.1, §7.2, §13 | `InvoiceRequest`, `AdmissionState.activate`, `InitializeSeries`, `SeriesTurnWorker` | `test_initialize_series_is_idempotent_and_rejects_a_different_cut`, `test_turn_waits_with_series_not_initialized_and_continues_after_initialization`, `test_hold_expiry_keeps_order_hold_when_previous_number_is_admitted` | T2.3 |
| §6.1, §7.2, §17 P-14 (c) | `SeriesTurns`, `ResolveSeriesGap`, `GapResolutionHandler`, `SeriesClaims` | `test_hold_expiry_opens_gap_when_previous_number_is_not_admitted`, `test_skip_and_continue_voids_number_and_later_arrival_conflicts`, `test_gap_resolution_replays_same_id_and_rejects_changed_content`, `test_transmit_out_of_order_is_rejected_in_pilot`, `test_gap_resolution_resumes_an_immutable_void_after_write_conflict`, `test_predecessor_taking_turn_closes_a_gap_before_erp_resolution`, `test_successive_gaps_publish_distinct_missing_numbers`, `test_skip_rejects_a_non_opaque_erp_reference` | T2.3 |
| §7.2, §17 P-14 (a)(d) | `SeriesTurns`, `SeriesClaims`, `ReleaseSeriesTurn` | `test_p14_waiting_for_dispatch_slot_keeps_the_following_number_out`, `test_p14_decreasing_issue_date_reports_date_order_violation`, `test_adjudication_resumes_the_same_claim_after_write_conflict`, `test_duplicate_cannot_claim_before_the_indexed_document` | T2.3 |
| §6.1, §7.2 | `SeriesTurns._wait`, `SeriesTurns._open_gap`, `ResolveSeriesGap` | `test_conflicted_predecessor_opens_gap_for_erp_decision`, `test_wait_restarts_the_hold_window_before_reporting_the_gap_again`, `test_gap_resolution_for_another_sequential_returns_gap_not_open`, `test_skip_with_new_id_rejects_a_void_left_by_another_resolution` | T2.3 · revisión |
| §7.2 | `ReleaseSeriesTurn.execute`, `TurnReceipt.advances_series` | `test_release_ignores_a_receipt_that_does_not_advance_the_current_attempt` | T2.3 · revisión |
| §2, §7.2 | `AccessKey`, `SeriesTurns._take`, `SriInvoiceXml`, `SignInvoice` | `test_number_claim_persists_access_key_and_enqueues_the_next_step`, `test_interrupted_claim_leaves_no_access_key`, `test_signing_retry_reuses_the_persisted_access_key`, `test_popular_business_profile_fails_closed_before_signing` | T2.4 |
| §1.1, §9, §17 P-07 (certificados) | `ScopedXmlSigner`, `AwsCertificateStore`, `create_certificate_access` | `test_signer_rejects_an_environment_mismatch`, `test_signer_rejects_cross_issuer_document_before_reading_certificate`, `test_signer_checks_active_version_and_fingerprint_on_a_warm_instance`, `test_certificate_access_policy_binds_reads_and_decrypt_to_signer_session_tags` | T2.4 |
| §7.3 | `SignedInvoiceArchive` | `test_signing_recovers_archived_evidence_without_a_new_signature` | T2.4 |
| Anexo 01 §A1, §2 | `InvoiceRequest.from_payload`, `canonicalize_invoice`, `InvoiceBody` | `test_invoice_hash_canonicalizes_civil_date_and_fiscal_decimals`, `test_unrenderable_invoice_is_rejected_before_the_turn` | T2.4 |
| §3, §7.3, §9 | `SignerHandler`, `LambdaXmlSigner`, `verify_signature`, `AwsCertificateStore` | `test_worker_invokes_the_signer_through_its_serialized_function_boundary`, `test_signing_does_not_complete_a_tampered_archived_invoice`, `test_certificate_store_does_not_accept_a_plaintext_parameter`, `test_signer_rejects_a_mismatched_schema_version_before_reading_certificate` | T2.4 |
| §8, §9, §17 P-07 (certificados) | `ScopedXmlSigner`, `SigningRequest` | `test_signer_refuses_a_certificate_that_is_not_active`, `test_signer_rejects_a_request_outside_the_document_binding`, `test_signer_reuses_certificate_material_while_the_profile_is_unchanged` | T2.4 · revisión |
| Anexo 01 §A4 | `SignInvoice.prepare` | `test_popular_business_profile_fails_closed_before_signing` verifica `SigningBlocked` y conserva `NUMBER_CLAIMED` | T2.4 · revisión |
| §4, §7.1, §7.2, §7.3 | `SignInvoice`, `DispatchInvoice`, `DispatchCompletion`, `ReleaseSeriesTurn.prepare`, `AttemptJournal` | `test_signed_document_enqueues_dispatch_in_the_signing_transaction`, `test_received_result_releases_the_turn_and_wakes_the_next_number_atomically`, `test_classified_return_advances_the_series_once`, `test_return_with_an_unknown_or_registered_key_code_keeps_the_turn_in_reconciling`, `test_crash_while_waiting_for_a_slot_resumes_the_same_attempt`, `test_completed_attempt_returns_its_slots`, `test_reconcile_codes_keep_the_turn_even_with_other_returned_codes`, `test_result_does_not_move_a_turn_frozen_during_the_call`, `test_uninterpretable_receipt_emits_unclassified_return`, `test_dispatch_does_not_send_bytes_whose_digest_differs_from_the_revision`, `test_dispatch_does_not_send_a_revision_repointed_after_its_request` | T2.5 |
| §5.1, §7.3, §17 P-04, P-14(a)(b)(e) | `SoapReceiver`, `ReturnCode`, `DispatchInvoice` | `tests/acceptance/test_soap_dispatch.py` (incluye el código 65 en `test_classified_return_advances_the_series_once`), `test_receiver_opens_an_isolated_connection_per_call`, `test_received_receipt_with_messages_is_uncertain` | T2.5 |
| §7.1, §8, §13.2 | `SoapLimiter`, `StateCondition.less_than` | `tests/unit/test_soap_limiter.py`, `test_acquire_refuses_a_stale_or_blocked_attempt`, `test_acquire_does_not_take_a_slot_that_a_stale_read_reported_free`, `test_bulk_lane_leaves_the_reserved_slot_when_rate_is_available` | T2.5 |
| §3, §4, §7.1 | `DispatchCompletion`, `OutboxPublisher`, `AuthorizationPoller._mark_pending` | `test_reception_result_enqueues_authorization_in_the_completion_transaction`, `test_classified_return_does_not_enqueue_authorization`, `test_authorization_is_published_with_delay_only_to_its_queue`, `test_first_poll_checks_snapshot_before_marking_pending`, `test_received_document_without_match_moves_to_reconciling` | T2.6 |
| §5.1, §17 P-04 | `AuthorizationSchedule`, `AuthorizationPoller` | `test_two_hours_without_match_alerts_once_and_never_resends`, `test_escalation_keeps_polling_hourly_and_retains_the_turn`, `test_poll_cannot_overwrite_a_marker_written_during_its_transaction`, `test_marked_document_keeps_rescheduling`, `test_backoff_polls_again_exactly_at_the_alert_time` | T2.6 |
| §7.2, §7.3 | `AuthorizationArchive`, `AuthorizationPoller._complete`, `ReleaseSeriesTurn.prepare` | `test_persisted_authorization_is_replayed_and_turn_only_advances_if_held`, `test_turn_frozen_during_authorization_blocks_the_result`, `test_result_checks_snapshot_inside_transaction`, `test_saved_evidence_must_match_its_digest_and_signed_revision`, `test_no_authorization_for_held_revision_advances_without_retransmitting` | T2.6 |
| §1.1, §5.1, §7.3, §8 | `AuthorizationClassifier`, `SoapAuthorizer`, `SoapLimiter` | `test_authorization_is_classified_for_the_signed_revision`, `test_incomplete_or_ambiguous_authorization_is_unclassified`, `test_unclassified_authorization_emits_its_metric`, `test_authorization_transport_failure_opens_its_circuit`, `tests/unit/adapters/test_soap_authorizer.py`, `test_poller_waits_thirty_seconds_then_doubles_without_reusing_receipt_slots`, pruebas de T2.5 en `tests/unit/test_soap_limiter.py` | T2.6 |
| §6.1, §17 P-11 | `ChangeFeed.changes`, `append_feed` | `test_p11_returns_exact_suffix_at_digit_boundaries`, `test_p11_requery_after_empty_page_delivers_concurrent_suffix`, `test_feed_refuses_to_skip_a_gap`, `test_staged_feed_write_cannot_cross_a_generation_change`, `test_grouped_turn_events_leave_head_on_the_last_sequence`, `test_has_more_is_false_on_the_final_page`, `test_first_feed_writers_cannot_both_commit` | T2.7 |
| §6.1 | `FeedCursor`, `FeedHead`, `FeedHandler` | `test_cursor_is_bound_to_issuer_and_environment`, `test_changed_cursor_signature_is_rejected`, `test_generation_and_retention_floor_invalidate_old_cursors`, `test_expired_events_require_snapshot`, `test_retention_also_applies_to_legacy_events_without_ttl`, `test_http_resync_returns_410_and_snapshot_is_issuer_scoped`, `test_feed_http_contract_maps_each_refusal` | T2.7 |
| §6.1 | `ChangeFeed.snapshot`, proyección `DOC#` dentro del feed | `test_snapshot_pages_share_one_cut_and_replay_concurrent_changes`, `test_snapshot_replays_concurrent_insert_behind_its_page_boundary`, `test_old_feed_without_a_projection_cannot_return_a_partial_snapshot`, `test_generation_change_during_a_read_requires_resync` | T2.7 |
| §6.1, §7.2 | `SeriesTurns`, `ResolveSeriesGap`, `append_feed` | `test_snapshot_and_replay_clear_gap_when_document_returns_to_order_hold`, `test_successive_gaps_publish_distinct_missing_numbers`, `test_repeated_wait_does_not_publish_a_second_order_hold` | T2.7 |
| §10.1, §10.5, P-13 | `DeliverNotice`, `DeliveryJournal`, `SesEmailSender` | `test_ses_ambiguous_failure_is_recorded_and_replay_never_resends`, `test_calibrated_reconciliation_permits_only_one_marked_retry`, `test_issuer_reputation_hold_prevents_switching_to_brevo` | T2.8 |
| §1.1, §10.2, §10.3, P-13 | `GuardedEmailSender`, `DeliveryWorker`, `InvoiceRide` | `test_dev_outside_allowlist_uses_only_simulator`, `test_certification_allowlist_cannot_authorize_a_different_issuer`, `test_deferral_has_one_separate_feed_event_and_resumes_after_recharge`, `test_signed_invoice_without_email_archives_a_physical_ride` | T2.8 |
| §10.4, §10.6, P-12(a)(c)(d) | `EmailIngress`, `SuppressionStore`, `SuppressionReplay`, `SuppressionBarrierReconciler` | `test_complaint_after_empty_count_before_reopen_already_blocks_recipient`, `test_persisted_complaint_blocks_both_providers_until_retry_applies`, `test_ses_checks_suppression_again_after_loading_attachments`, `test_sealed_webhook_persists_without_attempt_row_in_destination_table`, `test_barrier_without_object_stays_blocked_and_marks_manual_review_once` | T2.8 |
| §10.4, §10.6, P-13 | `EmailEventHandler`, `DeliveryAttemptIndex`, `SsmEmailControl`, `ObjectStore.list_prefix` | `test_ingress_rejects_event_from_another_environment`, `test_authenticated_brevo_complaint_correlates_to_its_attempt_and_remains_suppressed`, `test_control_failure_after_cache_expiry_keeps_both_providers_closed`, `test_prefix_pages_only_return_matching_immutable_references` | T2.8 |
| §10.1, §10.5, invariantes 10 y 13 | `DeliverNotice`, `GuardedEmailSender`, `DeliveryJournal`, `SesEmailSender` | `test_one_issuer_on_hold_does_not_stop_email_of_other_issuers`, `test_throttled_ses_send_is_not_left_uncertain_and_reaches_a_provider_later`, `test_confirmed_rejection_only_retries_throttling_with_one_unmarked_attempt`, `test_existing_attempt_marker_prevents_a_second_send`, `test_started_attempt_waits_its_lease_then_settles_uncertain_without_sending`, `test_possible_duplicate_waits_the_calibrated_window`, `test_event_resolving_original_attempt_cancels_marked_retry`, `test_ses_sender_requires_sdk_retries_disabled`, `test_delivery_journal_rejects_foreign_or_tampered_evidence`, `test_deferred_successor_of_a_throttled_attempt_resumes_after_recharge` | T2.8 · revisión |
| §10.4, §10.6, invariante 8 | `EmailIngress`, `SuppressionStore`, `SuppressionBarrierReconciler`, `SuppressionReplay`, `EmailEventHandler`, `DeliveryAttemptIndex` | `test_complaint_for_attempt_missing_from_table_still_blocks_recipient`, `test_provider_selection_respects_restore_and_per_provider_enablement`, `test_applied_event_never_reopens_a_barrier`, `test_second_barrier_cannot_replace_a_pending_one`, `test_apply_requires_the_pending_barrier_of_the_same_event`, `test_reconciler_ignores_active_or_not_yet_due_barriers`, `test_barrier_without_object_stays_blocked_and_marks_manual_review_once`, `test_replay_rejects_evidence_of_another_environment_or_key`, `test_transient_ses_bounce_does_not_suppress`, `test_brevo_checks_suppression_again_after_loading_attachments`, `test_ses_notification_from_another_topic_is_rejected`, `test_handler_rejects_events_of_another_environment`, `test_event_must_match_its_attempt_provider_and_recipient`, `test_event_before_outcome_commit_is_retried`, `test_brevo_event_of_another_environment_is_rejected_even_with_matching_attempt`, `test_concurrent_event_cannot_overwrite_a_newer_delivery_status` | T2.8 · revisión |
| §4.1, §10.2, §10.3, §10.5 | `InvoiceRequest`, `DeliveryWorker`, `DeliverySource`, `GuardedEmailSender`, `AuthorizationPoller` | `test_authorized_notice_waits_for_initial_outcome`, `test_authorized_notice_is_skipped_when_initial_used_authorized_evidence`, `test_sent_or_stale_deferred_notice_leaves_the_queue`, `test_journal_bound_to_another_intent_is_not_sent`, `test_delivery_ignores_header_of_another_issuer_or_revision`, `test_authorized_evidence_digest_mismatch_blocks_delivery`, `test_authorized_document_uses_authorized_variant_with_or_without_recipient`, `test_no_authorization_for_held_revision_advances_without_retransmitting`, `test_uncertain_ses_opens_circuit_and_diverts_new_sends_to_brevo`, `test_provider_changed_between_selection_and_submit_is_not_used`, `test_brevo_credit_is_reserved_once_per_attempt_and_conditionally`, `test_deferral_fails_when_fiscal_state_changes_concurrently`, `test_ride_with_altered_digest_tag_is_rejected`, `test_admission_rejects_malformed_delivery_email` | T2.8 · revisión |
| §4.1, §7.1, §7.2, §9, §17 P-10 | `AdmissionJournal`, `AdmissionState`, `SeriesTurns` | `test_admission_persists_the_same_client_in_the_header_and_recovery_anchor`, `test_blocked_client_is_retried_before_taking_the_turn`, `test_missing_client_binding_blocks_without_claiming`, `test_revocation_does_not_strand_an_already_written_claim` | T2.9 |
| §9, §17 P-07 y P-10 | `M2mHandler`, `TokenClaims`, `ClientAccess`, `ScopedXmlSigner` | `test_document_routes_hide_cross_issuer_existence`, `test_feed_routes_deny_other_issuer`, `test_signer_checks_active_version_and_fingerprint_on_a_warm_instance`, `test_token_validation_contract`, `test_each_route_requires_its_scope`, `test_gateway_claims_are_required_even_when_headers_supply_a_client`, `test_expired_profile_cache_is_not_reused_when_strong_read_fails` | T2.9 |
| §1.1, §17 P-06 | Generación fiscal fijada y aislamiento de destinos | `test_certification_bulk_intent_stays_in_certification_after_promotion`, `test_previous_generation_production_work_cannot_sign_dispatch_or_authorize` | T3.4 · simulación local |
| §1.1, §9, §10.4, §11 | `check_pilot_template` | `test_pilot_preflight_identifies_disabled_release_components`, `test_pilot_preflight_requires_the_mapping_of_the_expected_function` | #259 |
| §10.3, §10.5 | `NoticeEmailTemplate` | `test_credit_note_email_uses_the_published_template` | #259 |
| §9, §10.5 | `delivery_notice_fields` | `test_codelabs_email_states_the_authorization_progress` | #259 |
| §6, §9, §17 P-10 | `M2mHandler`, `DownloadUrls`, `BatchUploads` | `test_signed_url_lifetime_includes_authorization_reads` | #259 |
| §10.1, §10.4, invariante 12 | `GuardedEmailSender` | `test_missing_ses_sender_requires_an_available_fallback` | #259 |
| §6, §9, §17 P-10, invariante 10 | `M2mHandler`, `DownloadUrls`, `S3DownloadUrlSigner` | `test_blocking_denies_new_download_despite_warm_api_cache`, `test_download_refuses_when_artifact_lookup_consumes_full_lifetime`, `test_download_bypasses_warm_issuer_permission_cache`, `test_authorized_download_only_uses_the_current_revision`, `test_s3_presigns_the_exact_version_without_response_caching` | T2.9 |
| §9, §10.3, §10.6 | `DeliveryWorker`, `DeliverySource`, `DownloadUrls` | `test_authorized_ride_archived_without_recipient`, `test_ride_selection_never_falls_back_after_definitive_result`, `test_ride_with_invalid_digest_is_not_presigned` | T2.9 |
| §4.1, §7.1, §9, §17 P-10 | `AdmissionJournal.anchor`, `ClientAccess.profile`, `SeriesTurns` | `test_post_recovers_same_document_after_interruption`, `test_client_without_profile_blocks_without_claiming`, `test_client_check_failure_retries_with_its_own_metric` | T2.9 · revisión |
| §1.1, §9, §17 P-07, invariante 10 | `M2mHandler`, `TokenClaims`, `DownloadUrls` | `test_document_routes_hide_cross_environment_existence`, `test_token_validation_contract`, `test_blocking_denies_new_download_despite_warm_api_cache`, `test_internal_value_error_is_not_reported_as_bad_request`, `test_encoded_blank_issuer_is_reported_as_bad_request`, `test_download_signer_failure_emits_metric_and_safe_structured_log` | T2.9 · revisión |
| §4.1, §6.2, §8, §9 | `InvoiceSizeGuard`, `AdmissionService`, `LambdaXmlSigner` | `test_admission_rejects_invoice_whose_xml_exceeds_limit`, `test_worst_case_signer_envelopes_fit_lambda_limit` | T2.10 |
| §5.1, §7.3, §9 | Simulador SOAP, `S3ReceiptObjects` | `test_simulator_authorization_returns_the_exact_received_comprobante`, `test_simulator_receipt_bucket_is_private_versioned_and_short_lived`, pruebas de timeout y repetición en `tests/unit/simulators/test_sri.py` | T2.10 |
| §3, §5.1, §8, §9 | `Stage2Stack`, `DynamoStateStore`, `S3ObjectStore`, `FairQueue` | `test_synthesized_dispatch_timeout_is_strictly_below_send_lease`, `test_standard_queues_have_visibility_batch_failure_and_dlq`, `test_runtime_and_versioned_downloads_are_scoped`, `test_dynamo_forwards_condition_alternatives_as_atomic_update`, `test_dynamo_preserves_disjoint_query_consistency_and_due_cursor`, `test_object_store_writes_conditionally_and_reads_the_same_version`, `test_sqs_fair_queue_publishes_only_ids_and_preserves_delay` | T2.10 |
| §9, §11 | `create_pilot_api`, `monitor_m2m`, `create_alarms` | `test_dev_m2m_uses_default_stage_scopes_and_issuance_while_prod_cannot_issue`, `test_existing_management_trail_records_tokens_without_another_trail`, `test_cloudtrail_event_pattern_counts_only_successful_dev_client_credentials`, `test_combined_alarm_fires_on_any_of_its_signals` | T2.10 |
| §11 | `M2mEvents` y `M2mBasicEvents` mutuamente excluyentes para emisión M2M | `test_cloudtrail_event_pattern_counts_only_successful_dev_client_credentials`, `test_existing_management_trail_records_tokens_without_another_trail` | Issue #54 |
| §4.1, §6.2, §8, §9 | `AdmissionService._admit`, `InvoiceSizeGuard`, `LambdaXmlSigner`, handler de firma | `test_replay_of_admitted_invoice_is_not_rejected_by_admission_guard`, `test_admission_rejects_invoice_whose_xml_exceeds_limit`, `test_admission_rejects_an_xml_profile_that_is_not_enabled`, `test_lambda_xml_signer_rejects_large_request_before_invoking`, `test_signer_handler_rejects_large_response` | T2.10 · revisión |
| §4.1, §6.1, §7.1, §7.3 | `DynamoStateStore`, `StateExpression`, `S3ObjectStore` | `test_dynamo_get_strong_requests_consistent_read`, `test_dynamo_translates_transaction_cancellation`, `test_dynamo_less_than_condition_is_strict`, `test_object_store_translates_conditional_put_errors`, `test_object_store_distinguishes_missing_objects_from_access_denial`, `test_object_store_routes_evidence_by_prefix`, `test_simulator_authorization_returns_the_exact_received_comprobante` (objeto alterado en la misma versión) | T2.10 · revisión |
| §3, §8, §9, §11 | `Stage2Stack`, `wire_queues`, `create_alarms`, `monitor_m2m`, `wire_mail` | `test_certification_and_production_workloads_are_disabled`, `test_standard_queues_have_visibility_batch_failure_and_dlq`, `test_stage2_roles_follow_least_privilege`, `test_existing_management_trail_records_tokens_without_another_trail`, `test_production_has_twelve_alarms_that_notify_operations`, `test_operations_topic_allows_cloudwatch_to_publish_encrypted`, `test_combined_alarm_fires_on_any_of_its_signals` | T2.10 · revisión |
| §8, §9, §11 | `intent_batch.consume` | `test_consume_retries_if_progress_was_not_persisted`, `test_consume_ignores_a_message_from_another_issuer`, `test_consume_reports_exception_as_a_batch_failure` | T2.10 · revisión |
| §10.2, §17 P-13 | `GuardedEmailSender`, `BrevoReconciliation`, `BrevoAccountBalance` | `test_reconciliation_discards_snapshot_after_concurrent_reservation`, `test_reconciliation_subtracts_recent_reservations`, `test_reconciliation_refills_after_provider_reset`, `test_reconciliation_ignores_sms_and_invalid_plans`, `test_reconciliation_without_key_leaves_balance`, `test_brevo_balance_port_contract`, `test_no_brevo_credits_keeps_email_deferred`, `test_zero_brevo_balance_defers_mail_without_blocking_fiscal_admission` | T2.11 |
| §9, §10.2 | `M2mHandler`, `DeliveryCapacity` | `test_capacity_bands`, `test_capacity_never_exposes_balance`, `test_capacity_unknown_issuer_is_identical_to_forbidden`, `test_capacity_reports_suspended_issuer` | T2.11 |
| §10.1, §10.4 | `DeliveryAttemptIndex`, `EmailIngress`, `MailReputation` | `test_reputation_counts_are_order_and_duplicate_independent`, `test_late_event_counts_in_attempt_cohort`, `test_unbound_event_never_counts`, `test_issuer_is_suspended_only_above_thresholds`, `test_count_failure_after_s3_is_retried_without_double_count`, `test_reactivation_ignores_pre_reset_events`, `test_simulator_acceptance_counts_as_one_send` | T2.11 |
| §4.1, §10.1, §10.5 | `DeliverNotice`, `DeliveryJournal`, `GuardedEmailSender` | `test_suspended_issuer_defers_without_failover`, `test_suspension_written_before_send_blocks_send`, `test_deferred_notices_resume_in_order_after_reactivation` | T2.11 |
| §9, §11 | `wire_brevo_reconciliation`, `permit_data`, `create_alarms`, `create_pilot_api` | `test_certification_and_production_workloads_are_disabled`, `test_only_brevo_reconciler_can_read_brevo_api_key`, `test_production_has_twelve_alarms_that_notify_operations`, `test_dev_m2m_uses_default_stage_scopes_and_issuance_while_prod_cannot_issue` | T2.11 |
| §10.2, §17 P-13 | `GuardedEmailSender`, `BrevoReconciliation`, `DeliveryCapacity` | `test_reconciliation_subtracts_a_reservation_made_by_the_sender`, `test_capacity_bands` (saldo exacto para un documento) | T2.11 · revisión |
| §10.1, §10.4 | `MailReputation` | `test_concurrent_duplicate_event_counts_once`, `test_reactivated_issuer_is_not_resuspended_by_previous_counts`, `test_reputation_window_includes_day_29_and_excludes_day_30` | T2.11 · revisión |
| §10.1, §10.5 | `DeliveryJournal`, `DeliverNotice` | `test_suspension_written_before_send_blocks_send` (fila original única y cola vacía tras reanudar) | T2.11 · revisión |
| §9, §10.2 | `create_pilot_api` | `test_delivery_capacity_route_requires_documents_read_scope` | T2.11 · revisión |
| §4.1, §6.2, §9 | `LambdaInvoiceMapper`, `AdmissionService` | `test_mapped_invoice_replay_survives_an_unavailable_mapper`, `test_invoice_mapper_failure_or_issuer_denial_cannot_admit`, `test_authorized_second_client_uses_the_existing_invoice_path`, `test_canonical_mapper_cannot_change_the_invoice_business_identity`, `test_codelabs_mapper_is_private_and_only_the_dev_api_can_invoke_its_alias` | T2.13 |
| §9, §10.5 | `LambdaRideGenerator`, `RideArchive` | `test_ride_retry_returns_the_same_archived_version`, `test_ride_decoder_rejects_another_environment_or_issuer`, `test_ride_generator_only_accesses_fiscal_artifacts` | T2.14 |
| §4.1, §6.2 | `InvoiceRequest`, `AdmissionService` | `test_invoice_admission_key_digest_xml_and_replay_keep_original_contract` | T3.1 |
| §6, §9, §17 P-07 | `InvoiceHandler`, `prepare_credit_note` | `test_credit_note_rejects_disabled_or_ineligible_documents`, `test_credit_note_route_uses_the_existing_m2m_write_scope` | T3.1 |
| §4.1, §6, §7.2 | `prepare_credit_note`, `AdmissionJournal.payload`, `InvoiceHandler` | `test_credit_note_rejects_a_buyer_different_from_the_modified_invoice`, `test_credit_note_rejects_a_value_above_the_modified_invoice_total` | T3.1 · revisión |
| §6.2 | Reserva de negocio compartida entre familias | `test_credit_note_reusing_an_invoice_external_id_conflicts` | T3.1 · revisión |
| §2.2, §4.1, §7.2, §10.5 | `SriInvoiceXml`, `ScopedXmlSigner`, `InvoiceRide`, `DeliveryWorker` | `test_credit_note_admission_signs_and_delivers_through_shared_workers` | T3.1 |
| §4.1, §6, §7.5 | `HEADER` fiscal y reserva acumulada de nota de crédito | `test_credit_note_validates_against_the_header_after_the_admission_anchor_expires`, `test_credit_note_limit_is_atomic_when_two_admissions_compete`, `test_credit_note_reconciler_releases_an_abandoned_reservation_once` | T3.2 |
| §4.1, §6, §7.2 | Elegibilidad fiscal, bases históricas de IVA y liberación en CONFLICT | `test_credit_note_rejects_a_final_consumer_invoice`, `test_credit_note_rejects_a_tax_rate_absent_from_the_invoice`, `test_credit_note_limit_is_enforced_per_tax_rate_under_concurrency`, `test_credit_note_conflict_releases_its_reserved_amount_once` | T3.2 · N1, N2 y escenario 8 |
| §2.2, §7.3 | RUC de proveedor en familias 01 y 04 | `test_invoice_render_rejects_an_invalid_provider_ruc`, `test_invoice_admission_key_digest_xml_and_replay_keep_original_contract`, `test_credit_note_admission_signs_and_delivers_through_shared_workers` | T3.2 · N5 |
| §4.1, §7.5, §9, §10.5 P1 | Corrección y reentrega. Vencimiento lógico, integridad del origen, reanudación y replay | `test_source_payload_rejection_precedes_action_anchor`, `test_action_resumed_after_anchor_rechecks_source_window`, `test_source_payload_expiry_preserves_resolved_replay`, `test_combined_alarm_fires_on_any_of_its_signals` |
| §4.1, §6.2 y §17 P-09 | Corrección y replay por revisión | `test_correction_replay_returns_the_same_revision_with_same_and_new_idempotency_key`, `test_correction_with_changed_content_conflicts_on_correction_id`, `test_correction_cannot_change_access_key_sequential_or_issue_date`, `test_correction_is_rejected_when_the_profile_or_cause_is_not_enabled` | T3.2 |
| §5.1, §7.2, §7.3 y §17 P-05 | Permiso, exclusión de turno y revisión fiscal | `test_granted_turn_release_never_moves_next_to_dispatch`, `test_granted_turn_and_next_number_never_hold_the_turn_together`, `test_granted_turn_fails_closed_when_the_claim_belongs_to_another_document`, `test_series_cursor_stays_monotonic_across_ordinary_and_granted_turns`, `test_previous_revision_worker_cannot_sign_submit_authorize_or_deliver_after_a_correction`, `test_correction_of_1042_is_dispatched_after_1044_without_moving_the_cursor` | T3.2 |
| §5.1, §7.3, §10.5, §15 | Rechazo, cierre de expediente y rectificación | `test_nat_52_corrects_and_authorizes_with_its_original_key`, `test_closing_a_case_without_correction_releases_the_credit_note_reservation_once`, `test_deadline_alert_and_incident_use_the_first_rejection_and_do_not_block_correction`, `test_code_50_keeps_the_key_and_queries_before_a_second_send_could_return_43` | T3.2 |
| §4.1, §6, §7.2 | Activación de corrección y bases de IVA vigentes | `test_invoice_correction_replaces_the_vat_bases_of_the_previous_revision` | T3.2 · H2 |
| §7.2, §7.3, §17 P-05 | Permiso de firma y exclusión con un turno ordinario ya tomado | `test_signer_rejects_a_correction_revision_before_its_grant_is_held`, `test_granted_turn_waits_while_the_next_number_holds_the_turn` | T3.2 · H3 y H9 |
| §6, §7.2 | Auditoría de cierre y reserva de la nota ante una corrección incompatible | `test_closing_a_case_without_correction_releases_the_credit_note_reservation_once`, `test_credit_note_correction_cannot_change_amount_rates_or_modified_invoice` | T3.2 · H8 y C1 |
| §10.5 | `DeliveryWorker.process`, `RideArchive` | `test_ride_generation_failure_sends_once_after_retry` | Issue #27 · B3 |
| §9, §10.5 | `TemplateCatalog` interno | `test_save_draft_rejects_a_different_tenant`, `test_publish_and_rollback_are_isolated_by_issuer_and_channel`, `test_publish_rejects_unauthorized_or_stale_changes`, `test_save_draft_cannot_overwrite_a_revision`, `test_replaying_publication_preserves_the_recorded_generation` | T2.15 parcial |
| §9, §10.5 | `BrandedInvoiceLayout`, correo parametrizado y paquete de Codelabs | `test_codelabs_template_definitions_can_be_published_by_the_owner`, `test_codelabs_email_renders_amount_and_escapes_customer_name`, `test_codelabs_ride_renders_the_synthetic_invoice_with_brand_asset`, `test_codelabs_ride_paginates_a_long_payment_section` | T2.15 parcial |
| §7.3, §10.5 | Presentación fiscal del RIDE y propagación de la fecha informada por el SRI | `test_fiscal_authorization_time_is_distinct_from_local_recording_time`, `test_ride_decoder_accepts_an_existing_request_without_authorization_time` | T2.15 parcial |
| §1.1, §9, §10.1 | `GuardedEmailSender`, `SesEmailSender`, `wire_mail` | `test_dev_ses_uses_exact_issuer_recipient_and_does_not_fall_back_to_brevo`, `test_dev_ses_wires_only_the_delivery_worker_and_exact_identities`, `test_dev_ses_uses_transactional_sender_with_dev_subject_and_attempt_tags` | SES transaccional en dev |
| §9, §10.5 | Archivo y fijación de plantillas de correo y RIDE | `test_publish_archives_the_draft_and_its_brand_before_activation`, `test_archive_rejects_evidence_from_another_issuer_or_with_wrong_digest`, `test_ride_render_retry_preserves_the_original_template_after_publication_changes`, `test_email_pin_keeps_the_original_template_when_current_selection_is_unavailable` | T2.15 |
| §9, §10.5 | Publicación de dev autenticada por IAM | `test_template_publisher_requires_the_operator_role_from_iam_context` | T2.15 |
| §3 | Dependencias de dominio y aplicación | `test_domain_and_application_imports_respect_the_infrastructure_boundary` | T2.15 · auditoría |
| §9, §10.5 | Selección válida y archivo de candidatos con vínculo por revisión | `test_pin_rejects_invalid_evidence_before_writing`, `test_publish_recovers_from_an_orphaned_candidate_with_a_different_logo`, `test_rollback_preserves_an_inactive_legacy_revision_with_committed_evidence` | T2.15 · auditoría |
| §9, §10.5 | Recuperación del RIDE con catálogo no disponible | `test_ride_catalog_failure_recovers_only_an_existing_selection` | T2.15 · auditoría |
| §8, §10.5 | Margen de tiempo para reintentos y permiso de consulta histórica del publicador | `test_ride_invocation_leaves_the_delivery_time_to_retry`, `test_template_publisher_can_query_only_its_issuer_partition` | T2.15 · auditoría |
| §7.1, §9, §10.2 | Permisos de estado por acción y familia de claves | `test_table_access_scopes_workers_by_action_and_partition`, `test_delivery_role_can_record_the_first_deferral_in_one_transaction` | T2.10, T2.15 |
| §4.1, §6.2, §10.5, §17 P-03 y P-09 | Reentrega, expediente de anulación y exclusión con notas | `test_document_action_replays_after_thirty_days_with_same_and_new_transport_keys`, `test_redelivery_uses_the_pinned_authorized_revision_and_sends_once`, `test_cancellation_keeps_authorization_and_records_the_confirmed_result`, `test_cancellation_rejects_a_final_consumer_invoice`, `test_cancellation_reconciler_activates_committed_or_unlocks_abandoned_request`, `test_credit_note_and_cancellation_cannot_reserve_the_same_invoice`, `test_confirmed_credit_note_cancellation_releases_the_invoice_balance_once`, `test_second_cancellation_reference_is_rejected_when_a_case_is_already_recorded` | T3.3 · N3, N4 y escenario 10 |
| §4.1, §6.1, §7.1, §9, §10.4, §17 | Factura individual y contrato AWS de recuperación | Suite histórica de integración en dev y [resultado de T2.12](../reports/T2.12.md) | T2.12 |

### T3.6 · Guía de remisión

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §2, §2.2, §4.1 | Fechas, transportista, sustento, destinatario y cantidades antes de anclar | `test_guide_rejects_invalid_transport_before_anchor`, `test_guide_support_and_goods_contract`, `test_guide_uses_continental_midnight` |
| §6, §9 P-07 | Admisión, replay y aislamiento | `test_guide_gate_and_replay_are_scoped`, `test_credit_note_route_uses_the_existing_m2m_write_scope`, `test_dev_m2m_uses_default_stage_scopes_and_issuance_while_prod_cannot_issue` |
| §2, §7.2, §7.3 P-05 | Serie 06, XSD, firma, corrección y compatibilidad | `test_guide_signs_the_rendered_110_schema`, `test_guide_correction_keeps_key_and_checks_gate`, `test_withholding_xml_bytes_remain_unchanged` |
| §9, §10.3, §10.5 | RIDE y entrega sin importe | `test_guide_ride_describes_transport_and_goods`, `test_guide_delivery_shows_transport_start_without_currency` |

### T3.7 · Nota de débito

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §2, §4.1 | Referencia, comprador, IVA, aritmética y fecha local | `test_debit_rejects_invalid_input`, `test_debit_blocks_final_consumer`, `test_debit_continental_midnight` |
| §6, §9 P-07 | Puerta y replay | `test_debit_gate_and_replay`, `test_debit_checks_source_ownership_and_status` |
| §4.1, §6 | Reserva y cierre | `test_debit_rejects_cancellation_pending`, `test_debit_blocks_cancellation_until_closed`, `test_debit_reserved_during_cancellation_prevents_commit` |
| §2, §7.2, §7.3 P-05 | Firma, serie y corrección | `test_debit_signs_schema_and_series`, `test_debit_correction_keeps_key_and_checks_gate`, `test_guide_bytes_stay_unchanged` |
| §10 | Impresión y correo | `test_debit_ride_lists_reasons`, `test_debit_delivery_shows_total` |
| §4.1, §6, §7.2 | Liberación por devolución cerrada, conflicto de serie o anulación confirmada | `test_debit_closed_without_authorization_releases_the_invoice`, `test_confirmed_debit_cancellation_releases_the_invoice` |
| §4.1, §6 | Rechazo sin anclaje de facturas sin huella o contador y de correcciones que cambian la referencia o el importe | `test_debit_rejects_invoice_without_debit_snapshot`, `test_debit_correction_keeps_key_and_checks_gate[amount]`, `test_debit_correction_keeps_key_and_checks_gate[invoice]` |

### T4.4 · Carga temporal de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §3, §4.1, §6, §9 | Emisión sin admisión ni eventos, escritura condicional, sin registrar contenido ni URL | `test_batch_upload_only_issues_a_private_conditional_url`, `test_staging_signature_requires_if_none_match`, `test_signing_failure_hides_sensitive_details` |
| §3, §6, §9 | Aislamiento por cliente, emisor y ambiente, revocación, vigencia y configuración ausente | `test_staging_key_rejects_foreign_uploads`, `test_batch_upload_refuses_revoked_access_immediately`, `test_upload_expiry_counts_authorization_latency`, `test_missing_staging_bucket_fails_closed`, `test_each_route_requires_its_scope` |
| §7.5 | Expiración de la versión actual en `staging/` a los siete días | `test_foundation_lifecycle_matches_retention_table` |

### T3.8 · Liquidación de compra

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §1.1, §4.1, §9, §10.3 | Admisión en producción con el indicador del emisor y firma | `test_production_settlement_requires_its_gate`, `test_signer_accepts_production_settlement` |
| §6, §9 P-07 | Perfil y alcance por emisor | `test_settlement_gate_is_strict_and_scoped`, `test_credit_note_route_uses_the_existing_m2m_write_scope` |
| §2, §4.1, §6.2 | 03 · Domicilio obligatorio, solo 05/06, rechazo de RUC y campos de comprador sin anclaje (#81), causal, pagos, fecha local y replay | `test_settlement_policy_before_anchor`, `test_settlement_midnight_and_replay` |
| §2, §7.2, §7.3 P-05 | XSD, firma, serie, corrección e identidad previa | `test_settlement_schema_signature_series_and_ride`, `test_settlement_correction_preserves_identity`, `test_debit_xml_bytes_remain_unchanged` |
| §10.3, §10.5 | Entrega de XML y PDF o archivo físico | `test_settlement_uses_shared_delivery` |

### RIDE con plantilla de emisor · #97

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §9, §10.5 | Marca, autorización, información adicional, detalle y valores de las familias 03 a 07. Paginación y plantilla de la factura 01. | `test_branded_ride_keeps_the_family_details`, `test_codelabs_ride_paginates_a_long_payment_section` |

## Etapa 4 · Lotes

| Sección | Comportamiento | Evidencia |
|---|---|---|
| §4.1, §6.2, Anexo 01 A1–A3 · T4.1 | Forma, posición, lote en línea y manifiesto, hash independiente del origen y límites | `test_batch_inline_row_limit`, `test_batch_hash_is_ordered_and_independent_of_source`, `test_batch_rejects_invalid_envelope_or_rows`, `test_batch_requires_the_credit_note_reference_and_reason`, `test_batch_rejects_manifest_outside_row_limits`, `test_row_document_id_fixed_pair_matches_golden_vector` |
| §1.1, §4.1, §9 · T4.1 | Puerta de familia y aislamiento | `test_batch_enforces_family_gate_before_reading_rows`, `test_batch_defers_supplier_policy`, `test_batch_scope_isolates_transport_business_key_and_hash` |

### T4.2 · Reserva en línea de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §4.1 P-02(a), §7.5 | Reanudar con las filas y el contexto originales sin trabajo ni feed | `test_batch_reservation_resumes_original_anchor` |
| §6.2 P-02(c), §7.1 | Propiedad exclusiva de la referencia y del ID, sin TTL ni reserva por fila | `test_batch_reservation_supersedes_losing_anchor` |
| §6.2 | Impedir el cambio de referencia con el mismo transporte y hash | `test_batch_reservation_prevents_redirecting_transport_to_another_reference` |

### T4.22

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §8 | Corrección T4.22 | `test_single_issuer_slot_keeps_bulk_progress` |
| §8 | Reserva de caja por emisor | `test_slow_bulk_issuer_keeps_checkout_capacity_across_windows` |

### T4.3 · Decisión y activación

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §3, §4.1, §6, §6.1 | Admisión HTTP con una intención de importación, sin escribir en el feed | `test_batch_route_confirms_one_import_without_advancing_feed`, `test_batch_route_rejects_invalid_input_before_anchor` |
| §4.1 P-02(b,c), §6.2, §7.1 | Recuperar decisión, intercalar activadores y reproducir el resultado del ganador | `test_batch_activation_race_after_lost_response`, `test_batch_loser_replays_winner_without_activating_own_anchor` |
| §4.1, §6.2 | Vencimiento y cambio de propietario entre la reserva y la decisión | `test_batch_abandonment_expires_reservation_without_commit`, `test_batch_owner_change_blocks_commit_and_release` |
| §3, §4.1, §6.2, §7.5 | `ManifestAdmission`, `S3ObjectStore.copy_manifest`, `manifest_rows` | `test_manifest_line_over_limit_is_rejected_before_anchor`, `tests/unit/test_manifest_admission.py`, `tests/unit/adapters/test_manifest_store.py` | T4.5 |
| §4.1, §7.5, §13 | `ManifestAdmission.protect`, `extend_closed_manifest`, `S3ObjectStore.extend_retention` | `test_manifest_abandoned_after_protection_expires_with_its_retention`, `test_committed_manifest_expires_after_its_retention`, `test_batch_commit_after_due_is_rejected`, `tests/unit/test_manifest_retention.py`, `tests/unit/adapters/test_manifest_store.py` | T4.6 |

### T4.23

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §6.1 | Contención de feed | `test_feed_racing_pairs_have_contiguous_sequences_and_exact_counts` |

### T4.7 · Fuente y avance de la importación

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §4.1, §7.1 | Publicar una sola vez en la cola de importación del lote activado | `test_activated_batch_publishes_once_only_to_import_queue` |
| §4.1, §7.1, §7.5 | Reanudar desde el anchor o la versión fijada, aislar emisor y rechazar avance obsoleto | `test_import_resumes_only_the_activated_version` |
| §4.1, §7.1 | Rechazar ambiente ajeno y cabecera sin activar | `test_import_rejects_wrong_environment_and_inactive_header` |
| §4.1, §7.1, §7.5 | Controlar la publicación y cortar con 120 s de margen conservando la identidad del intento | `test_import_waits_for_publication_and_redrives_same_intent_at_margin` |
| §7.1, §7.5, §8 | Reanudar tras fallo antes o después del checkpoint y confirmar el avance final junto a DONE | `test_batch_import_recovers_across_checkpoint_without_repeating_rows`, `test_done_and_final_checkpoint_share_the_transaction`, `test_resume_rejects_a_row_owned_by_another_document` |

### T4.24

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §8 | Corrección T4.24 | `test_bulk_progress_excludes_checkout_and_unchanged_receipts` |
| §8, §10.4 | Protección del carril masivo | `test_bulk_progress_excludes_checkout_and_unchanged_receipts` |

### T4.8 · Filas, contadores y retención

| Sección | Comportamiento | Prueba |
|---|---|---|
| §4.1, §6.1, §6.2 | Transacción, replay cruzado, duplicado y conflicto | `test_batch_row_and_individual_route_share_external_id` |
| §4.1, §7.1 | Fallo de XML o tamaño previo a la numeración | `test_batch_validation_failure_stops_before_number_and_feed` |
| §7.1, §8 | Concurrencia y corrección posterior al cierre | `test_counter_transitions_reject_a_stale_writer_and_keep_first_close` |
| §7.5, §13 | Renovación, cierre y versión protegida | `test_open_manifest_renews_and_closes_once_after_last_checkpoint` |

### T4.25

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1–5, §17 | Recuperación de esperas previas | `test_expired_legacy_hold_recovers_once_without_an_extra_feed_event` |

### T4.9 · Despacho masivo

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §1.1, §4.1, §7.1, §7.2, §8, §17 P-06 | Importar en certificación después de la promoción, adjudicar y firmar en el carril de lote, recibir una sola vez, autorizar y formar los adjuntos sin admisiones por fila | `test_held_batch_imports_into_bulk_after_promotion_without_changing_environment` |
| §4.1, §7.2, §7.3 | Corrección con la misma clave, revisión propia y conservación del carril | `test_returned_bulk_row_uses_its_correction_anchor_and_keeps_the_lane` |
| §7.1, §7.2, §8 | Republicación del intento de lote con retraso sin pasar al carril interactivo | `test_delayed_bulk_row_is_republished_to_bulk_without_using_interactive` |
| §4.1, §7.5 | Lectura del rango de bytes de la versión fijada | `test_pinned_manifest_span_reads_only_the_selected_utf8_row` |

### T4.26

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §8, §17 P-15 | Corrección T4.26 | `test_bulk_ladder_pressure_limits`, `test_bulk_ladder_accepts_exact_limits_and_small_sample_exemptions` |
| §3, §8, §17 | Escalera de carga | `test_bulk_ladder_requires_a_clean_previous_step`, `test_bulk_wait_republishes_without_advancing_the_series` |

### T4.10 · Estado y filas

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §4.1, §7.1 | Ocultar el lote antes de COMMITTED y recuperar una activación pendiente sin repetir IMPORT | `test_batch_get_waits_for_commit_and_recovers_activation_once` |
| §6, §7.1 | Agregar contadores en lectura fuerte y marcar el cierre | `test_batch_get_sums_closed_shards` |
| §6, §9 P-07 | Aislar cliente, emisor y ambiente al consultar lotes y documentos con identificadores opacos | `test_batch_get_hides_foreign_context`, `test_document_get_handles_opaque_batch_and_individual_ids` |
| §6, §7.1, §9 | Cursor HMAC ligado al contexto y avance sobre páginas vacías tras filtrar en DynamoDB | `test_batch_items_cursor_preserves_filtered_position_and_context`, `test_dynamo_batch_filter_keeps_last_evaluated_key_on_empty_page` |

### T4.27

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §13 | Corrección T4.27 | `test_comparable_terminal_cost_subtracts_the_idle_baseline`, `test_cost_rejects_unclassified_components` |
| §13 | Costo comparable | `test_comparable_terminal_cost_separates_index_and_queue_retries` |

### T4.11 · Feed y conflictos

| Sección | Comportamiento | Prueba |
|---|---|---|
| P-08, §6, §7.2 | Conflicto de numeración tras el 202, consulta, fila, contadores y evento contiguo | `test_p08_batch_number_conflict_is_visible_after_acceptance` |
| P-08, §6.1, §7.1 | Detección de hueco y resincronización con código de conflicto en el snapshot | `test_p08_resync_preserves_the_conflict_code_after_a_feed_gap` |

### T4.28

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §17 P-15 | Repetición exclusiva | `test_load_requires_all_depths_on_every_queue`, `test_load_refuses_a_previous_batch_without_closure`, `test_load_requires_enabled_recovery_routes` |

### T4.12 · Infraestructura de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §3, §7.1, §8, §11 | Consumidor de IMPORT, concurrencia, fallos parciales, DLQ y republicación al carril correcto | `test_standard_queues_have_visibility_batch_failure_and_dlq[batch-importer]`, `test_import_has_bounded_concurrency_and_a_dead_letter_queue`, `test_import_intentions_can_be_published_and_resumed` |
| §3, §7.5, §9, §13 | Lectura por versión, retención por objeto, denegación de bypass, ciclo de vida sin etiquetas | `test_importer_reads_only_admissions_and_pinned_manifests`, `test_manifest_permissions_preserve_retention_without_tagging`, `test_manifests_expire_by_version_without_tags_or_governance_bypass`, `test_foundation_lifecycle_matches_retention_table` |
| §6, §9, §11 | Autorización de las cuatro rutas, carga temporal | `test_staging_is_scoped_and_batch_routes_require_jwt` |

### Bloque 4b · Recuperación e integridad de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §4.1, §7.1, §9 | H1. Escritura transaccional de IMPORT por API, activador y reconciliador | `test_batch_activation_roles_can_write_the_import_intent` |
| §1.1, §4.1, §7.1 | H2–H3. Una generación obsoleta, decisión abandonada o revisión distinta conserva la intención publicada sin importar | `test_production_import_rejects_a_stale_activation_generation`, `test_import_rejects_uncommitted_or_mismatched_header` |
| §6, §7.1, §7.5 | H4. El cierre requiere contadores coherentes y la consulta exige además cierre registrado | `test_batch_does_not_close_on_an_inconsistent_counter_view` |
| §1.1, §4.1, §7.1, §7.5 | H8. Identidad de la fila, ambiente, posición y longitud del rango del manifiesto | `test_row_move_rejects_a_header_bound_to_another_row`, `test_batch_lifecycle_ignores_another_environment`, `test_row_payload_rejects_a_header_with_another_position`, `test_manifest_range_rejects_a_short_response` |
| §4.1, §6.2, §7.1 | H9. La reserva individual pendiente impide avanzar hasta su abandono o confirmación | `test_batch_row_waits_for_a_pending_individual_reservation` |
| §4.1, §7.1, §7.5 | H10. Cerrar una devolución mueve la fila, ajusta los contadores y permite el cierre del lote | `test_closed_returned_row_counts_as_terminal_and_closes_the_batch` |

### T4.14 · Replay de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §4.1, §6.2, §7.1, §7.5, §17 P-09 | Conservar la referencia de negocio y la intención completada al vencer el transporte | `test_batch_replays_at_day_thirty_and_after_transport_expiry` |

### T4.16 · Presupuesto de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1, §7.5, §13.1, §13.2 | PUT de origen, retención, reutilización de pins y revisión de lote abierto | `test_batch_origin_writes_match_catalog_budget`, `test_open_batch_review_writes_only_the_due_header_every_five_minutes` |

### T4.13 · Frontera de lotes

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §4.1, §6.2, §7.1, §7.5, §17 P-02(a–c) | Cortes con consumidores, recuperación única y reserva exclusiva | `test_batch_cut_exposes_only_decided_work`, `test_batch_lost_response_activates_once`, `test_batch_competing_transports_materialize_only_the_winner`, `test_dev_recovers_committed_batch_without_client_retry` (preparada, pendiente de ejecución autorizada en dev) |

### T4.15 · Orden entre carriles

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1, §7.2, §7.3, §8, §17 P-14(a–e) | Exclusión por serie con importación e interacción de caja | `test_imported_slot_wait_preserves_order_and_control_capacity`, `test_import_restart_cannot_release_uncertain_turn_before_query`, `test_imported_r1_preserves_fiscal_identity_and_advances_once`, `test_imported_gap_requires_wait_or_a_void_before_dispatch`, `test_imported_decreasing_dates_conflict_regardless_of_arrival`, `test_late_correction_excludes_next_batch_row_and_preserves_cursor`, `test_dev_measures_mixed_series_with_attempt_evidence` (preparada, pendiente de ejecución autorizada en dev) |

### T4.17 · Ensayo de carga

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1, §7.4, §10.5, §17 P-03 | T5.9. Recuperación desde el diario de reentrega autorizada, expiración, DLQ, conciliación por intento y límite de un sucesor | `test_restore_authorized_redelivery_reconciles_lost_reply_by_attempt_tag`, `test_restored_redelivery_allows_only_one_marked_successor_without_evidence` |
| §3, §7.1, §7.2, §8, §13, §17 P-15 | Reinicio controlado, conteos por estado, trazabilidad, límites y medición de carga | `test_load_generator_spreads_unique_sequences_over_multiple_series`, `test_load_resumes_halfway_with_exact_counters_and_row_links`, `test_load_measurement_enforces_every_second_and_reports_budget_delta`, `test_dev_load_with_concurrent_cashier_and_halfway_restart` (preparada, pendiente de ejecución autorizada en dev) |
| §4.1, §9, §17 P-02 | Permisos transaccionales y preflight antes de escribir | `test_batch_role_simulation_requires_leading_keys_and_enclosing_operation`, `test_dev_batch_preflight_rejects_unbound_client_or_foreign_poller` (local), `test_dev_batch_roles_can_write_the_import_intent` (preparada, pendiente de ejecución autorizada en dev) |
| §7.3, §17 P-14 | R1 y recepción única. T4.15 demuestra orden, T4.17 mide rendimiento sostenido por serie con `seriesPerSecond` | `test_receipt_accepts_r1_and_requires_one_received_pair` |
| §6.1, §7.5 | Releer efectos tras un conflicto y conservar la continuidad del feed con dos importadores | `test_import_retries_a_row_after_a_concurrent_feed_write`, `test_concurrent_importers_keep_a_contiguous_checkpoint` |
| §7.1, §7.5 | Diferir solo con prefijo confirmado y conservar la intención si el avance es cero | `test_import_checkpoints_committed_rows_when_contention_persists`, `test_import_without_progress_fails_without_advancing_the_checkpoint` |
| §7.5, §17 P-15 | Cortar solo después de confirmar la fila objetivo | `test_load_halt_cuts_only_after_the_contended_row_commits` |
| §13.1 | Variantes efectivas del worker y costos del lote | `test_batch_delivery_budget_tracks_actual_notice_variants` |
| §7.2, §8, §13, §17 P-15 | Margen tras lectura, fuentes por segundo y concurrencia real | `test_import_stops_when_read_consumes_checkpoint_margin`, `test_load_telemetry_builds_metrics_from_window_sources`, `test_load_rejects_stalled_cashier_window_wrong_series_or_extra_reception` |
| §3, §9, §17 P-02 | Actualizar la API preserva los once identificadores desplegados y evita rutas duplicadas | `test_stage_two_upgrade_preserves_existing_route_identities` |
| §3, §4.1, §7.1 | T5.1. La admisión y los componentes compartidos no importan workers de lotes | `test_admission_and_shared_operations_do_not_depend_on_batch_workers`, `test_domain_and_application_imports_respect_the_infrastructure_boundary` |
| §3, §7.1, §8, §17 P-15 | Reinicio tras checkpoint en el montaje sintético aislado | `test_import_halt_requires_a_selected_dev_certification_run`, `test_import_halt_ignores_another_batch_with_matching_rows`, `test_load_restart_switch_exists_only_in_dev_with_context`, `test_load_resumes_halfway_with_exact_counters_and_row_links` |
| §7.4, §10.4, §17 P-12(a,b) | T5.10. Sellado del ingreso con correo pausado, drenaje y corte C1 por evento | `test_cutover_applies_lower_ulid_persisted_after_seal_and_prior_generations`, `test_complaint_after_sealed_count_blocks_both_providers_in_restored_table`, `test_cutover_rejects_unverified_target_and_partial_suppression_replay`, `test_ssm_transition_rechecks_current_value_and_requires_fresh_confirmation` |
| §7.4, §10.4, §10.5, §17 P-12(c,d) | T5.11. Corte C2, barrera posterior al corte, listas y reapertura por proveedor | `test_c2_repairs_an_interrupted_suppression_before_a_clean_pass`, `test_barrier_after_c2_blocks_ready_worker_until_reconciled`, `test_provider_requires_its_complete_list_and_merges_global_suppressions`, `test_only_the_provider_with_an_unresolved_attempt_stays_paused` |
| §7.4, §10.4 | Congelación, compuertas y reanudación del ensayo | `test_freeze_requires_pause_cache_drain_and_manual_evidence`, `test_restore_freeze_rejects_an_unsafe_ingress`, `test_restore_resumes_after_an_interruption_without_repeating_completed_steps` |
| §7.4–5 y §13 D4 | Ventana final, históricos, cierres tardíos, ausencias y eliminación por versión | `test_admission_sweep_preserves_the_final_window_and_deletes_versions`, `test_batch_origin_writes_match_catalog_budget`, `test_open_manifest_renews_and_closes_once_after_last_checkpoint` |
| §4.1, §6.2, §7.4.3 · T5.4 | Orden por emisor, ventanas de tiempo, páginas, reanudación, cambio de conteo y decisión ajena al digest | `test_restore_discovers_committed_windows_and_restarts_with_conditional_cursor`, `test_restore_inventory_rejects_a_count_change_during_freeze`, `test_resolution_rejects_decision_digest_that_differs_from_anchor` |
| §7.4.3, §7.5, §9 · T5.4 | Listado sin HEAD, ETag condicional, acceso restringido al coordinador y ciclo de vida de restores/ | `test_restore_listing_skips_head_and_matches_the_cursor_etag`, `test_inventory_policy_is_scoped_to_restore_coordinator`, `test_foundation_lifecycle_matches_retention_table` |
| §6.1, §7.1, §7.4 · T5.3 | Restauración aislada, inventario de la tabla nueva, prohibición de TTL y resincronización del feed | `test_restore_rotates_the_destination_feed_once_without_touching_the_source`, `test_restore_refuses_expiring_business_records`, `test_restore_gate_requires_the_complete_destination_inventory`, `test_restore_requires_the_original_point_when_the_destination_exists` |
| §4.1, §6.2, §7.4, §7.5, §17 P-02(d) · T5.5 | PITR antes y después de la reserva, activación única, identidad y contadores en individual, línea y manifiesto fijado. Rechazo de dueño, recurso o hash ajenos incluso en ACTIVE | `test_restore_activates_committed_admissions_once_without_client`, `test_restore_rechecks_active_reservation_before_advancing_cursor` |
| §4.1, §6.2, §7.2, §7.4, §17 P-02(e) · T5.6 | Abandono de A, recuperación de B y un avance de serie en tres variantes. Conservar SUPERSEDED, bloquear ante doble commit o ausencia de evidencia y comprobar dueño y estado al borrar | `test_restore_activates_the_committed_winner_after_abandonment`, `test_restore_preserves_superseded_owner_decision`, `test_restore_blocks_when_the_owner_cannot_be_released`, `test_restore_release_is_conditional_at_write_time`, `test_restore_owners_gate_rechecks_the_winner_without_repairing_it` |
| §5.1, §7.2–4, §17 P-05 · T5.7 | Serie restaurada antes del 1042, permiso pendiente en competencia con 1043, revisión autorizada y bloqueo ante evidencia incompleta | `test_restore_rebuilds_the_pending_correction_before_racing_the_next_turn`, `test_restore_reconciles_an_already_authorized_correction_as_done`, `test_restore_does_not_qualify_a_series_without_last_dispatch_evidence` |
| §6.2, §7.4, §17 P-09 · #259 | Anulación con resultado anterior o simultáneo a la solicitud. Una referencia huérfana impide finalizar la recuperación. | `test_restore_cancellation_result_requires_its_request`, `test_restore_note_cancellation_releases_balance_before_invoice_cancellation` |
| §6.2, §7.4, §17 P-09 · T5.8 | Día 30 y PITR, referencias de corrección, reentrega, anulación y dos variantes de lote. Replay con dos claves, rechazo de cambios y recuperación desde antes de la factura con evidencia fiscal | `test_document_references_replay_at_day_thirty_and_after_restore`, `test_batch_references_replay_at_day_thirty_and_after_restore`, `test_correction_restores_from_before_the_original_admission` |

### T4.21

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1, §8, §10.4 | Corrección T4.21 | `test_reconciliation_page_isolates_a_failing_record_and_keeps_it_due`, `test_reconciliation_page_serves_interactive_records_before_bulk_ones`, `test_invalid_checkpoint_restarts_the_pass_without_operator_repair`, `test_combined_alarm_fires_on_any_of_its_signals` |
| §7.1, §8, §10.4 | Reconciliación con avance persistente | `test_reconciliation_resumes_after_a_budget_without_chasing_new_due_records`, `test_failed_page_is_replayed_without_repeating_its_predecessor`, `test_late_owner_cannot_overwrite_a_newer_reconciliation_checkpoint`, `test_reconciliation_checkpoint_access_is_exclusive_and_environment_scoped` |

### T4.18 · Amplificación masiva

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1, §7.2, §8, §17 P-14 | Entrega demorada, recuperación única al vencer la publicación, espera sin recepción y despertar del sucesor tras liberar el turno | `test_bulk_wait_republishes_without_advancing_the_series` |

### T4.19 · Turnos de lote

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.2 | Corrección T4.19 | `test_guarded_hold_excludes_declared_cases`, `test_predecessor_index_reassignment_rejects_the_wait`, `test_conflict_wake_rejects_a_successor_that_changed_after_reading`, `test_conflict_wake_clears_the_delegation_marker` |
| §7.1, §7.2, §17 P-14 | Un solo sucesor en espera periódica en el tramo contiguo, llegada directa e inversa y replay sobre DONE | `test_contiguous_bulk_waits_leave_only_the_first_successor_polling` |
| §7.2, §17 P-14 | Hueco remoto y conflicto por fecha conservan la alerta al ERP | `test_distant_bulk_gap_keeps_the_first_watcher_of_each_run`, `test_bulk_conflict_wakes_the_next_row_to_report_the_missing_number` |
| §1.1, §7.1, §7.2 | Condiciones de escritura, propiedad del número y límites de generación, cliente y lote | `test_bulk_wait_cannot_commit_after_a_concurrent_change`, `test_non_owner_of_a_bulk_number_does_not_delegate_its_wait`, `test_bulk_wait_keeps_its_retry_across_context_boundaries` |
| §7.4, §17 P-05 | El avance del cursor restaurado reactiva una fila en espera una sola vez | `test_restored_cursor_rearms_a_waiting_bulk_row_once` |
| §7.1, §7.2, §7.4, §17 P-05 | Cerrar una intención fiscal sustituida solo si la cabecera confirma la revisión superior del mismo emisor y ambiente dentro de la transacción | `test_restored_turn_finishes_only_the_superseded_revision`, `test_restored_turn_rechecks_the_superseding_header_at_commit`, `test_turn_without_proof_of_a_newer_revision_stays_retryable` |
| §7.1, §7.2 | Conflicto del titular con el primer vigilante activo durante dos ciclos | `test_conflict_does_not_duplicate_the_active_gap_watcher` |

### T4.20

| Sección | Comportamiento | Pruebas |
| --- | --- | --- |
| §7.1 | Corrección T4.20 | `test_intent_with_out_of_range_recovery_hints_uses_the_base_timer`, `test_interactive_recovery_keeps_the_base_publication_window`, `test_long_bulk_deferral_is_not_a_missed_delivery` |
| §7.1, §7.2, §8 | Recuperación gradual de envíos masivos | `test_bulk_recovery_backs_off_only_after_unconsumed_publications` |

### Guardas de retención y restauración

| Sección | Comportamiento | Pruebas |
|---|---|---|
| §7.4, §7.5, §12 | Aislamiento por grupo, métricas de operaciones efectivas | `test_admission_sweep_isolates_an_unexpected_object`, `test_admission_sweep_reports_deleted_and_extended_versions` |
| §7.4, §7.5 | Fecha terminal y retirada al corregir | `test_terminal_transitions_record_final_at`, `test_correction_clears_final_at` |
| §7.5, §9, §12 | Protección contra bypass, borrado exclusivo y réplica a 120 días | `test_admission_retention_cannot_be_bypassed`, `test_only_the_sweeper_deletes_admission_versions`, `test_replicated_admissions_outlive_object_lock_and_pitr` |
| §7.4, §7.5, §13 | Versiones sin decisión, abandono, sustitución y propietario inactivo | `test_admission_sweep_preserves_the_final_window_and_deletes_versions` |
| §4.1, §6.2, §7.4.3 | El escritor obsoleto conserva el avance ajeno | `test_stale_enumerator_cannot_advance_the_restore_cursor` |
| §7.1, §8, §10.4 | WATCH continúa tras una admisión ilegible del mismo shard y registra un único fallo sanitizado | `test_watch_page_isolates_a_failing_admission` |
| §8, §11 | Saturación por carril | `test_bulk_saturation_does_not_raise_the_interactive_alarm` |
| §6.1, §11 | Conflictos por escritura confirmada | `test_feed_writes_are_counted_only_after_commit` |
| §1.2, §9 | Política de inventario de Foundation por cuenta, sin permisos de vinculación | `test_execution_policy_covers_foundation_managed_policies` |
| §7.1, §8 | Cobertura y rotación de WORK y WATCH | `test_round_groups_cover_every_position_exactly_once`, `test_round_rotates_so_deferred_positions_run_first_next_minute` |
| §7.1, §8 | Plazo de grupo, cursor y liberación del lease | `test_round_defers_positions_after_the_deadline`, `test_window_stops_between_pages_at_the_deadline_and_releases_the_lease` |
| §7.1, §10.4 | Aislamiento de posiciones y eventos en vuelo | `test_round_isolates_a_failing_position_and_continues`, `test_legacy_position_event_reconciles_its_position` |
| §8, §11 | Concurrencia del reconciliador | `test_reconciler_fanout_fits_reserved_concurrency` |
| §7.1, §8, §10.4 | Reserva, rotación de WATCH y plazo por modo | `test_round_keeps_watch_progress_under_sustained_work`, `test_round_defers_positions_after_the_deadline` |
| §8 | Autopublicación limitada a seis funciones por ambiente | `test_only_self_redriving_functions_allow_recursive_loops` |
| §8 | Visibilidad breve sin acuse para RETRY en las recepciones 1 y 2 y para PUBLICATION_PENDING solo en la 1 | `test_consume_shortens_visibility_of_early_unpersisted_retries`, `test_consume_shortens_visibility_of_a_first_pending_delivery` |
| §7.3, §8 | Reaplicar el resultado tras un conflicto y liberar ambos espacios sin repetir SOAP | `test_feed_conflict_after_reception_resumes_without_resending` |
| §7.3, §8 | Publicación pendiente, conflicto en la segunda recepción y finalización en la tercera sin repetir SOAP | `test_feed_conflict_after_pending_publication_resumes_without_resending` |
| §4.1, §9 | Admisión gestionada, repetición histórica sin escrituras y rechazo de altas históricas | `test_admission_pins_managed_policy_and_replays_after_custody_change`, `test_historical_admission_replays_without_new_writes`, `test_admission_refuses_archived_custody_before_anchor` |
| §9 | Política del documento y del perfil antes de acceder al certificado. Verificación del contenido firmado contra el original | `test_signer_rejects_changed_or_invalid_custody_before_key_access`, `test_signed_invoice_requires_the_original_content_and_registered_certificate` |
| §4.1, §7.1, §9 | Propagación de la versión admitida del lote a la fila | `test_import_keeps_the_admitted_custody_version_on_each_document` |
| §7.4, §9 | Detención de la restauración ante divergencia de custodia entre el anchor y el encabezado | `test_restore_rejects_custody_different_from_the_committed_anchor` |
| §4.1, §7.5 | Reanudación del barrido de admisiones y paginación de versiones de S3 con ambos marcadores | `test_versions_resumes_admissions_and_follows_both_pagination_markers` |
| §4.1, §9 | Reserva condicional contra el perfil y la huella | `test_pause_between_read_and_reservation_prevents_stale_write`, `test_admission_rejects_invalid_legacy_fingerprint` |
| §9 | Acreditación, renovación, vencimiento, aislamiento y revocación | `test_management_requires_separate_grants_and_fresh_scope`, `test_renewal_preserves_the_existing_custody_version`, `test_renewal_requires_independent_approval_and_blocks_enrollment_replay`, `test_expiring_certificate_is_still_monitored`, `test_legacy_uppercase_fingerprint_cannot_be_reactivated_after_revocation`, `test_custody_only_grants_administration_to_a_dedicated_client` |
| §7.2, §7.3, §9 | Firma gestionada en seis familias, corrección y bloqueo de firmas históricas | `test_managed_signer_receives_only_the_expected_content_for_each_family`, `test_correction_freezes_new_revision_without_repeating_original_reception`, `test_historical_header_cannot_reuse_an_archived_signature` |

## #115 · Límite por lote y continuidad histórica

§4.1, §6.2, §7.4 y §17 P-15 · [Decisión](decisions/batch_limit.md). En línea se verifica con `test_batch_inline_row_limit`. Por archivo, `tests/acceptance/test_batch_limit.py` cubre 500, 501, anclaje sin decisión y repetición histórica por ambas claves tras restauración. La selección del corte en 250 se verifica en `test_batch_load.py` y `test_batch_infrastructure.py`. La evidencia de AWS requiere una ejecución independiente.

## #232 · Destino único y límite de retorno

§7.4 y §17 P-02, P-12 · [Diseño de conmutación](../reports/issue-232.md). En `tests/acceptance/test_restore_switch.py` se comprueba la dependencia de C2, la aprobación inmutable y la reanudación de SWITCH. El verificador de aplicación exige nueva observación, identidad física vigente, correo sin caché y aprobación ligada al plan incluso tras completar el paso. El control de retorno exige cero compromisos, escrituras y efectos pendientes. La conmutación efectiva sigue pendiente.

§7.4 y §17 P-12 · `test_switch_package.py` contrasta el paquete de Stage 2, funciones y asignaciones paginadas. `test_restore_table.py` comprueba que el stream sigue ligado al destino. `test_restore_switch.py` verifica que dos inventarios coincidentes pero incompletos no autorizan la operación, registra fallos de lectura y exige el plan aprobado y correo pausado para el retorno.

§7.4 y §17 P-12 · `test_switch_package.py` verifica la generación efectiva, versiones calificadas y consumidores ajenos del origen y destino. `test_restore_switch.py` comprueba que se entrega el origen y el inventario aprobado al verificar el cambio y el retorno. La exclusión de escrituras en vuelo exige evidencia operativa independiente.

§7.1, §7.4 y §17 P-05 · `test_rehearsal_writer.py` verifica el rechazo atómico de una generación retirada. `test_restore_table.py` cubre deriva de TTL y rotación al reanudar. `test_restore_series.py` verifica cobertura del ERP, cuarentena congelada, destino de escritura y vinculación del diario al reanudar.

§7.4.6 y §10.5 · P-03 · `test_restore_deliveries.py` comprueba una nueva recuperación después del único sucesor marcado, la reconstitución condicionada de la intención, el bloqueo si desaparece el respaldo del intento original o del sucesor y la conservación de una entrega terminal bajo repetición.

§6.1 y §7.4 · `test_feed_sequencer.py` contrasta límites efectivos de 99 y 100 acciones y la condición de generación en la adquisición y la publicación. `test_restore_table.py` comprueba pérdida de respuesta de la primera solicitud, cambio de modo al reanudar, restricción del origen y revocación ante fallo de validación física. También verifica la revocación ante fallos de inventario, series, aprobación y pérdida de evidencia al solicitar el almacén. `test_restore_switch.py` comprueba la generación del escritor antes de aprobar, al reanudar y al retornar, así como el rechazo tras perder la constancia de validación y reiniciar.

§7.4 y §12 · [Base pasiva de recuperación](decisions/rehearsal_foundation.md). `test_rehearsal_foundation.py` limita el inventario a almacenamiento cifrado sin tráfico. `test_rehearsal_writer.py` verifica las escrituras de aplicación y catálogo en origen y copia, la separación de ambientes, el rechazo de un destino cualificado sin identidad y el bloqueo del identificador heredado. La prueba del servicio ordinario conserva el presupuesto de escritura sin condición adicional.

§1.1 y §7.4 · `test_rehearsal_simulators_are_disconnected_and_partitioned` verifica dos simuladores con concurrencia cero, URL protegida, recursos propios y restricciones de partición diferenciadas. La evidencia del origen vacío y la separación de la preparación frente a las compuertas constan en [T5.15](../reports/T5.15.md).

§1.2 y §7.4 · `test_simulator_rehearsal_execution_is_scoped_to_the_reviewed_package` y `test_simulator_execution_rejects_invalid_rehearsal_asset` cubren el activo exacto, la autorización de URL del SRI simulado y los límites del rol de despliegue aislado.

§7.4 · `test_rehearsal_workers.py` comprueba la separación de las 18 funciones vinculadas y dos sin tabla, roles sin escritura, asignación única apagada, rechazo de una ruta de otra cuenta, región u origen, y rechazo del ensamblado pasivo como evidencia de SWITCH.

§7.4 · `test_switch_package_requires_the_independently_bound_copy`, `test_live_worker_must_match_the_copy_even_after_rebinding` y `test_recovery_stream_rejects_replacement_under_the_same_name` comprueban el vínculo de la copia aislada, la generación de trabajadores, el stream, la identidad efectiva y la sustitución de una tabla conservando el nombre. La plantilla pasiva sigue excluida de SWITCH.

§7.4 · `test_replacement_revokes_writers_before_switch_on_resume_and_return` recorre el orquestador con una recuperación sintética. Rechaza una clave de generación distinta, comprueba la identidad antes de registrar la aprobación, alcanza el cambio con el destino correcto y rechaza la reanudación y el retorno tras sustituirlo. Comprueba además la revocación de la referencia de escritura.

§7.4 · `test_transport_segregates_each_run_without_consumers_or_grants` y `test_transport_rejects_missing_or_reused_identity` verifican inventarios disjuntos, TLS, cifrado, restricciones de cada cola de fallos, ausencia de conexiones y denegación de acciones de mensajes durante la preparación.

§7.4 · `test_contained_copy_changes_only_the_stream_contract`, `test_contained_template_rejects_drift` y `test_live_containment_rejects_drift` verifican el vínculo de la copia, las reservas a cero, la posición inicial y la ausencia de variables imprevistas en la preparación del cambio.

§7.4 · `test_concurrent_approvals_execute_freeze_once`, `test_interrupted_completion_never_repeats_the_effect`, `test_status_reads_claim_between_strong_reads`, `test_validation_requires_matching_freeze_and_destination` y `test_return_requires_its_own_authorization_and_completed_switch` cubren el consumo condicional, la reanudación y la secuencia de autorizaciones del custodio. `test_owner_signature.py` verifica el contrato local del verificador y la exigencia de revocaciones.

§7.4 · `test_premature_freeze_does_not_reserve_authorization` y el caso `missing_table` de validación comprueban que una solicitud prematura deja libre la reserva. `test_return_orders_checks_before_single_effect` exige verificar el retorno antes de su único efecto, incluso ante una interrupción al registrar el cierre.

§1.1 y §7.4 · `test_same_cut_simulators_separate_state_receipts_and_writers` contrasta dos ejecuciones del mismo origen y `test_rehearsal_rejects_missing_or_reused_simulator_identity` exige identificadores distintos y no nulos. Alcance limitado a síntesis pasiva.

§7.4 · `test_custodian_enrollment.py` verifica la huella independiente, la vigencia, el rechazo de archivos inseguros, la publicación única de firmantes y constancia y la reproducción del instalador. La prueba de posesión no acredita permisos de operación.

§1.1, §7.1 y §7.4 · `test_rehearsal_routes.py` contrasta dos ejecuciones con inventarios separados, compara las plantillas sin las variables adicionales y rechaza configuraciones cruzadas de productores, consumidores y fallos. `test_rehearsal_events.py` verifica las colas de publicación y el origen de todo el lote antes del primer efecto sobre intenciones o eventos. Véase el [procedimiento de inventario](../runbooks/restore.md#referencia-histórica-del-ensayo-retirado).

## #259 · Aislamiento multiempresa en dev Celcer

| Secciones | Comportamiento | Pruebas |
|---|---|---|
| §4.1, §6.2, §7.4, §8 | Reserva conjunta, exceso, abandono, repetición y restauración sobre el techo | `test_batch_limit.py`, `test_batch_rows.py` |
| §7.2, §7.3, §8 | Permisos de recepción y autorización, liberación, demanda simultánea, caducidad y carrera | `test_soap_limiter.py`, `test_processing_receipt_advances_once_before_delayed_authorization` |
| §7.1, §8 | Espera de caja en segundos enteros según posición, operación y demanda masiva | `test_checkout_retry_uses_whole_windows_and_respects_bulk_demand`, [medición local](../reports/issue-259-checkout-dispatch.md) |
| §1.1, §6.1, §7.1, §8 | Filtro del publicador solo en dev Celcer. Intenciones pendientes, proyección y métricas | `test_celcer_stream_preserves_pending_intents_feed_and_transition_metrics`, `test_stream_filter_excludes_other_deployments`, `test_outbox_recovers_expired_claim_after_queue_failure`, `test_stream_replays_a_group_once`, `test_bulk_progress_excludes_checkout_and_unchanged_receipts`, [medición de volumen](../reports/issue-259-volume-cost.md) |
| §5.1, §7.1, §8 | Prioridad por vencimiento dentro del emisor, colisión y caducidad | `test_earliest_authorization_keeps_issuer_turn_across_attempts`, `test_newer_poll_cannot_renew_an_absent_owner` |
| §5.1, §6.1, §7.1, §8 | Un conflicto antes de consultar permite reconstruir una vez el evento y los contadores con las condiciones originales. Si persiste se difiere sin llamar al SRI | `test_pending_authorization_concurrent_sale_preserves_poll_window`, `test_pending_authorization_write_conflict_rechecks_once` |
| §5.1, §8 | Cupo local sin falsa conciliación y con alertas para incertidumbre previa | `test_local_quota_preserves_authorization_state_and_alerts`, `test_open_circuit_preserves_escalation_without_counting_a_query` |
| §17 P-09, P-14 y P-15 parciales | 20 lotes simultáneos, caja y código 70 | [Carga conjunta y controles locales](../reports/issue-259-extreme-load.md) |
| §5.1, §9 | Escalamiento sin clave fiscal ni rutas de objetos en el registro | `test_escalation_correlates_by_document_without_fiscal_or_storage_keys` |
| §7.1, §8, §10.4 | Plazos y cursores separados, atraso, página reciente llena y reanudación | `test_reconciliation_window.py`, `test_reconciliation_round.py`, `test_recent_due_page_reads_bounded_range_in_reverse_order` |
| §17 P-09 y P-15 parciales | 4 × 2.500, carga desigual, replays y caja en memoria | [Mediciones y límites](../reports/issue-259-dev-isolation.md) |

### #197 · Recuperación con grupos reservados

| Secciones | Riesgo | Prueba |
|---|---|---|
| §7.1, §8 | Otra empresa ocupa el recorrido ascendente y la página reciente | `test_other_issuer_gets_both_modes_in_first_round_despite_ten_thousand_overdue` |
| §4.1, §6.2 | Activación con otra identidad, ausencia de grupo y repetición | `test_bulk_header_and_import_share_the_issuer_group_after_activation`, `test_unassigned_issuer_keeps_checkout_and_replay_but_cannot_open_another_batch` |
| §7.4 | Cambio de grupo durante PITR o restauración de un emisor previo | `test_restoring_celcer_requires_the_same_issuer_groups_after_restart`, `test_committed_manifest_outside_current_assignment_recovers_in_bulk` |
| §1.1, §9 | Asignación incoherente entre funciones o número de grupos incorrecto | `test_recovery_assignment_reaches_dev_writers_without_exposing_issuer_names`, `test_reconciler_validates_issuer_groups_before_initializing_clients`, `test_invalid_bulk_assignment_blocks_synthesis` |

### #259 · Activación y reversión de capacidad

| Secciones | Riesgo | Prueba |
|---|---|---|
| §4.1, §7.1, §8 | Un saldo obsoleto sustituye una autorización nueva o pierde dos cambios opuestos | `test_authorization_during_cutover_invalidates_old_count_without_blocking_dispatch`, `test_offsetting_corrections_revoke_the_inventory_even_without_a_net_change` |
| §4.1, §7.4, §7.5 | Reserva no decidida, divergencia y ausencia prematura de la decisión | `test_uncommitted_owner_is_counted_until_abandonment`, `test_counter_discrepancy_cannot_open_capacity`, `test_missing_decision_is_accepted_only_after_verified_batch_retention` |
| §7.1, §8 | Reversión con operación anterior o admisión duplicada | `test_suspension_keeps_replays_and_requires_a_fresh_count_before_reopening`, `test_renewing_suspension_fences_an_unapplied_activation_across_rollback` |
| §1.1, §8 | Desplegar el lector sin exigir un saldo prematuro | `test_first_deployment_reads_both_lanes_without_requiring_capacity_from_writers` |

### #259 · Lectura de controles del conciliador

| Secciones | Riesgo | Prueba |
|---|---|---|
| §7.1, §8, §10.4 | Omitir posiciones de trabajo o vigilancia ante un error o una página incompleta | `test_dev_group_reads_checkpoints_once_and_preserves_all_due_queries` |
| §7.1, §8 | Omitir un turno entre minutos o repetirlo por una lectura anterior | `test_group_snapshot_cannot_repeat_a_competing_visit_or_skip_the_following_minute`, `test_group_handles_a_previous_minute_owner_finishing_after_the_snapshot` |
| §1.1, §9 | Ampliar acceso a otras cuentas o consumidores | `test_only_dev_celcer_reconciler_can_query_certification_checkpoints` |

## Entrega de dev Celcer · ADR 013 y #259

| Sección | Riesgo | Prueba |
|---|---|---|
| §1.1, §9, §10.6 | Permitir varios destinos o un emisor sin grupo | `test_celcer_delivery_binds_templates_and_email_to_the_assigned_issuer`, `test_celcer_delivery_rejects_unknown_issuer_or_multiple_recipients` |
| §10.2, §10.4 | Desviar correo, aceptar eventos ajenos o consultar otro catálogo | `test_celcer_ses_closure_defers_only_the_allowed_pair`, `test_ses_only_ingress_rejects_webhook_and_foreign_topic`, `test_celcer_delivery_only_builds_ses_for_matching_catalog`, `test_scoped_catalog_ignores_another_issuer_before_lookup` |

## Preparación de un emisor · ADR 015

| Sección | Riesgo | Prueba |
|---|---|---|
| §1.1, §9, §11 | Mezclar ambientes, privilegios o credenciales y abrir admisión prematuramente | [Plantilla y mutaciones de configuración](../../tests/unit/infrastructure/test_production_pilot.py) |
| §4.1, §9 | Activar una admisión pendiente desde una consulta o aceptar un token con escritura | [Pruebas de acceso del piloto](../../tests/acceptance/test_m2m_security.py) |
| §1.1, §8, §9, §10.2 | Consumir mensajes ajenos, desviar correo o perder el diseño durante la contingencia | [Orígenes, consumidores y envío](../../tests/unit/composition/test_pilot_bindings.py) |
| §8, §11 | Perder la asignación del lote o reabrir el escritor anterior al restaurar | [Recuperación con tablas ficticias](../../tests/unit/adapters/test_pilot_recovery.py) |

## #259 · Corte del piloto y custodia de Codelabs

| Sección | Comprobación | Evidencia local |
|---|---|---|
| §7.4, §17 P-12 | Validar la ruta del publicador y el grupo aprobado en el cambio y la evaluación del retorno | `test_pilot_topology_verifies_the_approved_route`, `test_completed_switch_rejects_changed_writer_on_resume_and_return` |
| §8, §11, ADR 015 | Rechazar la pérdida o el desplazamiento del grupo antes de operar | `test_pilot_requires_its_original_recovery_group_before_io` |
| §10.2, §10.4, §17 P-13 | Control de pausa en las cuatro funciones de correo. Bloqueo de reactivación de otro emisor | `test_preflight_rejects_missing_operating_controls`, `test_mail_reactivation_rejects_another_issuer_before_reputation_access` |
| §7.4, §17 P-12, ADR 015 | Rechazar un expediente de otro ambiente, generación ausente o grupo inválido antes del PITR. Mantener el control del escritor en la transacción y el feed inmediato | `test_pilot_rejects_inconsistent_recovery_before_pitr`, `test_pilot_restoration_preserves_writer_condition_and_group_with_immediate_feed` |
| §1.1, §7.1, §11, ADR 015 | Rechazar el mensaje de otro emisor antes de consultar la intención. Registrar la métrica y reintentar solo el registro ajeno, incluso sin fila o con emisor distinto. | `test_pilot_retries_foreign_intent_without_blocking_its_neighbor` |
| §7.4, §11, ADR 015 | Cotejar generación y grupo al reanudar y ante retorno. Rechazar indicadores de ensayo en el piloto | `test_pilot_package_rejects_a_substitute_generation_key_and_rebound_inventory`, `test_pilot_rechecks_recovery_group_on_resume_and_return`, `test_pilot_topology_verifies_the_approved_route` |
| §1.1, §7.1, §7.4, §17 P-12 | Rechazar un ambiente cruzado y un publicador sin la regla de pendientes, inicio desde el historial o respuesta por registro en el piloto | `test_pilot_topology_verifies_the_approved_route`, `test_pilot_topology_rejects_filter_loss_after_package_approval`, `test_pilot_package_rejects_an_incomplete_publisher`, `test_preflight_rejects_a_publisher_without_pending_intents` |
| §7.1, §7.4, §11, ADR 015 | Excluir al escritor anterior, separar recuperación de aplicación y limitar permisos al control transaccional | `test_writer_transfer_fences_prepared_transactions_in_both_directions`, `test_pilot_write_checks_the_approved_table_and_generation_atomically`, `test_only_pilot_writers_can_check_the_control_in_a_transaction` |
| §7.4, §17 P-12 | Rechazar otra identidad o ejecución y bloquear el cambio o el retorno ante un control incoherente | `test_pilot_switch_rejects_unrelated_writer_before_approval`, `test_pilot_rejects_an_unsafe_writer_during_switch_or_return` |
| §7.4, §11, §17 P-12, ADR 015 | Mantener tabla, índice, roles y stream del piloto en la misma ruta y bloquear consumidores residuales | `test_pilot_routes_every_table_consumer_and_permission_to_the_restored_stream`, `test_pilot_preflight_rejects_a_mixed_table_route`, `test_pilot_rejects_a_foreign_restored_stream`, `test_pilot_rejects_writers_that_can_change_their_own_control`, `test_pilot_package_rejects_drift_in_worker_access`, `test_pilot_topology_rejects_reassigned_publisher_role`, `test_pilot_rejects_a_consumer_left_on_the_source_stream`, `test_pilot_rejects_a_new_stream_on_the_same_table` |
| §10.2, §10.4, §10.5, ADR 015 | Consulta limitada a Brevo del piloto, reconstrucción, queja tardía, interrupción de la barrera y pausa | `test_restored_delivery_late_complaint_retries_after_barrier`, `test_foreign_recipient_does_not_consume_other_attempt`, `test_restore_pause_preserves_due_work`, `test_c2_requires_recovery_of_future_watch_before_allowing_ses`, `test_pilot_refuses_webhook_before_loading_shared_credential` |
| §1.1, §9, ADR 015 | El lector físico del piloto coincide con el ARN de la cuenta y ambas referencias proceden del mismo lector de la pila | `test_pilot_signer_accepts_truncated_reader_only_with_matching_arn`, `test_pilot_rejects_reader_redirected_to_another_stack_role`, `test_preflight_rejects_missing_operating_controls` |
| §10.4, §11 | Doce alarmas solo en producción. Aviso de rechazo del SRI una vez por transición | `test_production_has_twelve_alarms_that_notify_operations`, `test_combined_alarm_fires_on_any_of_its_signals`, `test_failed_work_covers_every_dead_letter_queue`, `test_rejected_invoice_is_reported_once_and_not_when_corrected`, `test_dev_has_no_alarms_and_keeps_the_operations_topic` | #259 |
| §11 | Correo con diseño, respaldo en texto si SES falla y evento original si la función falla | `test_alarm_is_mailed_with_the_design`, `test_buttons_open_the_alarm_and_the_logs_around_it`, `test_notifier_links_to_the_logs_of_its_account`, `test_untrusted_portal_is_rejected`, `test_plain_notice_covers_a_mail_service_problem`, `test_unreadable_description_fails_so_the_original_is_delivered`, `test_production_has_twelve_alarms_that_notify_operations` | #259 |
