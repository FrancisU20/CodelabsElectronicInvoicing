# Issue #27 · Evidencia para el dictamen de cierre

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

Base: `origin/dev@9c41d29`. Este informe responde al dictamen local `docs/reviews/issue-27.md`. Los PR tienen destino `dev` y el issue sigue abierto.

## Bloqueantes

| Criterio | Estado | PR y commit | Prueba y evidencia |
| --- | --- | --- | --- |
| B1 · Segundo cliente | Verificado en AWS dev. PR abierto. | [#33](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/33), `394f5ba`. | `test_dev_second_client_uses_the_core_without_codelabs_integration`. CloudFormation aplicó únicamente la modificación de la audiencia JWT `M2mJwt`, sin reemplazo. Identificador sanitizado del change set `d442edd93da1`. |
| B2 · Publicar y revertir con pins aislados | Verificado en AWS dev. | PR de este informe. Runtime de Stage 2 ya desplegado, sin cambios de código para B2. | `Publish` y reversión por la Function URL IAM, generaciones 1 → 2 → 3. BOUND para ambos canales, facturas A y B con revisión esperada y replay de A sin duplicación. Las claves, versiones y digests se documentan abajo. |
| B3 · Fallo del RIDE y envío único | Verificado localmente. PR abierto. | [#31](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/31), `b3f0d54`. | `test_ride_generation_failure_sends_once_after_retry` pasa por `DeliveryWorker.process`. El fallo deja cero llamadas al proveedor y ningún intento en el diario. El siguiente procesamiento envía una vez y el posterior devuelve `ALREADY_DONE`. Se añadió trazabilidad en el mismo commit. |

### Evidencia de B1

La prueba `test_dev_second_client_uses_the_core_without_codelabs_integration` pasó en AWS dev. El POST nuevo devolvió HTTP 202 y ambos POST cruzados devolvieron HTTP 403. El comprobante sintético `d225c9bf42e0` (prefijo de SHA-256) llegó a `AUTHORIZED` con el simulador fiscal y a `SENT` con el simulador de correo. El PDF autorizado versionado comienza con la firma de formato PDF y el pin contiene `{}`. Se comprobó que el segundo emisor carece de catálogo y está fuera de la allowlist de SES. Evidencia en `394f5ba:tests/integration/test_dev_pilot.py:95-228` y en las lecturas de DynamoDB, el diario y S3 del test.

CloudWatch devolvió cero invocaciones de `invoicing-dev-client-codelabs:active` para el minuto del POST, de las 23:40 a las 23:41 del 12 de diciembre de 2026 en Ecuador. La misma consulta sobre la ventana de control anterior registró cuatro invocaciones, lo que confirma la dimensión del alias. El cambio de dev conservó la audiencia actual y agregó solo la del cliente sintético. La siguiente síntesis de Stage 2 debe conservarla en la configuración privada `stage2.devAudiences` para mantener disponible el piloto. Evidencia: `aws cloudformation describe-change-set` y `GetMetricStatistics` de `AWS/Lambda`, con STS de la cuenta dev comprobado antes de las consultas.

### Evidencia de B2

Con la identidad de Operaciones comprobada en la cuenta dev, invoqué la Function URL del publicador con SigV4. En ambos canales, `expectedGeneration=1` activó revisión 2 en generación 2 y dejó `BOUND#2`. Después de la entrega A, `expectedGeneration=2` reactivó revisión 1 bajo generación 3. La revisión 1 quedó activa para los dos canales al final. Evidencia: `GetCallerIdentity`, respuestas HTTP 200 del publicador, lectura fuerte del catálogo con `DynamoDB.Query`, y `9c41d29:src/invoicing/composition/template_publisher.py:79-101`.

A y B alcanzaron `AUTHORIZED` con el simulador fiscal. El diario de ambos registró `SENT` y proveedor `SIMULATOR` para la evidencia autorizada. B fue admitida después de la reversión y sus pins apuntan a revisión 1. El segundo emisor siguió sin filas de catálogo y con el pin base `{}` en su RIDE autorizado.

**O1 · Replay de una intención completada.** Luego de revertir las plantillas, se republicó la intención de entrega autorizada de A mediante `SQS.SendMessage` (mensaje sanitizado `c3ecc01393ab`). La invocación de comprobación del mismo mensaje devolvió `batchItemFailures: []`. La intención ya estaba `DONE`. `OutboxPublisher.apply_effect` devuelve `ALREADY_DONE` antes de `prepare`, por lo que el worker no volvió a leer los pins ni a enviar. Las lecturas externas posteriores confirmaron el mismo intento y los mismos pins, con los mismos dos efectos de entrega. La conservación de la selección fijada durante un reintento queda acreditada por las pruebas locales `test_ride_render_retry_preserves_the_original_template_after_publication_changes` y `test_email_pin_keeps_the_original_template_when_current_selection_is_unavailable`. Evidencia: `CodelabsElectronicInvoicing@92ca8e6:src/invoicing/application/outbox/outbox_publisher.py:101-105`, `CodelabsElectronicInvoicing@92ca8e6:tests/unit/adapters/test_lambda_ride_generator.py:98` y `CodelabsElectronicInvoicing@92ca8e6:tests/unit/test_template_catalog.py:146`.

**O2 · Reproceso del despacho fiscal de A.** El reproceso fue una recuperación manual fuera de la secuencia prevista de B2. A seguía en `SIGNED`, conservaba el turno de su serie y la intención fiscal `888123297595` seguía en `PUBLISHED` con `publishCount=1`, sin registro de recepción. Se volvió a entregar esa misma intención al handler interactivo. La recepción se guardó en S3 a las 23:48:27 y su resultado a las 23:48:38 del 12 de diciembre, hora de Ecuador. La consulta posterior de DynamoDB confirmó una sola recepción y estado `AUTHORIZED`. El reproceso conservó admisión y secuencial. La consulta de CloudWatch del worker de 23:45 a 23:50 devolvió cero registros `intent_consumer_failure`. Los logs no correlacionan el primer mensaje con A y la causa de la demora inicial sigue sin determinarse. Evidencia: lecturas de `DynamoDB.Query`, `S3.ListObjectsV2` y `CloudWatchLogs.FilterLogEvents` en la cuenta dev verificada. [Issue de etapa 2 #38](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/38).

Los identificadores de claves y versiones en la tabla son los primeros 12 hexadecimales de su SHA-256. La última columna contiene el SHA-256 completo del artefacto de plantilla. Lo comprobé leyendo la versión exacta que referencia cada pin con `S3.GetObject`.

| Factura | Canal | Revisión | Clave y versión del pin | Clave y versión de la plantilla | SHA-256 del contenido |
| --- | --- | ---: | --- | --- | --- |
| A · `ee85bb47e6dc` | email | 2 | `8ab3c41c1c4d` / `e1498afa1b67` | `46e6ce402e39` / `d8ba76a57a36` | `062cf3a77781e3dba78f0720b2a504a959ce77474373d5d6101b7fc033f1cb66` |
| A · `ee85bb47e6dc` | ride | 2 | `aa7be1071b05` / `be522d5db8c5` | `3c9635f483b6` / `216e12d5c561` | `30f2e5aa39f119c179a1173497298198d54c1bbc972a01469e12b6ffcf262e7c` |
| B · `5f7163d9b065` | email | 1 | `63d7b2554eff` / `371c2bdc63c3` | `5be782852646` / `04964cd6814b` | `6f21ca86e738477c233d0da00cfc7bef58c434b17c140855d8b08b4fa84a6dcf` |
| B · `5f7163d9b065` | ride | 1 | `4c3c54998093` / `9d18cfe97be1` | `ccc8994ebda3` / `f76a4e6b0ab5` | `3f5aa4292815c465da19b56a9e4f70391659be0db6d93ee71b48f75d1e2f7186` |

## Seguimientos

| Criterio | Estado | PR y commit | Prueba y evidencia |
| --- | --- | --- | --- |
| S1 · Retención, réplica y costo | Documentado. PR abierto. | [#32](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/32), `fafe9b4`. | §7.5 y §13 contabilizan pins, candidatos e invocaciones. `infra/storage.py:11-54`, `infra/replication.py:50-79` y `infra/app.py:21-55` en la base, más las tarifas citadas en §13. |
| S2 · Retirar permiso de escritura de RIDE del worker | Issue abierto. | [#34](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/34). | Condiciones y prueba de IAM especificadas, sin cambio de código. |
| S3 · Vínculo de documento con XML firmado | Issue abierto. | [#35](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/35). | Metadata inmutable por versión y prueba de cruce de documento especificadas, sin cambio de código. |
| S4 · Excepción de dev fuera de la allowlist | Documentado. PR abierto. | [#32](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/32), `fafe9b4`. | §10.2 concuerda con P-13 y el runbook. Implementación en `src/invoicing/application/delivery/guarded_email_sender.py:70-103` de la base. |
| S5 · Reconciliar planes locales | Completado dentro del alcance autorizado. | Estado local, fuera de Git. | T0.6, T2.5-dispatch-guards, T2.9 y T2.11 se movieron a `docs/exec-plans/completed/`. T0.5 también se movió a `completed/`. ADR 011 confirma Python como firmador, con resultado `AUTORIZADO` en celcer. Francisco confirmó que la prueba Java queda fuera del alcance. T2.5, T2.9 y T2.11 remiten a sus dictámenes y PR #18, #24 y #26. |
| S6 · SES dev | Excepción documentada y rama actualizada. Inbox y DMARC pendientes. | [#32](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/32), `fafe9b4` para la parte documental. | La verificación de inbox y DMARC corresponde al buzón receptor. Respaldo privado de 12 archivos verificado con SHA-256. `task/dev-ses-delivery` quedó en `9c41d29`, alineada con `origin/dev`. Los cuatro dictámenes e informes locales conservan los mismos bytes. La entrega automática acreditada en T2.15 quedó marcada en el plan local. |

## Alcance de los issues de seguimiento

### Retirar la escritura de RIDE del rol de entrega

**Objetivo.** Quitar el permiso histórico de `delivery-worker` para `s3:PutObject` sobre `delivered/*` preservando sus lecturas y escrituras de diario. El generador privado conserva la escritura de artefactos RIDE.

**Condiciones de ejecución.** Ejercitar en dev la descarga por API de la variante firmada mientras la factura esté en un estado de `SIGNED_RIDE_STATES`, la descarga de la variante autorizada, la entrega física sin destinatario y la reversión comprobada del worker. Después, verificar la política sintetizada con `test_delivery_worker_cannot_write_ride_artifacts` y contrastar con la política efectiva de dev.

### Verificar la asociación entre documento y XML firmado del RIDE

**Objetivo.** Antes de la etapa 5 o de admitir otro invocante, hacer comprobable la asociación aun cuando la clave firmada pertenezca a otro documento del mismo emisor.

**Criterios.** El signer escribe metadata de usuario `document-id` al guardar el XML firmado. El generador lee la metadata de esa misma versión mediante `HeadObject` y exige que coincida con el documento de la solicitud antes de generar o devolver el RIDE. Acordar el tratamiento de versiones históricas sin metadata antes de activar la obligación. Agregar `test_ride_generator_rejects_a_signed_key_of_another_document`. La frontera es `signed_invoice_archive.py` y `ride_request.py`, según el dictamen.

### Versionar el contrato de adaptación de facturas

Issue [#36](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/36).

**Objetivo.** Admitir el formato propio del primer cliente que lo necesite, manteniendo la idempotencia de transporte y de negocio. Requiere una decisión independiente por las señales 2 y 3 de change-design y un ADR.

**Criterios.**

- Contrato de entrada `sourceSchema` versionado, fixture sanitizado y límites de bytes antes y después del mapeo.
- Adaptador determinista sin red, reloj ni estado. Resolver una versión publicada fija mediante el registro de permisos. Un ARN de la solicitud queda fuera del contrato.
- Guardar `sourceDigest` con canonicalización versionada, `canonicalDigest` y `adapterVersion` en el anchor. El replay compara `sourceDigest` sin depender del adaptador. La misma clave con otro origen recibe HTTP 409 `KEY_REUSED`.
- Conservar la reserva de negocio por `externalId` canónico. Una clave de transporte distinta permite el mapeo y conserva el replay de negocio que corresponda.
- Devolver HTTP 400 con código estable y sin eco de datos ante un rechazo tipado, y HTTP 503 ante un fallo de infraestructura.
- Probar replay con el adaptador caído o cambiado de versión, rechazo HTTP 400, aislamiento entre dos clientes y determinismo del digest con Hypothesis.


## Verificación local completa

Cada rama parte de `9c41d29` y se verificó en su worktree. Ruff y mypy pasaron. `fab guard --target origin/dev` no reportó hallazgos. `detect-secrets scan` revisó las líneas añadidas, sin candidatos a secreto. `git diff --check` pasó. Los PR #31, #32 y #33 pasaron Quality.

| Cambio | Formato | mypy | Pytest sin integración |
| --- | ---: | ---: | --- |
| B3 · #31 | 563 archivos | 490 archivos sin errores | 682 aprobadas, 24 deseleccionadas |
| Documentación · #32 | 563 archivos | 490 archivos sin errores | 681 aprobadas, 24 deseleccionadas |
| B1 · #33 | 563 archivos | 490 archivos sin errores | 681 aprobadas, 25 deseleccionadas |
| Informe | 564 archivos | 490 archivos sin errores | 681 aprobadas, 24 deseleccionadas |

Comandos: `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, `uv run --locked mypy src infra simulators tests` y `uv run --locked pytest -m 'not integration' -q`. B1 se ejecutó aparte con su marca de integración y aprobó un caso. La ejecución de B2 usó el publicador, la API fiscal, SQS y lecturas acotadas en dev. No se ejecutó la suite completa de integración en esta ronda.

## O3 · Audiencias del autorizador de dev

La plantilla desplegada de `M2mJwt` tiene dos audiencias, la del cliente gestionado de Codelabs y la del segundo cliente sintético. El inventario privado disponible carece de `stage2.devAudiences`. `cdk diff DevStage/invoicing-dev-stage2 --exclusively --method template --no-lookups --profile codelabs-invoicing-dev` y la comparación de plantillas mostraron que la síntesis conserva la audiencia gestionada y retira la sintética. La revisión fue de solo lectura. Antes del próximo despliegue de Stage 2 en dev queda incorporar ambas audiencias en la configuración privada y repetir el diff.

## Preguntas para el arquitecto

1. ¿Das por atendido B1 con el recorrido y aislamiento del segundo cliente sintético, y B3 con la prueba de fallo y replay del mismo worker?
2. ¿Aceptas como cierre de B2 la publicación en generación 2, la reversión en generación 3 y el replay que conserva los pins de A mientras B usa revisión 1?
