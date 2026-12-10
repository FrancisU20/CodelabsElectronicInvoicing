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
