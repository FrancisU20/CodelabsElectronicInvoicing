# Plan de implementación · CodelabsElectronicInvoicing

**Base:** `docs/architecture/ARCHITECTURE_v3_4.md` · **Reglas:** `AGENTS.md`
**Modelo de trabajo:** Codex implementa una tarea por PR → reporte en `docs/reports/` → revisión del arquitecto (Claude) → Francisco fusiona y, cuando aplica, despliega.

---

## 1. Principios

- **Tareas del tamaño de un PR:** entre 300 y 800 líneas netas, revisables en una sesión.
- **Primero el dominio, después la nube:** cada protocolo crítico se implementa y se prueba con fakes antes de tocar AWS.
- **Las pruebas de §17 son la meta:** cada tarea indica qué pruebas P-xx deja escritas o habilita.
- **Sin despliegues por Codex:** Francisco ejecuta `cdk deploy` y las pruebas de integración en `dev`.

## 2. Tareas

### Etapa 0 · Fundaciones

| Tarea | Alcance | Criterio de terminado | Arquitectura |
|---|---|---|---|
| **T0.1** Repositorio y calidad | Estructura de §4 de `AGENTS.md`; `pyproject.toml` con `uv`; `ruff`, `mypy --strict`, `pytest`, `hypothesis`; pre-commit; workflow de CI (lint, tipos y pruebas unitarias en cada PR) | CI en verde con una prueba trivial; `uv run` reproduce todo localmente | — |
| **T0.2** Núcleo de dominio | `domain/`: clave de acceso de 49 dígitos con módulo 11; fecha civil por zona IANA (`America/Guayaquil`, `Pacific/Galapagos`); hash canónico de payload; `admissionKey`; `UUIDv5` de filas; codificación `SEQ#` de 20 dígitos; estados fiscales y de entrega como enums con sus transiciones permitidas | Pruebas con `hypothesis`: clave siempre de 49 dígitos con verificador válido; padding ordenable (9→10, 99→100); medianoche en Galápagos; transiciones inválidas rechazadas | §2.2, §4.1, §5, §6.1 |
| **T0.3** Puertos y fakes | `ports/` (`ObjectStore`, `StateStore`, `Queue`, `ControlParams`, `SriClient`, `EmailSender`, `XmlSigner`, `Clock`, `FaultInjector`) y sus fakes con semántica real: `If-None-Match`, transacciones todo-o-nada, condiciones, lectura fuerte | Pruebas de contrato que **cada fake y cada adaptador futuro** deben pasar (`tests/contracts/`) | §3, §7 |
| **T0.4** Infraestructura base (CDK) | Stacks: `FoundationStack` (tabla `invoicing` con PITR y GSIs, buckets con versionado, Object Lock y Bucket Keys según §7.5, parámetro SSM de control de correo); `EvidenceStack` (buckets de destino); `CiOidcStack` (roles OIDC por cuenta con trust exacto); runbook de creación de las cuatro cuentas | `cdk synth` sin errores; pruebas de aserciones CDK (políticas, Object Lock, PITR, trust OIDC con `sub` exacto); runbook en `docs/runbooks/accounts.md` | §1.1, §1.2, §7.5, §12 |
| **T0.5** Spike del firmante XAdES | Comparar una librería Python y `xades4j` (Java) firmando una factura XML de ejemplo; verificador independiente; script local `tools/spike_sign_and_send.py` que Francisco ejecuta con **su** certificado contra `celcer` | Informe comparativo en el reporte; XML firmado que valida contra el XSD; **evidencia de Francisco**: `RECIBIDA` y `AUTORIZADO` en pruebas. El certificado nunca entra al repositorio. | §2.2, ADR 011 |
| **T0.6** Simuladores | `simulators/sri`: recepción y autorización SOAP con escenarios configurables (`RECIBIDA`, `DEVUELTA` por código, código 70, timeout, respuesta perdida, sin coincidencias, latencia). `simulators/email`: aceptación, 5xx tras aceptación, eventos tardíos, quejas fuera de orden | Ambos simuladores usables desde las pruebas y desplegables en `dev`; escenarios documentados | §1.1, §5.1, §10 |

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
| **T2.11** Capacidad y reputación de correo | Conciliación diaria del saldo del plan gratuito de Brevo con las reservas abiertas, capacidad en bandas por emisor, suspensión por reputación sin conmutación y alarmas operativas | P-13 (saldo); §10.1 (suspensión por emisor); aserciones CDK de programación, alarmas e IAM | §6.2, §9, §10.1, §10.2, §11, §13 |
| **T2.13** Integración privada por cliente | Piloto Codelabs con el JSON canónico, selección por identidad y emisor autorizados y admisión existente | Replay incluso con fallo del adaptador, aislamiento y síntesis de IAM | §3, §4.1, §9 |
| **T2.14** Generador privado de RIDE | Extraer generación y archivo, entregar referencias a `delivery-worker` y conservar la descarga | Reintentos conservan versión, rechazo de otro emisor o ambiente y permisos del generador | §3, §9, §10.5 |
| **T2.15** Plantillas por emisor | Catálogo versionado de correo y RIDE, propiedad por cliente y publicación por ambiente | Aislamiento de dos emisores y reversión de versiones | §9, §10 |
| **T2.12** Cierre de la etapa 2 | Pruebas de aceptación ejecutables con `pytest -m integration` contra `dev`, con evidencia sanitizada | P-01, P-02 (a)(b)(c), P-03, P-04, P-10, P-11 y P-12 (a)(c)(d) | §16, §17 |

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

