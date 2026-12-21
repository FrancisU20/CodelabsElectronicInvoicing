# Revisión de cierre · Issue #27 · Integración por cliente y plantillas de entrega

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

**Dictamen:** Cambios requeridos. Mantener abierto.
**Commit revisado:** 9c41d29 (`origin/dev`, PR #28, #29 y #30)

La arquitectura y el código de las tres fases son sólidos, y la evidencia del piloto de Codelabs es buena. Tres criterios de aceptación del issue no tienen evidencia: el segundo cliente, la edición y reversión de plantillas en dev, y la prueba de que un fallo de generación no duplica envíos.

## Verificación ejecutada

Sobre una copia limpia de `origin/dev@9c41d29`:

- `uv run ruff check .` y `uv run ruff format --check .`: sin hallazgos, 563 archivos formateados.
- `uv run --locked mypy src infra simulators tests`: sin errores en 490 archivos.
- `uv run pytest -m "not integration"`: 681 aprobadas y 24 deseleccionadas.

Se leyeron el código, la infraestructura y las pruebas citadas en `docs/reports/issue-27-explanation.md` y en los reportes T2.13, T2.14 y T2.15. Por mi rol, no consulté AWS. Lo que el informe atribuye a AWS (CloudTrail, `sesv2`, suscripción SNS confirmada, catálogo sin `BOUND#1` y objetos de los dos pilotos) consta como **afirmado por el implementador y no verificado por el revisor**.

Corrección a los dictámenes T2.13 y T2.14: el runbook y `dev_ses_settings.py` del checkout local son idénticos a `dev`. Solo `tests/unit/composition/test_dev_ses.py` difiere, porque es una versión anterior sin la prueba del publicador.

## Estado de los criterios de aceptación

| Criterio de #27 | En AWS dev | Local | Estado |
|---|---|---|---|
| El reintento conserva la admisión y un cliente no usa la integración de otro emisor | Replay real con 202 e `Idempotent-Replay` (`tests/integration/test_dev_pilot.py:25-49`, T2.12) | `tests/acceptance/test_m2m_security.py:522-590` | Cumplido |
| Evidencia fiscal y RIDE conservadas | RIDE de las dos variantes archivado en los pilotos (afirmado por el implementador) | `test_ride_retry_returns_the_same_archived_version` | Cumplido |
| Un fallo de generación no duplica envíos | No inducido | Sin prueba que lo afirme (hallazgo 3) | Pendiente |
| La edición o reversión de Codelabs no afecta a otro emisor y los reintentos conservan su versión | No ejecutado: sin revisión 2 ni flujo `BOUND` en AWS | `test_publish_and_rollback_are_isolated_by_issuer_and_channel` y `test_ride_render_retry_preserves_the_original_template_after_publication_changes` | Pendiente (hallazgo 2) |
| Recorrido de dos clientes | No hay un segundo cliente desplegado | Solo con dobles (`tests/acceptance/test_m2m_security.py:557-573`) | Pendiente (hallazgo 1) |
| Contratos de API fiscal y de descarga conservados | RIDE autorizado: 200 antes de vencer y 403 después (`tests/integration/test_dev_pilot.py:54-77`) | `download_urls.py` sin cambios entre `b3ff93e` y `9c41d29`; misma clave de RIDE | Autorizado cumplido; firmado sin prueba por API (hallazgo 5) |

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 1 | Bloqueante | `src/invoicing/composition/api.py:67-83` | El criterio pide el recorrido de dos clientes por el mismo core. El piloto selecciona un solo par cliente/emisor desde variables de entorno y en dev solo existe Codelabs. | En dev: un segundo cliente M2M sintético con un segundo emisor sintético, canónicos, sin adaptador ni plantillas. Si Francisco decide que el segundo cliente llegue con el primer cliente real, registrar esa decisión en `docs/architecture/decisions/` y mover el criterio a ese issue. | `test_dev_second_client_uses_the_core_without_codelabs_integration` (integración en dev): 202, AUTHORIZED en el simulador, aviso `SENT` en el simulador con RIDE base y pin `{}`, cero invocaciones de `client-codelabs:active` en la ventana, y 403 en las llamadas cruzadas de cada cliente al emisor del otro. |
| 2 | Bloqueante | `src/invoicing/application/templates/template_catalog.py:131-178`, `template_publication_archive.py:23-85` | El flujo de publicación con `BOUND` nunca corrió en AWS (según el informe, el catálogo de dev tiene la generación 1 sin `BOUND#1`). La publicación real depende de IAM de Identity Center, la Function URL y S3 con Object Lock, que las pruebas en memoria no cubren. | Ejecutar en dev, con correo simulado: (1) Operaciones publica la revisión 2 de Codelabs y queda `BOUND#2`; (2) la factura A fija la revisión 2; (3) se revierte a la revisión 1 con una generación nueva; (4) al republicar A se conservan las referencias de la revisión 2; (5) una factura nueva B usa la revisión 1; (6) el emisor del hallazgo 1 no cambia. | Evidencia sanitizada en `docs/reports/issue-27-closure.md`: generaciones del puntero y claves, versiones y digests de los pins de A y B. |
| 3 | Bloqueante | `src/invoicing/application/delivery/delivery_worker.py:74-83` | El RIDE se genera en `source.load` antes de `delivery.prepare`, así que la estructura es segura. Pero ninguna prueba afirma el criterio, y una regresión en el orden de esas llamadas pasaría las 681 pruebas. | Añadir la prueba en `tests/acceptance/test_delivery_guards.py` con `guard_rig` y actualizar `TRACEABILITY.md`. | `test_ride_generation_failure_sends_once_after_retry`: el primer `generate` lanza `ValueError`, `process` falla, el proveedor tiene cero llamadas y no hay `attempt`; el segundo `generate` funciona y hay exactamente un envío; un tercer `process` no produce envíos nuevos. |
| 4 | Menor | `docs/architecture/ARCHITECTURE_v3_4.md` §7.5 y §13.1; `infra/storage.py:26-36`; `infra/replication.py:59` | El bucket fiscal aplica Object Lock `GOVERNANCE` de 7 años y réplica completa a todo objeto. `templates/`, los candidatos que pierden la carrera y los pins (incluido `{}`) se retienen 7 años y se replican. §7.5 no lista `templates/` y §13 cuenta un solo `delivered`. | Añadir a §7.5 `templates/` y los pins, con su retención y réplica reales. Añadir a §13.1 y §13.2 el PUT del pin con su réplica, las invocaciones del generador (1 sin catálogo, 2 con catálogo) y el PUT del candidato al publicar, con el cálculo en USD. | Ninguna nueva. La aserción CDK de réplica con prefijo vacío ya existe. |
| 5 | Menor (seguimiento) | `infra/stage2_permissions.py:141` | `delivery-worker` conserva `PutObject` sobre `delivered/*` para poder revertir, sin un issue que registre su retirada. | Abrir un issue con estas condiciones de salida: descarga por API de la variante firmada (documento en un estado de `SIGNED_RIDE_STATES`) y de la autorizada, entrega sin destinatario y reversión del worker, todo en dev. Después, quitar `"delivered/*"` de `write_fiscal["delivery-worker"]`. | `test_delivery_worker_cannot_write_ride_artifacts`: la política sintetizada de `invoicing-dev-delivery-worker` no contiene `s3:PutObject` sobre `delivered/*`. |
| 6 | Menor (seguimiento) | `src/invoicing/application/signing/signed_invoice_archive.py:31-33`; `src/invoicing/application/delivery/ride_request.py:98-124` | El generador no puede comprobar que `document` corresponde a `signedKey`. Un defecto del worker podría archivar el RIDE de un documento bajo la clave de otro del mismo emisor. Se acepta para dev. | Antes de la etapa 5 o de cualquier otro invocante: el signer escribe la metadata de usuario `document-id`, inmutable por versión, al archivar en `signed/`, y el generador la compara con `HeadObject`. | `test_ride_generator_rejects_a_signed_key_of_another_document`. |
| 7 | Menor | `docs/architecture/ARCHITECTURE_v3_4.md:688` | §10.2 dice `PHYSICAL_DELIVERY` fuera de la allowlist en `CERTIFICATION`. En dev, el código y el runbook usan el simulador, como espera P-13. | Declarar la excepción de dev en §10.2. | Ninguna nueva. |

## Respuestas a las preguntas del informe

1. **Pins de selección.** Sí: se conservan y se actualizan §7.5 y §13. El pin `{}` es lo que hace determinista un reintento si se habilita el catálogo entre el render y la escritura del PDF. Su costo es de unos USD 0,10 por cada 10.000 RIDE con réplica. La actualización debe declarar el Object Lock de 7 años sobre `templates/` y los pins (hallazgo 4).
2. **Permiso del worker y vínculo documento–clave.** Sí a retirar `delivered/*` del worker, con las tres condiciones del hallazgo 5. El vínculo verificable (hallazgo 6) se exige antes de la etapa 5 o de un nuevo invocante, no para cerrar #27.
3. **Contrato versionado de adaptación.** Sí, como frontera, con estas condiciones antes de aceptar el formato propio del primer cliente:
   1. Contrato de origen versionado (`sourceSchema` más versión), con fixture sanitizado del cliente y límites de bytes antes y después del mapeo.
   2. Adaptador determinista, sin red, reloj ni estado. Se invoca una versión publicada fija desde el registro de permisos, nunca `$LATEST` ni un ARN que venga del cuerpo.
   3. El anchor guarda `sourceDigest` (con canonicalización versionada), `canonicalDigest` y `adapterVersion`. El replay compara `sourceDigest` sin invocar. La misma clave con otro origen devuelve 409 `KEY_REUSED`.
   4. La reserva por el `externalId` canónico sigue siendo la autoridad de negocio. Un reenvío con otra clave de transporte invoca el adaptador y cae en el replay de negocio.
   5. Un rechazo tipado devuelve 400 con un código estable y sin eco de datos. Las fallas de infraestructura devuelven 503.
   6. Pruebas mínimas: replay con el adaptador caído y con el adaptador cambiado de versión, rechazo con 400, aislamiento entre dos clientes y una propiedad con `hypothesis` que confirme que el mismo origen siempre produce el mismo digest canónico.

   Activa las señales 2 y 3 de change-design, así que requiere una decisión independiente y un ADR.
4. **Evidencia para cerrar #27.** Los hallazgos 1 y 2 ejecutados en dev con evidencia sanitizada, y el hallazgo 3 como prueba local. Para la descarga basta con la variante autorizada ya probada en dev, porque el código de descarga y la clave no cambiaron. La variante firmada queda como condición del hallazgo 5. Si Francisco decide mover el segundo cliente al primer cliente real, el hallazgo 1 se reemplaza por esa decisión registrada.

## Propuestas de cambio de arquitectura

- Contrato versionado de adaptación por cliente (respuesta 3). Requiere la decisión de Francisco, una decisión independiente y un ADR antes del primer cliente con formato propio.
- Declaración de la retención, la réplica y el costo de `templates/` y los pins en §7.5 y §13 (hallazgo 4).

## Para Francisco

- Decidir si el segundo cliente se prueba ahora en dev con datos sintéticos o se mueve al primer cliente real (hallazgo 1).
- Autorizar en dev la publicación de la revisión 2 y su reversión con correo simulado (hallazgo 2), y la creación del segundo cliente si eliges probarlo ahora.
- Orden de la casa:
  - Mover a `completed/` los planes T0.6, T2.5-dispatch-guards, T2.9 y T2.11. T0.5 queda bloqueado por la prueba con Java.
  - La rama local `task/dev-ses-delivery` está desactualizada: descartar sus cambios requiere tu autorización.
  - El issue #27 se cierra al promover a `master`.
- Pendiente de `dev-ses-delivery`: verificar la ubicación en la bandeja de entrada y el DMARC del receptor con un mensaje real recibido.
- La segunda revisión verificará solo los hallazgos 1, 2 y 3 y sus efectos colaterales.

---

# Segunda revisión · Issue #27

**Dictamen:** Aprobado para cierre.
**Commits revisados:** `b3f0d54` (PR #31), `fafe9b4` (PR #32), `394f5ba` (PR #33) y `f985907` más la corrección local de T0.5 (PR #37), sobre `origin/dev@9c41d29`.

Se verificaron solo B1, B2 y B3 y los efectos colaterales de esos cambios. Los issues #34, #35 y #36 siguen como seguimientos porque no hubo regresión que cambie esa decisión.

## Verificación ejecutada

- Rama de #31: ruff y formato sin hallazgos (563 archivos), mypy sin errores (490 archivos) y pytest con 682 aprobadas y 24 deseleccionadas.
- Rama de #33: ruff, formato y mypy iguales, y pytest con 681 aprobadas y 25 deseleccionadas.
- El check `quality` aparece en verde en GitHub para #31, #32, #33 y #37.
- Mutación de B3: `DeliverySource._render` modificado para seguir sin RIDE ante `ValueError`. La prueba falló con `DID NOT RAISE`.
- Las evidencias de AWS (respuestas del publicador, métricas de CloudWatch, objetos de S3 y DynamoDB) constan como afirmadas por el implementador. El revisor no consulta AWS.

## Resultado por bloqueante

| Bloqueante | Resultado | Evidencia |
|---|---|---|
| B3 · PR #31 | Resuelto | `test_ride_generation_failure_sends_once_after_retry` pasa por `DeliveryWorker.process` real. La comprobación del diario no es vacía, porque en un primer intento `attempt_id == intent_id` (`delivery_notice.py:24-30`). Cubre cero envíos y ningún intento ante el fallo, un envío al recuperarse y `ALREADY_DONE` sin un segundo envío. |
| B1 · PR #33 | Resuelto | `394f5ba:tests/integration/test_dev_pilot.py:95-228`: 202, AUTHORIZED, `SENT` por el simulador, PDF base con pin `{}` y 403 cruzados en ambos sentidos. La ventana de CloudWatch empieza en el minuto exacto anterior al POST y termina en el minuto siguiente. Cubre la invocación síncrona del adaptador y los POST cruzados. La ventana de control con 4 invocaciones valida las dimensiones. El código garantiza además que el adaptador solo se llama para el par de Codelabs (`lambda_invoice_mapper.py:28-30`). |
| B2 · PR #37 | Resuelto | Generaciones 1 → 2 (`BOUND#2`) → 3 en ambos canales con IAM, Function URL y S3 reales. A tiene pins de la revisión 2, B (admitida después de revertir) de la revisión 1, y el segundo emisor no tiene catálogo y conserva el pin `{}`. El reproceso de la intención fiscal de A con el documento en `SIGNED` no invalida la prueba: no generó una admisión ni un secuencial nuevos, y los pins dependen del documento, la revisión, la variante y la solicitud de entrega. |

## Observaciones que no bloquean

| # | Archivo:línea | Observación | Acción |
|---|---|---|---|
| O1 | `src/invoicing/application/outbox/outbox_publisher.py:101-102` | Republicar la intención ya `DONE` de A devuelve `ALREADY_DONE` antes de `prepare`. Ese paso prueba que no hay duplicado y que los pins no cambian, pero el worker no vuelve a leerlos. Que un reintento conserve la revisión fijada lo prueban `test_ride_render_retry_preserves_the_original_template_after_publication_changes` y `test_email_pin_keeps_the_original_template_when_current_selection_is_unavailable`. | Precisar la redacción en el informe de cierre. |
| O2 | `docs/reports/issue-27-closure.md`, evidencia de B2 | Falta la causa del reproceso de la intención fiscal de A. | Explicarla. Si no fue un paso deliberado, abrir un issue de la etapa 2, porque una intención detenida en `SIGNED` sería un defecto de despacho. |
| O3 | Configuración privada `stage2.devAudiences` | La audiencia del segundo cliente se agregó con un change set en dev. Si no está en la configuración privada, el siguiente despliegue de Stage 2 la elimina. | Confirmarlo antes del próximo despliegue. |
| O4 | PR #32 | La retención, la réplica y el costo concuerdan con `infra/storage.py` y `infra/replication.py`. Las tarifas de Lambda arm64 son correctas. | Ninguna. |

## Respuestas a las preguntas del informe

1. B1 queda atendido con el recorrido y el aislamiento del segundo cliente sintético, y B3 con la prueba de fallo y repetición en el mismo worker.
2. B2 se acepta con la publicación en la generación 2, la reversión en la generación 3, A en la revisión 2 y B en la revisión 1. La conservación de los pins en un reintento queda respaldada por las pruebas locales (O1).

## Para Francisco

- El issue #27 se cierra al promover `dev` a `master` con `Closes #27`.
- Pendientes: O3 antes del próximo despliegue de Stage 2, y la verificación de bandeja de entrada y DMARC del plan `dev-ses-delivery`.
