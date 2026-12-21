# Revisión de cierre · Etapas 0 y 2 e inicio de la etapa 3

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

**Dictamen:** Etapa 0 cerrada completamente. Etapa 2 cerrada completamente. Inicio de la etapa 3 autorizado.
**Commit revisado:** `2e83472` (`origin/master`, merge del PR #42). Base de `dev`: `27b7f17`.

## Verificación ejecutada

- Fusiones: #39 como `7523965` y #41 como `27b7f17` en `dev`; #42 como `2e83472` en `master`, con commit de merge. `master` va un commit por delante de `dev` (el merge) y su contenido es idéntico.
- `Quality` en success en los push de `7523965` y `27b7f17` a `dev` y de `2e83472` a `master`.
- Issues: #10, #27 y #40 cerrados como completados. #34, #35, #36 y #38 abiertos.
- `uv run --locked pytest -m integration --collect-only` sobre `master`: 25 pruebas, las 24 de T2.12 más la de B1 del issue #27.
- No se ejecutó ningún despliegue. Las ejecuciones en AWS constan como afirmadas por el implementador, porque el revisor no consulta AWS.

## Etapa 0 · Cerrada completamente

| Tarea | Último dictamen | Evidencia |
|---|---|---|
| T0.1 | Aprobado | `docs/reviews/T0.1.md` |
| T0.2 | Aprobado (tercera revisión) | `docs/reviews/T0.2.md` |
| T0.3 | Aprobado | `docs/reviews/T0.3.md` |
| T0.4 | Aprobado (tercera revisión) | `docs/reviews/T0.4.md` |
| T0.5 | Aprobado | `docs/reviews/T0.5.md`. El firmante Python (`SriProfileSigner`, con el certificado real de Francisco) obtuvo `AUTORIZADO` en celcer. ADR 011 (`docs/architecture/ARCHITECTURE_v3_4.md:845`) fija Python 3.12 con SignXML 5.4.0 y descarta `xades4j` sin ejecución en certificación. Francisco retiró Java del alcance; queda registrado en el issue #10, cerrado como completado. |
| T0.6 | Aprobado | `docs/reviews/T0.6.md` |

`docs/reviews/stage-0-closure.md` registra el cierre formal del 10 de diciembre de 2026: factura `AUTORIZADO` en celcer y pruebas negativas a–g en dev. Ese cierre reemplaza el último dictamen de `docs/reviews/T0-operations.md` («Cambios menores»).

## Etapa 2 · Cerrada completamente

| Tarea | Último dictamen | Evidencia |
|---|---|---|
| T2.1 a T2.7, T2.9 y T2.11 | Aprobado | `docs/reviews/T2.<n>.md` |
| T2.8 y T2.10 | Aprobado (tercera revisión) | `docs/reviews/T2.8.md` y `docs/reviews/T2.10.md` |
| T2.13 | Aprobado | `docs/reviews/T2.13.md` |
| T2.14 | Cambios menores, resueltos | El hallazgo 1 (retención y costo) se documentó en §7.5 y §13 con el PR #32. El hallazgo 2 (permiso del worker) quedó en el issue #34. |
| T2.15 | Aprobado para cierre | Bloqueante B2 de la segunda revisión de `docs/reviews/issue-27.md` |
| T2.12 | Verificado en esta revisión | Ver la tabla siguiente |

T2.12 no tenía dictamen propio. Las pruebas de aceptación se ejecutan dos veces: en memoria y contra DynamoDB y S3 aislados en dev (`tests/acceptance/conftest.py:17`). Cubren el alcance aprobado en `docs/architecture/decisions/stage_two_acceptance.md`:

| Caso | Pruebas |
|---|---|
| P-01 | `test_restart_after_discarded_first_response_reuses_one_fiscal_identity` y `test_dev_pilot_replays_after_client_restart` |
| P-02 (a)(b)(c) | `test_post_recovers_same_document_after_interruption`, `test_direct_post_replay_recovers_commit_when_transport_loses_first_response`, `test_activator_recovers_only_committed_admission_before_due` y `test_post_supersedes_interleaved_anchor_and_replays_winner` |
| P-03 (pérdida de mensajes en cola) | `test_dev_outbox_recovers_from_sqs_message_loss[dlq]` y `[expired]` |
| P-04 | `test_two_hours_without_match_alerts_once_and_never_resends` |
| P-10 | `test_dev_ride_download_expires_within_five_minutes` y `test_blocking_denies_new_download_despite_warm_api_cache` |
| P-11 | `test_p11_requery_after_empty_page_delivers_concurrent_suffix` |
| P-12 (a)(c)(d) | `test_complaint_after_empty_count_before_reopen_already_blocks_recipient`, `test_sealed_generation_replays_before_normal_ingress_resumes`, `test_persisted_complaint_blocks_both_providers_until_retry_applies` y `test_pending_barrier_blocks_both_channels_when_table_apply_fails_after_c2` |

Los casos diferidos conservan su criterio en `docs/IMPLEMENTATION_PLAN.md:52`, en la tabla de `stage_two_acceptance.md` y en la fila de la etapa 5 del plan:
- La reentrega queda en la etapa 3.
- Las variantes de lotes de P-02 quedan en la etapa 4.
- P-03 secuencia 1, P-02 (d)(e), P-05 y P-12 completo quedan en la etapa 5.

## Seguimientos abiertos

Ninguno incumple un criterio de cierre de las etapas 0 o 2.

| Pendiente | Por qué no reabre la etapa 2 | Cuándo resolverlo |
|---|---|---|
| #34 · escritura en `delivered/*` del worker | Se mantuvo a propósito para poder revertir, según `decisions/private_ride_generator.md` | Tras verificar en dev las dos descargas, la entrega sin destinatario y la reversión del worker |
| #35 · vínculo entre documento y XML firmado | Riesgo aceptado para dev con un único invocante | Antes de la etapa 5 o de agregar otro invocante |
| #36 · contrato versionado de adaptación | El piloto usa el contrato canónico, como aprobó T2.13 | Antes del primer cliente con formato propio |
| #38 · intención fiscal detenida en `SIGNED` | Hubo una sola recepción y se conservaron la admisión y el secuencial: P-01 a P-04 siguen cumpliéndose | Durante la etapa 3, antes de su aceptación en dev |
| O3 · audiencia del segundo cliente en `stage2.devAudiences` | Es configuración privada, no parte del criterio de cierre | Antes del próximo despliegue de Stage 2 en dev (Francisco) |

## Etapa 3 · Inicio autorizado

La arquitectura ya fija las rutas por tipo de comprobante (`ARCHITECTURE_v3_4.md:333`) y el contrato discriminado por `documentType` (`:137`). La serie ya incluye el tipo de comprobante (`src/invoicing/application/series/series_identity.py:18-23`). El plan todavía no detalla la etapa 3, por lo que T3.1 lo detalla en el mismo PR, dividido en tres bloques:
- **3a:** generalización, nota de crédito, correcciones y reentregas.
- **3b:** retención y guía de remisión.
- **3c:** nota de débito y liquidación de compra. La liquidación queda bloqueada en `PRODUCTION` hasta el criterio escrito del asesor tributario (§10.3).

### Primera tarea · T3.1 · Familias de comprobante y nota de crédito (04)

1. Las facturas existentes conservan el mismo `admissionKey`, el mismo digest y los mismos bytes de XML en los fixtures. El replay de una admisión previa devuelve `Idempotent-Replay`.
2. `POST /v1/issuers/{issuerId}/credit-notes` usa la misma admisión en cuatro pasos. El XML valida contra el XSD oficial de nota de crédito 1.1.0, la firma se verifica, y la clave de acceso y la serie usan el tipo 04.
3. El documento modificado debe existir, ser del mismo emisor y ambiente y estar AUTHORIZED. Si no, responde 4xx con un código estable. Una referencia a otro emisor se rechaza (P-07).
4. El perfil está deshabilitado por defecto hasta tener una nota de crédito `AUTORIZADO` en celcer.
5. La nota de crédito tiene su RIDE y se entrega por el mismo worker.
6. Se actualizan `docs/architecture/TRACEABILITY.md`, la prueba de fronteras de capas y la decision card (señal 3 de change-design: contrato público nuevo).

## Para Francisco

- Aprobar el borrador del issue de T3.1 que preparará Codex.
- Antes del primer despliegue en dev de la etapa 3: agregar la audiencia del segundo cliente a `stage2.devAudiences` (O3).
- Ejecutar en celcer, con tu certificado, la nota de crédito que habilita el perfil del tipo 04.
