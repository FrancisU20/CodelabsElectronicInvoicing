# Trazabilidad de arquitectura

| Sección | Módulo o función | Pruebas | Tarea |
|---|---|---|---|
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
| §10.1 | `ports.services.email_sender.EmailSender` | `test_email_sender_send_preserves_uncertain_attempt` | T0.3 |
| §9 | `ports.services.xml_signer.XmlSigner` | `test_xml_signer_sign_returns_bytes_for_bound_request` | T0.3 |
| §2.2 | `ports.services.clock.Clock` | `test_clock_now_exposes_utc_and_advances_without_waiting` | T0.3 |
| §7.2 | `ports.services.fault_injector.FaultInjector` | `test_fault_injector_hit_raises_once_at_armed_point` | T0.3 |
| Anexo 02 §A6, §1.2 | `infra.ci_oidc_stack.CiOidcStack`, `infra.deployment_policy` | `tests/unit/infrastructure/test_oidc.py` | T0.4 |
| §7.1, §12 | `infra.foundation_table.create_table` | `test_foundation_enables_pitr_and_one_keys_only_due_index` | T0.4 |
| §7.5, §12 | `infra.storage.create_bucket`, `infra.replication`, `infra.evidence_stack.EvidenceStack` | `tests/unit/infrastructure/test_foundations.py` | T0.4 |
| §7.5, §12 | Réplica entre cuentas en `us-east-1` | `test_prod_replicates_to_same_region_evidence` | T0 operativa |
| §10.4, §12 | `docs/runbooks/accounts.md` y `infra.foundation_stack.FoundationStack` | `test_foundations_leave_email_control_outside_cloudformation` | T0.4 |
| §1.2 | `infra.bootstrap_policy.execution_policy` | `tests/unit/infrastructure/test_bootstrap_policy.py` | T0.4 |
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
