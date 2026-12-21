# Plan de implementación · CodelabsElectronicInvoicing

**Vigencia.** El [mapa operativo](architecture/decisions/dev_celcer.md#mapa-operativo) rige todas las etapas. La evidencia previa conserva su alcance. No ejecutar campañas históricas, inyectar fallos en AWS ni reutilizar autorizaciones. El volumen se verifica en local o CI aislada. La función del ERP piloto se valida en producción tras T5.17.

**Base:** `docs/architecture/ARCHITECTURE_v3_4.md` · **Reglas:** `AGENTS.md`
**Modelo de trabajo:** Codex implementa una tarea por PR → reporte en `docs/reports/` → revisión del arquitecto (Claude) → Francisco fusiona y, cuando aplica, despliega.

---

## 1. Principios

- **Tareas del tamaño de un PR:** entre 300 y 800 líneas netas, revisables en una sesión.
- **Primero el dominio, después la nube:** cada protocolo crítico se implementa y se prueba con fakes antes de tocar AWS.
- **Las pruebas de §17 son la meta:** cada tarea indica qué pruebas P-xx deja escritas o habilita.
- **Operación en dev** con autorización explícita de Francisco y cuenta verificada. La campaña fiscal es independiente de la suite automatizada.

## 2. Tareas

### Etapa 0 · Fundaciones

| Tarea | Alcance | Criterio de terminado | Arquitectura |
|---|---|---|---|
| **T0.1** Repositorio y calidad | Estructura de §4 de `AGENTS.md`; `pyproject.toml` con `uv`; `ruff`, `mypy --strict`, `pytest`, `hypothesis`; pre-commit; workflow de CI (lint, tipos y pruebas unitarias en cada PR) | CI en verde con una prueba trivial; `uv run` reproduce todo localmente | — |
| **T0.2** Núcleo de dominio | `domain/`: clave de acceso de 49 dígitos con módulo 11; fecha civil por zona IANA (`America/Guayaquil`, `Pacific/Galapagos`); hash canónico de payload; `admissionKey`; `UUIDv5` de filas; codificación `SEQ#` de 20 dígitos; estados fiscales y de entrega como enums con sus transiciones permitidas | Pruebas con `hypothesis`: clave siempre de 49 dígitos con verificador válido; padding ordenable (9→10, 99→100); medianoche en Galápagos; transiciones inválidas rechazadas | §2.2, §4.1, §5, §6.1 |
| **T0.3** Puertos y fakes | `ports/` (`ObjectStore`, `StateStore`, `Queue`, `ControlParams`, `SriClient`, `EmailSender`, `XmlSigner`, `Clock`, `FaultInjector`) y sus fakes con semántica real: `If-None-Match`, transacciones todo-o-nada, condiciones, lectura fuerte | Pruebas de contrato que **cada fake y cada adaptador futuro** deben pasar (`tests/contracts/`) | §3, §7 |
| **T0.4** Infraestructura base (CDK) | Stacks: `FoundationStack` (tabla `invoicing` con PITR y GSIs, buckets con versionado, Object Lock y Bucket Keys según §7.5, parámetro SSM de control de correo); `EvidenceStack` (buckets de destino); `CiOidcStack` (plantillas de verificación OIDC sin despliegue, rol de producción sin instalar); runbook de creación de las cuatro cuentas | `cdk synth` sin errores; pruebas de aserciones CDK (políticas, Object Lock, PITR, trust OIDC con `sub` exacto); runbook en `docs/runbooks/accounts.md` | §1.1, §1.2, §7.5, §12 |
| **T0.5** Spike del firmante XAdES | Comparar una librería Python y `xades4j` (Java) firmando una factura XML de ejemplo; verificador independiente; evidencia histórica de la evaluación. Para validaciones nuevas usar la API de [Celcer](runbooks/dev_celcer.md) con custodia de Codelabs | Informe comparativo en el reporte; XML firmado que valida contra el XSD; **evidencia de Francisco**: `RECIBIDA` y `AUTORIZADO` en pruebas. El certificado nunca entra al repositorio. | §2.2, ADR 011 |
| **T0.6** Simuladores | `simulators/sri`: recepción y autorización SOAP con escenarios configurables (`RECIBIDA`, `DEVUELTA` por código, código 70, timeout, respuesta perdida, sin coincidencias, latencia). `simulators/email`: aceptación, 5xx tras aceptación, eventos tardíos, quejas fuera de orden | Ambos simuladores disponibles solo en pruebas locales y CI con escenarios documentados | §1.1, §5.1, §10 |

**Revisión de cierre de la etapa 0:** la hago yo sobre T0.1–T0.6. Francisco autoriza cada operación en AWS de `dev` y `evidence`. La ejecución usa su perfil SSO de la cuenta correspondiente.

### Etapa 2 · Factura individual de punta a punta

La etapa 1 (tributación, ERP, asesor, LOPDP) corre en paralelo y no es código; ver §15 de la arquitectura.

| Tarea | Alcance | Pruebas que deja escritas | Arquitectura |
|---|---|---|---|
| **T2.1** Admisión en cuatro pasos | Caso de uso y handler `POST …/invoices`: anchor, reserva exclusiva, colisión, decisión `COMMITTED`/`SUPERSEDED`, activación idempotente, lectura autocorrectiva, replay `202` con `Idempotent-Replay` | P-02 (a)(b)(c) con fakes; P-09 para documentos | §4.1, §6.2 |
| **T2.2** Activador, outbox y reconciliador de admisiones | `admission-activator`, `outbox-publisher` (solo `INTENT#`), estados de intención hasta `DONE`, abandono condicional | P-03 (DLQ y expiración) con fakes | §3, §7.1 |
| **T2.3** Turno de serie y adjudicación | `COUNTER` con `inFlightSeq`/`turnVersion`, `ORDER_HOLD`, `GAP_DECISION_REQUIRED`, `gap-resolutions` (`WAIT`, `SKIP_AND_CONTINUE`), `claim/` | P-14 (a)(c)(d) | §7.2 |
| **T2.4** Generador XML y `signer` | XML de factura 2.1.0, validación XSD, función `signer` con vínculo documento–emisor–ambiente, cotejo de certificado, ABAC | P-07 (parte de certificados) | §2, §9 |
| **T2.5** Despacho SOAP | Cliente de recepción, limitador (slots + tasa), `SUBMITTING`, attempts request/result, R1 con `attemptId` nuevo, `RECONCILING` | P-04; P-14 (b)(e) | §5.1, §7.3, §8 |
| **T2.6** Autorización | `authorization-poller`, `authorized/`, escalamiento | P-04 (parte de autorización) | §4, §5.1 |
| **T2.7** Feed | Escritura transaccional con `lastSeq`, lectura `BETWEEN`, cursor firmado, `410`, snapshot | P-11 completa | §6.1 |
| **T2.8** Entrega y correo | RIDE PDF, `delivered/`, diario `deliveries/`, `GuardedEmailSender`, SES, circuit breaker, `email-events-ingress` con barrera, generaciones de ingreso | P-12 (a)(c)(d); P-13 | §10 |
| **T2.9** Seguridad M2M | Cognito, bloqueo de cliente (`T0`), URLs de descarga sin caché, matriz de aislamiento | P-10; P-07 completa | §9 |
| **T2.10** Infraestructura de la etapa 2 | Stacks de funciones, colas con DLQ, fair queues, alarmas de §11 | Aserciones CDK. El timeout de la función de despacho debe ser menor que `SEND_LEASE` (90 s). Una aserción CDK compara el timeout sintetizado con la constante de `dispatch_settings.py`. Integración en `dev` (Francisco) | §3, §5.1, §8, §11 |
| **T2.11** Capacidad y reputación de correo | Conciliación horaria del saldo compartido de Brevo del piloto productivo con las reservas abiertas, capacidad en bandas por emisor, suspensión por reputación sin conmutación y alarmas operativas | P-13 (saldo); §10.1 (suspensión por emisor); aserciones CDK de programación, alarmas e IAM | §6.2, §9, §10.1, §10.2, §11, §13 |
| **T2.13** Integración privada por cliente | Piloto Codelabs con el JSON canónico, selección por identidad y emisor autorizados y admisión existente | Replay incluso con fallo del adaptador, aislamiento y síntesis de IAM | §3, §4.1, §9 |
| **T2.14** Generador privado de RIDE | Extraer generación y archivo, entregar referencias a `delivery-worker` y conservar la descarga | Reintentos conservan versión, rechazo de otro emisor o ambiente y permisos del generador | §3, §9, §10.5 |
| **T2.15** Plantillas por emisor | Catálogo versionado de correo y RIDE, propiedad por cliente y publicación por ambiente | Aislamiento de dos emisores y reversión de versiones | §9, §10 |
| **T2.12** Cierre de la etapa 2 | Evidencia histórica de aceptación. Usar dobles en local para fallos y recuperación. No apuntar la suite anterior a Celcer | P-01, P-02 (a)(b)(c), P-03, P-04, P-10, P-11 y P-12 (a)(c)(d) | §16, §17 |

El cierre de T2.12 aplica a factura individual. La secuencia 1 de P-03 requiere reentrega en la etapa 3 y su prueba con restauración en la etapa 5. Las variantes de lotes de P-02 corresponden a la etapa 4. La conmutación y reapertura de P-12 se acreditan en la etapa 5. [Criterio aprobado de cierre](architecture/decisions/stage_two_acceptance.md).

### Etapa 3 · Seis familias y revisiones

#### 3a · Generalización, nota de crédito, correcciones y reentregas

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T3.1** Familias de comprobante y nota de crédito | Contrato por tipo sobre la admisión existente. Nota de crédito 04 con referencia a factura autorizada, XML 1.1.0, firma verificable, RIDE y entrega. Perfil deshabilitado por defecto hasta evidencia en celcer. | Valores y bytes de factura estables, replay, aislamiento P-07, validación XSD y firma, RIDE y entrega compartida. | §2.2, §4.1, §6, §7.2, §9, §10 |
| **T3.2** Correcciones y revisiones | Corrección por `correctionId`, revisión bajo el mismo documento y serialización frente a workers de una revisión anterior. Validación con el asesor tributario del tope acumulado de varias notas de crédito sobre una misma factura. | P-05 sin restauración y replay de corrección de P-09. | §4, §6.2, §7.2 |
| **T3.3** Reentregas y anulaciones | Reentrega por `deliveryRequestId` y solicitud de anulación por `cancellationRef` con diario durable y autorización por emisor. | Reentrega de P-03 sin PITR. Replay de reentrega y anulación de P-09. | §6, §6.2, §10.5 |
| **T3.4** Promoción fiscal y matriz de replay | Aislamiento entre generaciones del emisor. Consolidación de P-09 para correcciones, reentregas, lotes y anulaciones con claves de transporte iguales y distintas. | P-06 con intención retenida en certificación. P-09 completa como matriz de trazabilidad, con escenario de lotes ejecutable en etapa 4 y PITR en etapa 5. | §1.1, §6.2, §7.4, §17 |

#### 3b · Retención y guía de remisión

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T3.5** Comprobante de retención | Tipo 07, validación fiscal, esquema soportado, firma, RIDE, entrega y perfil acotado al ambiente. | XSD, firma, clave y serie 07, replay y aislamiento del emisor. | §2, §6, §7.2, §9, §10 |
| **T3.6** Guía de remisión | Tipo 06, información de traslado y destinatarios, esquema soportado, firma, RIDE y entrega. | XSD, firma, clave y serie 06, replay y aislamiento del emisor. | §2, §6, §7.2, §9, §10 |

#### 3c · Nota de débito y liquidación de compra

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T3.7** Nota de débito | Tipo 05 con documento modificado, motivos y valores, esquema soportado, firma, RIDE y entrega. | XSD, firma, clave y serie 05, replay y rechazo de referencia ajena. | §2, §6, §7.2, §9, §10 |
| **T3.8** Liquidación de compra | Tipo 03, esquema soportado, firma, RIDE y entrega. Bloqueo en `PRODUCTION` hasta el criterio escrito del asesor tributario. | XSD, firma, clave y serie 03, replay y bloqueo en producción. | §2, §6, §7.2, §9, §10.3 |

Verificar los clientes separados del perfil activo de [dev-celcer](runbooks/dev_celcer.md). No trasladar audiencias del simulador. Antes de la aceptación de etapa 3 en dev, se explica la demora de despacho del issue #38. El ensayo P-03 secuencia 1 y P-05 con restauración siguen en etapa 5.

#### 3d · Aceptación final de las seis familias · #77

Ejecutar en una sola campaña después de integrar T3.8. Cada tarea conserva sus pruebas locales y su revisión antes de entrar en dev. La campaña agrupa el trabajo externo pendiente. La fusión del plan no cierra #77 ni autoriza despliegues, publicaciones, cambios de perfiles o acceso a servicios.

| Tarea | Entregable y responsable | Prueba y resultado exigido | Sección |
|---|---|---|---|
| T3.9 · Preparación | Desarrollo registra SHA, Quality y dictámenes de 3a–3c. Operaciones coteja el inventario privado antes de un despliegue autorizado. | O3 conserva las dos audiencias. Registrar versiones previas, reversión, perfiles, generación, alarmas y DLQ de base. Si el diff excede el alcance, detener la campaña. | §1.1, §9, T3.1–T3.8 |
| T3.10 · Plantillas | Operaciones revisa por cliente y ambiente HTML, texto y RIDE antes de habilitar 03, 04, 05, 06 o 07. Con autorización de Francisco, republica una sola vez el correo de Codelabs en dev sobre el runtime compatible. | Comprobar título, `total_label` y `amount_text`, importes en USD y 06 sin USD ni importe vacío. Probar «Total retenido» en 07, destinatario, XML y PDF adjuntos, RUC Proveedor, revisión fijada al reintentar y reversión a la revisión anterior. Registrar envío y recepción en buzón autorizado o entrega física cuando falte correo. | §10.3, §10.5, T3.5–T3.8 |
| T3.11 · Simuladores | Desarrollo ejecuta la matriz inferior en local o CI aislada sin certificados reales. Operaciones revisa controles del ambiente autorizado. | Para cada familia, puerta cerrada si corresponde, aislamiento P-07, XSD, firma, clave y serie, 202 solo tras COMMITTED, una recepción normal, AUTHORIZED y replay sin duplicar número ni evidencia. Comprobar feed, RIDE y correo. Sin alarmas nuevas, M2mClient1 OK, DLQ vacías y sin fallos de consumidor ni generación obsoleta. | §4.1, §6, §7.2, §9, §10 |
| T3.12 · Certificación | Ejecutar en [dev-celcer](runbooks/dev_celcer.md) con custodia de Codelabs y autorización expresa. | Registrar RECIBIDA y AUTORIZADO por familia. Solo ante respuestas naturales del SRI, verificar los casos 1, 5 y 7 de [criterios SRI](reviews/T3.2-sri-criteria.md) según su alcance. Para 5, corregir error 52 con misma clave y revisión 2. Para 7, corregir 1042 tras 1044 sin retroceder la serie. Si un caso exigido no se reproduce, registrarlo como bloqueado en #77 con evidencia y responsable. Impide el cierre de la aceptación, pero no el desarrollo de la siguiente etapa. | §2.2, §5.1, §7.2 |
| T3.13 · Cierre | Desarrollo documenta en `docs/reports/stage-3-acceptance.md` y arquitectura revisa el SHA final. | Por caso registrar fecha, ambiente, SHA, familia, precondición, resultado esperado y observado, huella de 12 caracteres, evidencia y responsable. Usar estados pendiente, aprobado, fallido o bloqueado. Omitir XML, datos personales, certificados, identificadores completos y secretos. Cerrar #77 solo tras aprobar los casos de etapa 3 y comprobar el estado final de perfiles. | §9, §17 |

**Matriz por familia.** Los controles negativos y de concurrencia se ejecutan con simuladores. Las pruebas en celcer se limitan a los escenarios autorizados.

| Tipo | Comprobación adicional |
|---|---|
| 01 | Factura base nueva posterior a T3.7 con comprador identificado, huella, contadores y tarifas. Usarla en 04 y 05. |
| 04 | Nota autorizada. Probar tarifa histórica, consumidor final, tope acumulado igual al importe de factura y anulación concurrente. Los débitos no amplían el crédito. |
| 05 | Nota autorizada sobre la factura nueva. Si Celcer devuelve el documento, corregir la devolución con la misma clave. Verificar motivos, impuestos, bloqueo de anulación y liberación del saldo al cierre o anulación confirmada. Factura histórica sin huella o contador devuelve 422. |
| 06 | Guía autorizada con un destinatario, placa y fechas. Comprobar inicio del traslado en correo y corrección tras devolución. |
| 07 | Retención ATS autorizada con sustento admitido. Verificar redondeo, detalle de impuestos, total retenido y corrección tras devolución. Probar obligatoriamente el 03 autorizado como sustento. |
| 03 | Liquidación en certificación con proveedor, causal, detalle y valores. Comprobar la entrega y corrección. Simular el bloqueo de PRODUCTION aun con la puerta activa. Conservar el criterio de §10.3 como requisito independiente de salida. |

**Evidencia y dependencias.** Vincular los resultados ya aceptados de [#38](reviews/issue-38.md), [#54](reviews/issue-54.md) y [#59](reviews/issue-59.md) de los PR #58 y #64. Repetir solo ante cambios relacionados o regresión. Registrar en #77 la cobertura de #43 y #45–#47, incluidos los diez casos de simulador de T3.2, P-03 y P-05 sin restauración, P-06 individual y P-09 de corrección, reentrega y anulación con ambas claves de transporte. Usar las referencias de negocio originales y verificar replay a 30 días con reloj controlado. Revisar por separado los seguimientos técnicos #34–#36 y el registro del proveedor antes de producción.

La etapa 4 conserva P-02 de lotes, P-06 con lote retenido, P-08, P-09 de lotes, P-14 y P-15. La etapa 5 conserva P-02(d)(e), P-03 secuencia 1, P-05 y P-09 con restauración y P-12 completo. En el cierre de etapa 3 se enlazan estos casos con su etapa responsable, sin declararlos aprobados. Ningún resultado habilita por sí solo una familia en producción.

### Etapa 4 · Masivo

Cada tarea corresponde a un PR de hasta unas 700 líneas netas, incluidas pruebas y trazabilidad. Si la estimación supera ese límite, dividir la tarea antes de programar. Aplicar las [decisiones del dictamen del PR #84](reviews/stage-4-plan.md). Al incorporar infraestructura como T4.12, las tareas T4.12–T4.16 del dictamen pasan a T4.13–T4.17. Las referencias § remiten a [ARCHITECTURE_v3_4.md](architecture/ARCHITECTURE_v3_4.md). Los números tras **Inv.** corresponden a los invariantes de AGENTS.md §5. Cada PR registra sus pruebas `arch` en `TRACEABILITY.md`.

#### 4a · Identidad y admisión

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T4.1** Contrato e identidad | `POST /v1/issuers/{issuerId}/batches` con `batchExternalId` y una fuente, filas o `uploadId`. Una familia por lote, `documentType` obligatorio y puerta antes del anclaje. Se permiten varias series. De 1 a 500 filas por lote nuevo en ambos formatos según la [decisión de admisión](architecture/decisions/batch_limit.md). En línea, cuerpo ≤ 5 MiB. `payloadHash` canónico de `{documentType, rows: [filas canónicas en orden]}`, sin `uploadId`, `VersionId` ni tipo de origen. | Rechazar el lote antes del `202` con 400, o 422 para reglas de negocio, por un sobre inválido, límites excedidos, familia desconocida o cerrada, fila que no se puede canonicalizar o `externalId` repetido. Reutilizar `domain/batch_row.py`. Un `batchId` ULID y `documentId = UUIDv5(batchId, position)` según [Anexo 01 A1–A3](architecture/ADDENDUM_01_implementation_specs.md), con namespace fijo y nombre `batchId:position` desde 1. Mantener los tres pares ULID/posición de `test_row_document_id_fixed_pair_matches_golden_vector` en `tests/unit/test_batch_row.py`. Cambiar el orden altera el hash. | §4.1, §6, §6.2 · Inv. 2, 7, 10 |
| **T4.2** Reserva en línea | Extender los pasos 1 y 2. Guardar filas ordenadas, cliente, ambiente y generación en el anchor condicional. Reservar `BATCHREF#` por emisor y ambiente con propietario, ID y hash, junto a `ADMISSION#` y `BATCH#…/HEADER` pendiente. La única clave de negocio reservada aquí es `BATCHREF#`. Los `EXT#` se escriben por fila en T4.8, no en la reserva del lote. | Reanudar con el mismo ID. Intercalar aspirantes antes de reservar. Solo el propietario puede continuar. Sin TTL sobre cabecera y clave de negocio, sin trabajo ni eventos públicos. | §4.1, §6.2, §7.1, §7.5 · Inv. 1, 2, 7, 11 |
| **T4.3** Decisión y activación | Releer propietario con consistencia fuerte antes de `decision.json`. Tras `COMMITTED`, activar en una transacción `ADMISSION#`, `BATCHREF#`, `BATCH#/HEADER`, `IDEM#` y la intención `IMPORT`, sin evento de feed. Reutilizar activador y reconciliador. | Solo devolver `202` tras la decisión. Simular caída entre decisión y activación, activadores simultáneos y abandono. Una sola activación, sin cambio de `lastSeq`. El perdedor nunca confirma ni libera la reserva ajena. | §3, §4.1, §6.1, §6.2, §7.1 · Inv. 1, 2, 9, 13 |
| **T4.4** Carga temporal | `POST /v1/issuers/{issuerId}/batch-uploads` entrega la URL de carga para `staging/`. Acotar acceso al cliente y emisor del ambiente. | Carga aislada sin admisión, evento ni `IMPORT`. Rechazar reutilización ajena. Probar expiración de staging a 7 días sin registrar URL firmada ni contenido. | §3, §6, §7.5, §9 · Inv. 1, 7, 10 |
| **T4.5** Admisión por manifiesto | Manifiesto nuevo de 1 a 500 filas, ≤ 256 MiB, JSON Lines UTF-8 con límite de 1 MiB por línea antes de decodificar. Un objeto por línea igual al POST individual de la familia. Posición desde 1 por número de línea. Aplicar T4.1. Antes del paso 1 copiar `staging/` a `manifests/` con `retain-until = copia + 24 h` sin etiquetas. Pasos 1 y 2 sin cambios. Guardar `VersionId` en el anchor y leer siempre esa versión. | Antes del `202`, rechazar el lote si el manifiesto es inaccesible o su `VersionId` difiere del cargado (400 o 422 según T4.1). Interrumpir antes y después de copiar. Reemplazar staging o marcar la versión actual como borrada no altera la lectura anclada. Con el mismo `batchExternalId` y contenido, replay entre formatos. Contenido distinto con nueva clave de transporte da `409 BUSINESS_KEY_CONFLICT`. | §3, §4.1, §6.2, §7.5 · Inv. 1, 2, 7, 10 |
| **T4.6** Retención y huérfanos | Bucket con Object Lock sin retención predeterminada, modo GOVERNANCE por objeto. Antes del paso 3, la API amplía la retención a `max(actual, ahora + 90 días)` de forma idempotente y sin etiquetas. El abandono no modifica el manifiesto. Al cerrar el lote, el importador amplía a `cierre + 90 días`. Mantener protegido el manifiesto durante la ventana del anchor. | Si falla la ampliación previa al paso 3, devolver `503` sin `COMMITTED`. Con reloj controlado probar paso 3 hasta 15 minutos tras la reserva, abandono posterior por el reconciliador y expiración de copias sin proteger a las 24 h y de versiones protegidas al vencer la retención, incluso con abandono concurrente. Si el anchor pierde o se abandona, su manifiesto expira según la retención vigente. Object Lock impide borrar antes de `retain-until`. | §4.1, §7.5, §13 · Inv. 1, 2, 10 |

#### 4b · Importación, estado y consulta

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T4.7** Importador y checkpoint | `batch-importer` consume `IMPORT` solo en lotes activados. Leer anchor o versión fijada. `BATCH#<batchId>/HEADER.importedThrough` marca la última posición contigua materializada. Avanzar con condición `importedThrough = n`. Cortar con al menos 120 s de margen antes del timeout, guardar avance y republicar `IMPORT` con el mismo `intentId`. | Rechazar trabajo prematuro o de otro contexto. Inyectar caída antes y después del checkpoint. Si `ITEM#` existe con el mismo `documentId`, la fila ya está hecha. No omitir ni repetir efectos al reanudar. Escribir `DONE` en la misma transacción que lleva `importedThrough` a N. | §3, §4.1, §7.1, §7.5, §8 · Inv. 1, 7, 10, 13 |
| **T4.8** Filas y contadores | Una transacción por fila aceptada con `ITEM#` condicionado a `attribute_not_exists`, `DOC#/HEADER` en `ACCEPTED`, `EXT#<externalId>` directamente en `ACTIVE` sin `RESERVED` (propietario `ownerAdmissionKey` del lote, `resourceId = documentId` y `payloadHash` de la fila), `INTENT#` de despacho, `ADD` de `COUNTER#<shard>#ACCEPTED` y evento `ACCEPTED` con `SEQ#`, `HEAD` y snapshot `DOC#` del feed. Al cierre ampliar la retención de la versión a `max(actual, cierre + 90 días)`. Para lotes abiertos más de 80 días desde `COMMITTED`, el reconciliador renueva otros 90 días mediante un vencimiento en `BATCH#/HEADER` y `GSI_DUE`, sin índice nuevo. | Probar cierre y renovación idempotentes con reloj controlado. `test_batch_row_and_individual_route_share_external_id` cubre un `externalId` ya activo por la ruta individual u otro lote. Mismo hash da `DUPLICATE` con `existingDocumentId`, sin documento nuevo. Otro hash da `REJECTED` con `errorCode = BUSINESS_KEY_CONFLICT`. Ambos terminales antes de la serie, sin número, `claim` ni SOAP. A la inversa, POST individual con el mismo hash da replay `202` con el `documentId` de la fila y con otro hash, `409`. Verificar un solo `SEQ#` y snapshot por documento materializado. | §4.1, §6.1, §6.2, §7.1, §8 · Inv. 1, 2, 9, 11, 13 |
| **T4.9** Despacho masivo | Conectar cada fila al flujo fiscal compartido, sin anchor ni decisión S3 por fila. Usar `issue-bulk`, agrupación por emisor, turno y limitador existentes. Preservar permisos, contexto original y entrega. | **P-06** retener el lote de certificación antes de importar, simular promoción y reanudar. Cero firmas en ambiente 2 y cero llamadas a `cel`. Complementa `test_certification_bulk_intent_stays_in_certification_after_promotion` de T3.4, que parte de un intento ya firmado. | §3, §4.1, §7.1, §7.2, §8, §17 · Inv. 3–8, 10, 12, 13 |
| **T4.10** Estado y filas | `GET /v1/batches/{batchId}/items?state=&limit=&cursor=` con `limit` de 1 a 100 y cursor opaco HMAC de lote, cliente y última posición. `Query` de `BATCH#<batchId>` por prefijo `ITEM#` con `ConsistentRead` y filtro `state` en servidor. `GET /v1/batches/{batchId}` suma `COUNTER#` con lectura fuerte sin agregación transaccional entre shards. Recuperar activación pendiente si existe `COMMITTED`. | En proceso, la suma puede rezagarse frente a transiciones concurrentes y `countsAreFinal = false`. Al cierre, totales exactos y `countsAreFinal = true`. `404 ADMISSION_NOT_CONFIRMED` antes de confirmar. Aislar clientes, emisores y ambientes. Paginar en orden y sin saltos. Consultar el mismo ID tras recuperar la activación. Probar `GET /v1/documents/{documentId}` con UUIDv5 de fila y ULID individual como identificadores opacos. | §4.1, §6, §7.1 · Inv. 1, 7, 10, 11 |
| **T4.11** Feed y conflictos | Feed exclusivamente por documento desde el `ACCEPTED` de T4.8 y su snapshot `DOC#`. Sin eventos del lote. El ERP consulta su estado con `GET /v1/batches/{batchId}`. Mantener `HEAD` y `SEQ#` de 20 dígitos en la transacción de estado, cursor firmado, lectura fuerte y resincronización sin cambios. | **P-08** Tras el `202` y la adjudicación del secuencial, comprobar `fiscalStatus = CONFLICT` con el `errorCode` de numeración en consulta y feed, sin `409` tardío. Distinguirlo del rechazo previo a la serie de T4.8. Verificar contadores, secuencias contiguas y resincronización ante hueco. | §6, §6.1, §7.1, §7.2, §17 · Inv. 1, 3, 9, 10, 13 |
| **T4.12** Infraestructura de lotes | CDK de `batch-importer` con concurrencia reservada y timeout menor de 900 s. Cola `IMPORT` con DLQ, `ReportBatchItemFailures` y alarmas de DLQ y edad del mensaje. URL de carga en staging. Ciclo de vida de `staging/` a 7 días y de `manifests/` sin filtro de etiquetas, a 1 día desde la creación para la versión actual y 1 día desde que dejan de ser actuales para las demás. Alarma de tamaño del bucket de staging. Vencimiento de lotes abiertos mediante `GSI_DUE` (T4.8). Sin NAT, GSIs nuevos ni costo fijo. | `cdk synth` y pruebas en `tests/unit/infrastructure`. Verificar IAM mínimo del importador con lectura S3 solo sobre `manifests/*` y `admissions/*`, Object Lock sin retención por defecto y GOVERNANCE por objeto, sin permiso de `s3:BypassGovernanceRetention` y con denegación explícita sobre `manifests/*` en la política del bucket. Comprobar ciclo de vida, concurrencia, timeout, cola, fallos parciales y las tres alarmas. Sin permisos de etiquetado sobre `manifests/*`. Conservar `s3:GetObjectRetention` y `s3:PutObjectRetention` para los roles que amplían la retención. | §3, §7.5, §8, §9, §11, §13 · Inv. 1, 7, 10, 13 |

**T4.8 · Transiciones y cierre.** El importador aplica la misma validación que la ruta individual. Tras el `202`, los fallos de política de familia, generación de XML, XSD, XML mayor de 3 MiB (`413`) y conflictos de negocio se informan por fila con `errorCode`, sin HTTP tardío. Condicionar cada transición a `rowState` y aplicar en la misma transacción `ADD -1` al contador anterior y `+1` al nuevo, también en correcciones. Probar concurrencia, conflicto y reinicio sin doble conteo.

Son terminales `AUTHORIZED`, `NOT_AUTHORIZED`, `CONFLICT`, `REJECTED` antes de la serie, `DUPLICATE` y los cierres administrativos de §5 (`VOIDED` y devolución cerrada). Una devolución corregible no es terminal. Solo fijar `closedAt` una vez cuando la suma de terminales sea N e `importedThrough = N`. Verificar que las correcciones posteriores mueven los contadores sin cambiar `closedAt`, que determina la retención de T4.6.

#### 4c · Aceptación y costo

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T4.13** Frontera completa | Ejecutar **P-02(a–c)** dos veces, en línea y por manifiesto, con fallos inyectados y consumidores activos. | (a) Cortar tras cada paso de §4.1. Antes de la decisión, ninguna admisión pública, evento, importación, firma ni SOAP. (b) Perder respuesta tras paso 3 y recuperar el mismo ID con activación única. (c) Intercalar A y B con distinto transporte y mismo negocio antes de reservar. Solo un ganador, el otro obtiene `ADMISSION_IN_PROGRESS` o el mismo ID. Verificar una sola familia de filas y disponibilidad del manifiesto. | §3, §4.1, §6.2, §7.1, §7.5, §17 · Inv. 1, 2, 3, 13 |
| **T4.14** Replay de lotes | **P-09** en ambos formatos con reloj controlado al día 30 y después del vencimiento de `IDEM#`, conservando `BATCHREF#`. | Misma y otra `Idempotency-Key` devuelven `202`, `Idempotent-Replay: true`, mismo ID y `Location`, estado actual y ninguna reimportación. Contenido distinto con transporte nuevo da `409 BUSINESS_KEY_CONFLICT` y con el mismo, `409 IDEMPOTENCY_KEY_REUSED`. | §4.1, §6.2, §7.1, §7.5, §17 · Inv. 1, 2, 11, 13 |
| **T4.15** Orden entre carriles | Ejecutar **P-14(a–e)** con filas importadas, tráfico interactivo y una serie independiente. Registrar rendimiento por serie y evidencia por intento. | Aplicar la matriz inferior con el 1042 y el 1043 compartiendo serie. La serie de control sigue progresando dentro de los cupos. P-14(b) se cierra por consulta. `RELEASE_TURN` es una excepción operativa auditada independiente del origen. No se ensaya con lotes en etapa 4. Basta la regresión individual y, si falta, se añade con los runbooks de etapa 5. | §7.1, §7.2, §7.3, §8, §17 · Inv. 3, 4, 5, 6, 9, 13 |
| **T4.16** Presupuesto | Medir las escrituras S3 en origen según la [respuesta 6 corregida](reviews/stage-4-plan.md#respuesta-6-corregida-sustituye-a-la-anterior). Para N filas, contar dos PUT del lote, 3N antes de SOAP, 3N después y 7N de entrega con dos avisos por solicitud, más las escrituras de los catálogos según la tabla inferior. | Para cada configuración, contar los PUT en origen y las operaciones de retención de un lote en línea y otro por manifiesto y comparar con la base correspondiente. Verificar que recuperar el PDF o repetir la solicitud reutiliza el pin sin otro PUT de selección. Comparar la síntesis con la base, sin GSI nuevos ni costo fijo adicional. | §3, §7.1, §7.5, §13.1, §13.2 · Inv. 1, 4, 12, 13 |
| **T4.17** Ensayo de carga | **P-15** en pruebas aisladas con 500 filas sintéticas en varias series, caché fría, SOAP simulado de baja latencia, caja concurrente y reinicio al llegar a 250 filas. | Verificar contadores exactos por estado, cero duplicados fiscales, trazabilidad por fila, slots y tasa por segundo dentro de límites de ambiente, emisor y carril. Verificar en frío los presupuestos del firmante de 600 llamadas/s a STS y 40/s a SSM. Medir p95 de admisión individual de caja < 1 s, rendimiento por serie y costo por 1.000 frente a T4.16. | §3, §7.1, §7.2, §8, §13, §17 · Inv. 3, 4, 6, 7, 10, 12, 13 |

#### T4.16 · Escrituras S3 en origen

Las tres bases suponen una variante de RIDE autorizada y una solicitud de entrega por documento.

| Configuración | PUT en origen |
|---|---|
| Sin catálogo de RIDE ni de correo | **13N + 2** |
| Catálogo de RIDE activo: `*.template.json` por variante, incluida la selección base `{}` | **14N + 2** |
| Catálogos de RIDE y de correo activos: además `email-template.json` por solicitud | **15N + 2** |

En las tres configuraciones, **+2 PUT y 2 operaciones de retención por lote con manifiesto; lecturas aparte** según [H5](reviews/block-4a.md#hallazgos). Contar la carga a staging, `CopyObject` y los dos `PutObjectRetention` de confirmación y cierre. Separar `HeadObject`, `GetObject`, `GetObjectRetention` y renovaciones excepcionales. Informar por separado las réplicas de los pins (§13.2), los reintentos, las revisiones, las segundas variantes y los reenvíos.

**Etapa 5.** P-02(d) restaura entre reserva y decisión con `COMMITTED` durable. P-02(e) restaura la reserva anterior de A tras abandono y confirmación de B. En ambos formatos se debe activar al propietario confirmado con su ID original sin otro POST ni GET. P-09 con PITR exige reconstruir referencias y repetir el replay (§7.4 y §17). Estas pruebas quedan fuera del cierre de etapa 4.

#### P-14 · Cobertura previa y alcance de T4.15

El §16 asigna el cierre de P-14 a la etapa 4. T2.3, T2.5 y T2.6 ya prueban los cinco comportamientos en documentos individuales. T3.2 añade la convivencia con turnos de corrección. Los escenarios (a–e) de P-14 en §17 no especifican el origen de los documentos. Lo pendiente es demostrar que la importación, el reinicio y los dos carriles preservan esas garantías y medir el rendimiento. Evidencia en [tests/acceptance](../tests/acceptance/) sobre `9d7d07a`.

| Caso | Evidencia previa | Verificación con lotes |
|---|---|---|
| (a) Espera de slot | T2.3 `test_p14_waiting_for_dispatch_slot_keeps_the_following_number_out` (test_series_turn.py:365) y T2.5 `test_p14_waiting_for_a_slot_keeps_the_following_number_out` (test_soap_dispatch.py:316) | Detener 1042 importado en `WAITING_SLOT`. Cero llamadas de 1043 de caja hasta liberar el turno. |
| (b) Timeout | T2.5 `test_p14_uncertain_reception_keeps_turn_and_blocks_following_number` y T2.6 `test_persisted_authorization_is_replayed_and_turn_only_advances_if_held` para la resolución por consulta. | Simular posible envío de 1042, reiniciar importación y comprobar que `RECONCILING` conserva el turno hasta resolver por consulta. El tiempo no habilita 1043. La excepción auditada `RELEASE_TURN` queda fuera del ensayo masivo. |
| (c) Hueco | T2.3 `test_hold_expiry_opens_gap_when_previous_number_is_not_admitted`, `test_wait_restarts_the_hold_window_before_reporting_the_gap_again` (test_series_turn.py:603), `test_skip_and_continue_voids_number_and_later_arrival_conflicts` y `test_transmit_out_of_order_is_rejected_in_pilot` | Importar 1043 sin 1042 admitido. Tras `orderHoldMax`, observar `GAP_DECISION_REQUIRED`. `WAIT` reinicia la espera, `SKIP_AND_CONTINUE` deja el número vacío adjudicado como `VOIDED` y permite avanzar. Rechazar `TRANSMIT_OUT_OF_ORDER`. |
| (d) Fecha | T2.3 `test_p14_decreasing_issue_date_reports_date_order_violation` | Intercalar filas de fecha decreciente en la misma serie. Verificar `DATE_ORDER_VIOLATION` aunque cambie el orden de llegada. |
| (e) R1 | T2.5 `test_p14_pre_send_failure_then_received_advances_the_series_once` | Forzar fallo antes de transmitir y luego `RECIBIDA`. Exigir dos `attemptId` con sus pares solicitud/resultado, misma clave, cero llamadas intermedias de 1043 y un solo avance. |

**Regresión de etapa 3.** `test_correction_of_1042_is_dispatched_after_1044_without_moving_the_cursor` y `test_granted_turn_and_next_number_never_hold_the_turn_together` cubren la corrección tardía y la exclusión mutua. En T4.15 intercalar esa corrección con una fila ordinaria, sin retroceder el cursor ni duplicar el turno.

[Dictamen y respuestas 1 a 6 del plan de la etapa 4](reviews/stage-4-plan.md#respuestas-a-las-preguntas-del-plan)

#### 4d · Estabilización del despacho masivo

El [diagnóstico de T4.18](reports/T4.18.md) separa la recuperación del importador de la aceptación de carga. Consultar el [seguimiento integrado](reports/dev-to-production.md) para el estado de aceptación. Cada entrega conserva los límites del bloque 4 y la matriz fiscal de la etapa 3.

| Tarea | Entregable | Prueba | Sección |
|---|---|---|---|
| **T4.18** Diagnóstico | Reproducción local con reloj controlado y colas en memoria. | Separar publicación, vencimiento, espera y liberación. Contar mensajes y recepciones. | §7.1, §7.2, §8 · Inv. 6 y 13 |
| **T4.19** Turnos | Reducir esperas recurrentes de filas futuras sin perder la vigilancia de huecos. Preparar los despertares antes de concluir esperas. | Patrones densos y dispersos, orden inverso, conflicto, carrera de liberación, permiso de corrección, WAIT, SKIP y restauración. | §7.2, §7.4 · Inv. 3, 5, 6 y 13 |
| **T4.20** Outbox | Separar esperas legítimas, vencimientos y errores transitorios. | Entrega tardía y duplicada, recuperación después de fallo y respuesta fiscal incierta sin doble recepción. | §5.1, §7.1–3 · Inv. 4–6 y 13 |
| **T4.21** Reconciliación | Acotar trabajo por pasada y proteger las operaciones interactivas. | Dos pasadas solapadas, caída a mitad de página y reanudación sin pérdida ni crecimiento indefinido. | §7.1, §8 y §10.4 · Inv. 8 y 13 |
| **T4.22** Equidad | Presupuesto por emisor y ambiente con reserva de caja. | Varios emisores, un emisor saturado, control SOAP y p95 de admisión de caja inferior a 1 s. | §1.1 y §8 · Inv. 7 y 12 |
| **T4.23** Feed | Medir contención de contadores y evaluar alternativas antes de cambiar la clave. | Lectura fuerte bajo concurrencia, secuencias contiguas y conflictos por mil filas. | §6.1 · Inv. 9 |
| **T4.24** Protección | Límites de acumulación y consumo con pausa reversible del masivo. | Inyectar falta de avance, alarmar, aislar y recuperar sin interrumpir supresión ni caja. | §8, §10.4 y §13 · Inv. 8, 10 y 12 |
| **T4.25** Recuperación | Inventario y procedimiento de reanudación del lote previo y DLQ por causa. Revisar retención antes de cualquier intervención. | Ensayo local de expiración y duplicado, verificar el [aislamiento del lote cancelado](reports/stage-4-dev-evidence.md) antes de usar recursos compartidos. Queda excluido del cómputo de aceptación. | §7.1–5 y §17 · Inv. 3–6 y 13 |
| **T4.26** Escala | Escalera de lotes de 100 y 500 documentos en local o CI aislada. Distinguir lotes de solicitudes simultáneas. | No subir de nivel si la cola no drena. Medir avance por segundo, errores, aislamiento y latencia de caja. | §3, §8, §17 · Inv. 6, 7 y 13 |
| **T4.27** Costo | Comparar a volumen y condiciones equivalentes con T4.16. | Unidades de tabla e índice, SQS, Lambda, S3, logs, correo, almacenamiento y costo por mil documentos terminados. | §13 · Inv. 10 |
| **T4.28** Aceptación | Repetición aislada de T4.17 según [P-15](architecture/decisions/batch_limit.md). | Reinicio en 250, recuperación, 500 terminales, serie y feed, cuotas, caja y evidencia sin corte residual. | §7, §8, §13 y §17 · Inv. 3–7, 9, 10 y 13 |

#### 4e · Requisitos de escala

El [dictamen de 4d](reviews/block-4d.md#propuestas-de-cambio-de-arquitectura-y-requisitos-de-escala) fija las puertas por volumen y concurrencia. Comparar el costo por transacción correctamente terminada. A4 y A5 detienen la escalera si se activa su disparador.

| # | Requisito | Puerta y disparador | Justificación |
|---|---|---|---|
| A1 | Límites SOAP por ambiente configurables (`PRODUCTION_LIMITS`) con shards de tasa > 1, elevados por escalones con evidencia del SRI: latencia, errores y rechazos por saturación | Antes de producción y antes de comprometer cualquier volumen > 2M/mes | Hoy la plataforma entera entrega ≤ 1 recepción masiva/s |
| A2 | Backpressure automático en el borde: cupo por emisor de filas masivas no terminales y de lotes abiertos. La API responde 429 con `Retry-After` y el importador no materializa por encima del cupo | Antes de habilitar lotes para más de un cliente en producción | Única forma de proteger a los demás clientes sin crear reintentos internos |
| A3 | Índice de vencimientos particionado por carril (`DUE#<env>#B<nn>` para el masivo) con ventana y presupuesto propios | Antes de producción multicliente; preferible antes del escalón de 100.000 | Elimina el bloqueo de cabeza de línea de la recuperación interactiva (decisión 4) |
| A4 | Token de publicación en el mensaje (`publication = publishCount` al publicar). El consumidor descarta y confirma las copias obsoletas | Condicional: si la escalera muestra reenvíos > 5 % de terminales o crecimiento de mensajes por terminal > 25 % | Mecanismo exacto (fencing) en lugar de la heurística temporal de T4.20 |
| A5 | Secuenciador de feed con un solo escritor por emisor: los eventos se escriben sin contención por documento y una proyección asigna `SEQ#` en bloques de hasta 99, conservando el contrato | Cuando los conflictos superen 300 por mil escrituras o se requieran > 10 documentos/s por emisor. Requiere ADR | Elimina el punto caliente del feed sin romper el inv. 9 |
| A6 | Ciclo de vida del dato: exportar a S3 los documentos terminales con más de N meses, manteniendo un índice mínimo en DynamoDB; transición de los objetos fiscales de 128 KB o más a Glacier Instant Retrieval a los 90 días | Antes de superar 1M documentos/mes | El almacenamiento de 7 años domina el costo de vida. Los objetos pequeños no se transicionan porque el mínimo facturable de esas clases es 128 KB. |

### Etapa 5 · Recuperación y producción

Cada tarea corresponde a un PR de hasta unas 700 líneas netas. Si lo supera, separar antes de implementar por escenario y conservar el criterio completo en la última parte. Los números de invariantes corresponden a AGENTS.md §5. Toda prueba local de recuperación usa dobles, reloj controlado y cortes inyectados. La columna operativa define evidencia por producir, no resultados obtenidos.

**Orden de trabajo.** Solo T5.1 puede adelantarse a la revisión de este plan. No implementar restauración, P1 ni D4 sin dictamen. El código de etapa 5 no se despliega antes de la revisión del bloque. Antes de ensayar PITR, revisar la corrección de rutas de Stage 2 y ejecutar el piloto, recuperación de SQS, preflight H10, IAM, P-02(b) y P-14 de [4c](reviews/block-4c.md#ratificación-del-arquitecto-sobre-la-contraverificación) con el segundo emisor sintético en pruebas locales. Registrar las cuatro variantes y separar atribución de permisos de identidad del escritor.

#### 5a · Preparación y recuperación fiscal

| Tarea | Entregable | Prueba local | Prueba operativa | Sección e invariantes |
|---|---|---|---|---|
| T5.1 · Admisión | [D2 y D5](reviews/block-4b.md) y [D6](reviews/block-4c.md). Dividir admission_state y admission_service por responsabilidad, romper el ciclo admission ↔ batches y compartir el montaje de pruebas en tests/fakes. Mantener contratos, condiciones, serialización y aserciones. | Comprobar dirección de imports, compatibilidad, fallos entre pasos, replay, orden y costos con inyección explícita. | Sin despliegue propio. Tras revisión, contrastar admisión y replay individual y por lote en dev. | §3, §4.1, §6.2, §7.1–2 · 1–3, 6, 7, 13 |
| T5.2 · Congelación | restore-orchestrator con identificador de ensayo, pasos reanudables, evidencia y compuertas manuales. PAUSED_RESTORE fuera de la tabla, agotar caché de 10 s, generación g en S3_ONLY, congelar ERP y series, detener publicadores y renovar workers. | Repetir cada paso y simular fallo de pausa. Ningún efecto saliente. | Operaciones acredita corte, drenaje, generaciones y control SSM antes de continuar. | §7.4.1, §10.4 · 5–8, 12, 13 |
| T5.3 · Tabla de destino | Restaurar en tabla nueva y validar índices, TTL, Streams, IAM, PITR y nueva generación de feed. Mantener destino aislado. | Fallo de cada comprobación bloquea el cambio de tabla. Sin TTL en HEADER ni claves de negocio. | Comparar inventarios y probar resincronización del cursor anterior. | §6.1, §7.1, §7.4.2 · 7, 9–11 |
| T5.4 · Descubrimiento | R1. Enumerar por ambiente y emisor desde S3, hasta cuatro emisores simultáneos. LastModified desde PITR − 15 min y at desde PITR − 5 min. Plan COMMITTED inmutable por (at, admissionKey), cursor por ETag y segundo listado. | Dos páginas, reinicio, cambio de conteo y D3. Decisión con digest distinto da 503 sin activar. Abandonos y sustituciones se leen ante discrepancia. | Conciliar enumerados, omitidos, procesados y bloqueados sin imprimir payloads. | §4.1, §6.2, §7.4.3 · 1, 2, 7, 10 |
| T5.5 · P-02(d) | Reponer ADMISSION, reserva y HEADER ausentes. Activar COMMITTED + PENDING aunque ya exista. Importar con versión fijada e IDs determinísticos. | PITR entre reserva y decisión, individual, en línea y manifiesto. Una activación sin POST ni GET, mismo ID y contadores. | Medir una sola intención efectiva y disponibilidad del manifiesto tras restaurar los tres casos. | §4.1, §7.4, §7.5, §17 · 1, 2, 13 |
| T5.6 · P-02(e) | Conciliar A restaurado frente a B confirmado. Liberar solo RESERVED de A con su propietario tras ABANDONED o SUPERSEDED. Bloquear doble commit o evidencia incompleta. | En los tres formatos restaurar antes del abandono y activar B con ID original sin atascar la serie, incluso al repetir. | Cotejar propietarios, ausencia de efectos de A y un único avance de B. | §6.2, §7.4, §17 · 1, 2, 6, 13 |
| T5.7 · P-05 | Reconstruir identidad, turnos, permisos, nextToDispatch y lastDispatchedDate desde claim, firma, intentos y conciliación ERP. | PITR antes de 1042, dos revisiones y siguiente turno en competencia. Mismo claim, sin efecto antiguo ni retroceso. | Simulador y diario ERP. Reabrir solo series conciliadas, bloquear si falta evidencia del último envío. | §5.1, §7.2–4, §17 · 3–7, 13 |
| T5.8 · P-09 | Reconstruir referencias de corrección, reentrega, anulación y ambos tipos de lote. | Día 30 y repetición tras PITR, misma y distinta Idempotency-Key. Mismo ID, 202 e Idempotent-Replay. Cambio de contenido da 409 BUSINESS_KEY_CONFLICT. | Comparar referencias, secuenciales e intenciones antes y después sin duplicar efectos. | §6.2, §7.4, §17 · 1–3, 13 |

#### 5b · Correo y retención

| Tarea | Entregable | Prueba local | Prueba operativa | Sección e invariantes |
|---|---|---|---|---|
| T5.9 · P-03 secuencia 1 | Recuperar solicitudes no terminales desde deliveries/ incluso si la factura es AUTHORIZED. Reponer intención, preservar deliveryRequestId y conciliar por tag. | Proveedor acepta, respuesta perdida, PITR antes del evento. UNCERTAIN hasta conciliar, a lo sumo un POSSIBLE_DUPLICATE. Incluir expiración y DLQ. | Con proveedor simulado acreditar una transición local por intención y conteo de reenvíos. | §7.1, §7.4, §10.5, §17 · 8, 10, 12, 13 |
| T5.10 · P-12(a,b) | Conmutar a g+1 S3_THEN_TABLE antes del catch-up. Drenar g durante timeout + 60 s. C1 enumera g y generaciones pendientes sin descartar ULID menores. | Queja tras el último conteo y PUT tardío de g con ULID inferior. Ningún envío al afectado. | Operaciones compara enumerados y aplicados por eventId en tabla nueva y conserva evidencia del drenaje. | §7.4, §10.4, §17 · 7, 8, 10, 13 |
| T5.11 · P-12(c,d) | C2 sobre g+1 hasta una pasada sin pendientes. Fusionar listas desde PITR menos una hora, conciliar UNCERTAIN y SENT. Reapertura por proveedor. | Cortar entre S3 y tabla, y fallar escritura después de C2 con worker listo. PENDING_BARRIER bloquea ambos canales hasta conciliar. | Acreditar C1 y C2 comunes. Habilitar cada proveedor solo con lista propia y conciliación completa. Simular un canal pendiente. | §10.4–5, §12, §17 · 8, 10, 12, 13 |
| T5.12 · P1 | P1 tras T5.13. Usar finalAt o closedAt + 90 días aunque el objeto siga presente. Preservar el replay resuelto. | Antes de vencer, ausencia da 503 UNAVAILABLE con métrica. Al vencer, 409 SOURCE_PAYLOAD_EXPIRED para correcciones y reentregas de documentos o filas. | Comparar respuestas, ausencia de intenciones nuevas y DLQ en entorno de ensayo. | §4.1, §7.5, §9, §10.5 · 1, 10, 13 |
| T5.13 · D4 | R2. GOVERNANCE 97 días al escribir, finalAt atómico, ampliación al cierre y barrido diario por versión. Denegar bypass, réplica a 120 días y delta en §13. | Seis escenarios de R2.8. Cierre tardío, normal a día 97, atascado, histórico sin fecha, ausente y borrado completo sin marcadores. | Comprobar versión, retención efectiva, coste y conciliación de huérfanos en dev. | §7.4–5, §13 · 1, 2, 10, 11 |

#### Decisiones de restauración

Aplican [R1–R3](reviews/stage-5-plan.md#decisiones). Con la congelación acreditada, la tabla nueva y el inventario de S3 avanzan en paralelo. Validar la tabla antes del replay. Recuperar referencias antes de series. La reapertura por proveedor y el cambio de tabla requieren la evidencia de cada paso. S3 no se rebobina. T5.13 precede a T5.12.

#### 5c · Ensayo y aceptación final

| Tarea | Entregable | Prueba local | Prueba operativa | Sección e invariantes |
|---|---|---|---|---|
| T5.14 · Runbooks | Guías de congelación, corte, restauración, bloqueo, reversión y reapertura con responsables y evidencia sanitizada. | Recorrido en seco con fallo en cada compuerta y retorno seguro sin perder escrituras. | Operaciones registra operador, punto de retorno, tiempos y series bloqueadas. | §7.4, §9, §10.4, §12 · 5–10, 13 |
| T5.15 · Ensayo local de recuperación | Ejecución en local o CI con dobles y simuladores, conciliación y reversión controlada. | Repetir dos veces desde el mismo corte y contrastar resultados. | Tras revisión, ejecutar T5.2–13, medir RPO/RTO y costo, reconciliar conteos y limpiar solo recursos de ensayo autorizados. | §7.4, §12–13, §17 · 1–13 |
| T5.16 · Aceptación final | Matriz única de pendientes de etapas 2–5 y P-01 a P-15. Evidencia por escenario, SHA, ambiente, responsable y dictamen. | Suite completa, trazabilidad y mutaciones por riesgo. | Operaciones repite controles tempranos y PITR. P-15 únicamente en local o CI aislada. Para controles físicos, contrastar la [evidencia de #259](reports/issue-259-pilot-gates.md). Las excepciones temporales caducaron. Francisco valida seis familias, firma y corrección en certificación, RIDE frente al formato SRI, plantillas por cliente, eventos de correo y alarmas. Separar autorización fiscal de entrega. | §8–10, §13, §16–17 · 1–13 |
| T5.17 · Producción | Promoción, despliegue y reversión documentados. **Requiere el sí de Francisco**. Mantener restricciones particulares de §10.3. | Verificar procedencia del ensamblado, permisos mínimos y negativa de los controles. | Solo tras aceptación y autorización independiente, comprobar alarmas, humo y punto de retorno. Esta planificación no autoriza operar. | §10.3, §11–12, §16 · 1–13 |

### Pendientes identificados en T0.3

- **T2.1.** La respuesta ante `WriteConflict` previo a `COMMITTED` es `409 ADMISSION_IN_PROGRESS` con `Retry-After`. El valor inicial propuesto y el criterio de prueba están en el [dictamen de T2.1](reviews/T2.1.md).
- **T2.8 o etapa 5.** Añadir el listado por prefijo a `ObjectStore` y su prueba de contrato en la primera tarea que lo necesite para enumerar supresiones (§10.4) o para restauración (§7.4).

## 3. Flujo por tarea

1. Francisco abre la tarea en Codex con el **prompt de arranque** (§5).
2. Codex implementa en su rama, ejecuta lint, tipos y pruebas, y escribe el reporte.
3. Francisco me envía el **reporte + el diff** (o el enlace del PR si el repositorio está en GitHub y me da acceso).
4. Reviso contra la arquitectura y los invariantes de `AGENTS.md` y devuelvo un dictamen: **Aprobado**, **Cambios menores** o **Cambios requeridos**, con la lista exacta de correcciones.
5. Si hay cambios, Francisco le pasa a Codex mi dictamen con el **prompt de corrección** (§5).
6. Con el dictamen "Aprobado", Francisco fusiona y, si aplica, despliega y ejecuta las pruebas de integración.

## 4. Plantilla de reporte (`docs/reports/T<x>.<n>.md`)

```markdown
# T<x>.<n> · <título>

## Resumen
<qué se implementó, en 3–5 líneas>

## Archivos
| Archivo | Cambio |
|---|---|

## Invariantes de AGENTS.md tocados
| # | Cómo se garantiza | Prueba que lo demuestra |
|---|---|---|

## Pruebas
- Nuevas: <lista>
- Pruebas P-xx de §17 cubiertas: <total / parcial / ninguna>
- Salida de: ruff check, ruff format --check, mypy src, pytest -m "not integration"
  <pegar salida resumida>

## Desviaciones de la arquitectura
<ninguna | sección, qué y por qué>

## Preguntas para el arquitecto
<lista o "ninguna">

## Pendiente para Francisco
<despliegues, pruebas de integración, datos o credenciales necesarias>
```

## 5. Prompts

**Arranque de una tarea:**

```
Lee AGENTS.md, docs/IMPLEMENTATION_PLAN.md y las secciones de
docs/architecture/ARCHITECTURE_v3_4.md citadas por la tarea T<x>.<n>.
Implementa únicamente la tarea T<x>.<n> según su alcance y criterio de terminado.
Respeta los invariantes de AGENTS.md §5 y cita la sección de arquitectura en el
código donde los implementes. Escribe primero las pruebas del criterio de
terminado. Al final ejecuta lint, tipos y pruebas, y crea
docs/reports/T<x>.<n>.md con la plantilla del plan. Si encuentras una ambigüedad
en la arquitectura, no la resuelvas: regístrala en "Preguntas para el arquitecto"
y aplica la opción más conservadora.
```

**Corrección tras mi revisión:**

```
Aplica las correcciones del dictamen adjunto de la revisión de T<x>.<n>, una por
una y en el orden indicado. No hagas cambios fuera de ese alcance. Actualiza
docs/reports/T<x>.<n>.md con una sección "Correcciones de la revisión" que
indique, para cada punto del dictamen, qué cambiaste y qué prueba lo demuestra.
Vuelve a ejecutar lint, tipos y pruebas y pega la salida.
```