Antes del primer despliegue en dev, Francisco conserva la audiencia del segundo cliente en `stage2.devAudiences` (O3). Antes de la aceptación de etapa 3 en dev, se explica la demora de despacho del issue #38. El ensayo P-03 secuencia 1 y P-05 con restauración siguen en etapa 5.

#### 3d · Aceptación final de las seis familias · #77

Ejecutar en una sola campaña después de integrar T3.8. Cada tarea conserva sus pruebas locales y su revisión antes de entrar en dev. La campaña agrupa el trabajo externo pendiente. La fusión del plan no cierra #77 ni autoriza despliegues, publicaciones, cambios de perfiles o acceso a servicios.

| Tarea | Entregable y responsable | Prueba y resultado exigido | Sección |
|---|---|---|---|
| T3.9 · Preparación | Desarrollo registra SHA, Quality y dictámenes de 3a–3c. Operaciones coteja el inventario privado antes de un despliegue autorizado. | O3 conserva las dos audiencias. Registrar versiones previas, reversión, perfiles, generación, alarmas y DLQ de base. Si el diff excede el alcance, detener la campaña. | §1.1, §9, T3.1–T3.8 |
| T3.10 · Plantillas | Operaciones revisa por cliente y ambiente HTML, texto y RIDE antes de habilitar 03, 04, 05, 06 o 07. Con autorización de Francisco, republica una sola vez el correo de Codelabs en dev sobre el runtime compatible. | Comprobar título, `total_label` y `amount_text`, importes en USD y 06 sin USD ni importe vacío. Probar «Total retenido» en 07, destinatario, XML y PDF adjuntos, RUC Proveedor, revisión fijada al reintentar y reversión a la revisión anterior. Registrar envío y recepción en buzón autorizado o entrega física cuando falte correo. | §10.3, §10.5, T3.5–T3.8 |
| T3.11 · Simuladores | Desarrollo ejecuta la matriz inferior sin certificados reales. Operaciones revisa controles del ambiente autorizado. | Para cada familia, puerta cerrada si corresponde, aislamiento P-07, XSD, firma, clave y serie, 202 solo tras COMMITTED, una recepción normal, AUTHORIZED y replay sin duplicar número ni evidencia. Comprobar feed, RIDE y correo. Sin alarmas nuevas, M2mClient1 OK, DLQ vacías y sin fallos de consumidor ni generación obsoleta. | §4.1, §6, §7.2, §9, §10 |
| T3.12 · Certificación | Francisco ejecuta en celcer fuera de dev con su certificado local y autorización expresa. | Registrar RECIBIDA y AUTORIZADO por familia. Ejecutar los casos 1, 5 y 7 de [criterios SRI](reviews/T3.2-sri-criteria.md) según su alcance. Para 5, corregir error 52 con misma clave y revisión 2. Para 7, corregir 1042 tras 1044 sin retroceder la serie. Si un caso exigido no se reproduce, registrarlo como bloqueado en #77 con evidencia y responsable. Impide el cierre de la aceptación, pero no el desarrollo de la siguiente etapa. | §2.2, §5.1, §7.2 |
| T3.13 · Cierre | Desarrollo documenta en `docs/reports/stage-3-acceptance.md` y arquitectura revisa el SHA final. | Por caso registrar fecha, ambiente, SHA, familia, precondición, resultado esperado y observado, huella de 12 caracteres, evidencia y responsable. Usar estados pendiente, aprobado, fallido o bloqueado. Omitir XML, datos personales, certificados, identificadores completos y secretos. Cerrar #77 solo tras aprobar los casos de etapa 3 y comprobar el estado final de perfiles. | §9, §17 |

**Matriz por familia.** Los controles negativos y de concurrencia se ejecutan con simuladores. Las pruebas en celcer se limitan a los escenarios autorizados.

| Tipo | Comprobación adicional |
|---|---|
| 01 | Factura base nueva posterior a T3.7 con comprador identificado, huella, contadores y tarifas. Usarla en 04 y 05. |
| 04 | Nota autorizada. Probar tarifa histórica, consumidor final, tope acumulado igual al importe de factura y anulación concurrente. Los débitos no amplían el crédito. |
| 05 | Nota autorizada sobre la factura nueva. En celcer corregir una devolución con la misma clave. Verificar motivos, impuestos, bloqueo de anulación y liberación del saldo al cierre o anulación confirmada. Factura histórica sin huella o contador devuelve 422. |
| 06 | Guía autorizada con un destinatario, placa y fechas. Comprobar inicio del traslado en correo y corrección tras devolución. |
| 07 | Retención ATS autorizada con sustento admitido. Verificar redondeo, detalle de impuestos, total retenido y corrección tras devolución. Probar obligatoriamente el 03 autorizado como sustento. |
| 03 | Liquidación en certificación con proveedor, causal, detalle y valores. Comprobar la entrega y corrección. Simular el bloqueo de PRODUCTION aun con la puerta activa. Conservar el criterio de §10.3 como requisito independiente de salida. |

**Evidencia y dependencias.** Vincular los resultados ya aceptados de [#38](reviews/issue-38.md), [#54](reviews/issue-54.md) y [#59](reviews/issue-59.md) de los PR #58 y #64. Repetir solo ante cambios relacionados o regresión. Registrar en #77 la cobertura de #43 y #45–#47, incluidos los diez casos de simulador de T3.2, P-03 y P-05 sin restauración, P-06 individual y P-09 de corrección, reentrega y anulación con ambas claves de transporte. Usar las referencias de negocio originales y verificar replay a 30 días con reloj controlado. Revisar por separado los seguimientos técnicos #34–#36 y el registro del proveedor antes de producción.

La etapa 4 conserva P-02 de lotes, P-06 con lote retenido, P-08, P-09 de lotes y P-15. La etapa 5 conserva P-02(d)(e), P-03 secuencia 1, P-05 y P-09 con restauración y P-12 completo. En el cierre de etapa 3 se enlazan estos casos con su etapa responsable, sin declararlos aprobados. Ningún resultado habilita por sí solo una familia en producción.

### Etapas 4 y 5 · Resumen

| Etapa | Tareas previstas |
|---|---|
| **4 · Masivo** | Lotes en línea y por manifiesto, `batch-importer` con checkpoint, contadores transaccionales; P-02 en lotes, P-08, P-15 |
| **5 · Producción** | `restore-orchestrator` (§7.4 y §10.4), P-02 (d)(e), P-03 secuencia 1, P-05, P-12 completo, ensayo de restauración en `dev`; runbooks; despliegue en `prod` |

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
