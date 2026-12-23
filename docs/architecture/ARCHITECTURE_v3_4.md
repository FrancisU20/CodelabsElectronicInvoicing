# CodelabsElectronicInvoicing
## Arquitectura de una API SaaS de comprobantes electrónicos del SRI (Ecuador) sobre AWS

**CodeLabs · Versión 3.4 (diseño cerrado para implementar el piloto) · 9 de diciembre de 2026**

> **Objetivo:** segura, escalable y barata; 100 % serverless en AWS; sin costo fijo de cómputo.
> **Convención:** documento en español; identificadores técnicos (endpoints, tablas, atributos, colas, funciones y código) en inglés.
> **Vigencia.** Aplicar el [mapa operativo del ADR 013](decisions/dev_celcer.md#mapa-operativo) y el [perfil del piloto](decisions/production_pilot.md). Consultar [trazabilidad](TRACEABILITY.md) para la cobertura por versión.
> **Marcas:** `[PUB]` tarifa pública regional · `[COT]` cotización comercial pendiente · `[MED]` consumo o valor que se mide en el piloto.

---

## 0. Resumen de cambios

### 0.1 Decisiones vigentes de v1 a v3.1

- **Plataforma:** Lambda arm64, Parameter Store `SecureString`, SQS fair queues y SES como plan A con Brevo como plan B.
- **Cuentas:** cuatro cuentas en AWS Organizations: administración (sin cargas), `dev`, `prod` y `evidence`.
- **Certificados reales:** custodia de Codelabs en dev aislado para Celcer y en producción para ambiente 2. Ver [ADR 013](decisions/dev_celcer.md).
- **Numeración:**
  - el ERP es el dueño;
  - adjudicación condicional en `claim/`;
  - evidencia por revisión e intento fuera de PITR;
  - conflictos detectados después del `202` reportados como resultado asíncrono.
- **Firma:** función `signer` separada, con ABAC y cotejo del certificado en cada firma.
- **Procesamiento:**
  - outbox con intenciones hasta `DONE`;
  - `SUBMITTING` con fencing;
  - limitador SOAP por llamadas simultáneas y por llamadas por segundo;
  - contadores de lote transaccionales.
- **Feed:** `lastSeq` y `SK = SEQ#<20 dígitos>`.
- **Seguridad:** token de 4 h y bloqueo de API en ≤ 60 s.
- **Correo:** desde la emisión, con ámbitos de supresión separados por dirección, emisor y cuenta.
- **Archivo:** XML y PDF entregado con hash en S3 Standard, replicados a `evidence`.

### 0.2 Cierres documentales que se conservan sin cambios

H-01, H-03, H-16, H-20, H-24 y H-27 (verificación de la v3.1).

### 0.3 Cambios de v3.1 a v3.2

Los 11 hallazgos parciales: **H-02, H-05, H-07, H-08, H-09, H-10, H-12, H-13, H-14, H-25 y H-31**.

### 0.4 Cambios de v3.2 a v3.3

Tres bloqueos de la verificación de la v3.2 y la corrección del presupuesto:

1. **Reserva exclusiva por propietario** (H-02, H-05), con activación explícita de la admisión y de la reserva y recuperación del caso `COMMITTED + PENDING`.
2. **Generaciones de ingreso** (H-13) que separan los eventos persistidos de los aplicados en los cortes del correo.
3. **Turno de serie** conservado hasta el resultado de la recepción (H-09).
4. **Presupuesto** (H-25): subtotal de 1 millón corregido a USD 537,65 y marcas `[PUB]`, `[MED]` y `[COT]` separadas.

Se incorpora además el pulido opcional. La tabla de cierre está en **§18**.

### 0.5 Cambios de v3.3 a v3.4

Tres intercalaciones de la verificación de la v3.3:

1. **Cambio legítimo de propietario tras un abandono** durante la recuperación (§7.4, paso 3).
2. **Barrera de supresión** antes del PUT en el ingreso normal (§10.4).
3. **Intento nuevo tras R1** con el turno retenido (§7.2).

Más el etiquetado de `F` en §13.3. Tabla de cierre en **§18.0**.

---

## 1. Decisión

API REST asíncrona en AWS con **API Gateway HTTP API, Lambda arm64, DynamoDB on-demand, SQS Standard con fair queues, S3 y SES**, con Brevo como respaldo. Un repositorio, dominio modular, despliegue con AWS CDK.

El contrato separa tres hechos independientes:

1. **Solicitud aceptada:** existe la decisión de admisión `COMMITTED` en S3 (§4.1). Es la **única frontera de confirmación**.
2. **Comprobante autorizado:** respuesta oficial del SRI.
3. **Entrega al receptor:** correo o entrega física registrada por el ERP.

**Se conserva del diseño original:**
- Outbox en la transacción local de PowerBuilder.
- `202` solo después de la custodia durable.
- Un único dueño por serie.
- Bytes firmados guardados antes de SOAP.
- Estado fiscal separado del estado de entrega.
- Un mismo motor para emisión individual y masiva.

### 1.1 Cuentas y ambientes fiscales

| Cuenta | Función | Cargas de trabajo |
|---|---|---|
| Administración | Organizations, SCP, IAM Identity Center, facturación | Ninguna |
| `dev` | Certificación fiscal | Única aplicación contra Celcer. Ver [ADR 013](decisions/dev_celcer.md). |
| `prod` | Clientes en producción | Aplicación fiscal de ambiente 2 |
| `evidence` | Réplica de evidencias, admisiones, entregas y supresiones | Solo buckets de destino y sus claves |

| Aspecto | Pruebas locales y CI | `dev-celcer` · `CERTIFICATION` | `prod` · `PRODUCTION` |
|---|---|---|---|
| Destino SOAP | Simulador | `celcer.sri.gob.ec` (ambiente 1) | `cel.sri.gob.ec` (ambiente 2) |
| Certificados | Sintéticos | Reales del emisor | Reales del emisor |
| Colas, roles, destinos, series | Dobles de prueba | Propios del ambiente fiscal | Propios del ambiente fiscal |
| Correo | `SimulatedEmailSender` sin envío externo | Entrega física por defecto o [SES controlado](../runbooks/dev_ses.md) | SES (plan A) y Brevo (plan B) |
| Webhooks de correo | Eventos sintéticos | SNS solo con el perfil SES | SES por SNS. Brevo por consulta del identificador de cada intento, con webhook cerrado |

**Reglas:**
- En dev, solo dev-celcer admite material real. Ningún trabajo histórico puede entrar a Celcer.
- `fiscalEnvironment`, `issuerId` y `activationGeneration` se fijan al admitir.
- Al promover un emisor se incrementa `activationGeneration`. El trabajo de la generación anterior solo se procesa en `CERTIFICATION` o se cancela.
- El `signer` verifica el ambiente en el XML y en la clave de acceso. Cada despachador SOAP tiene su destino fijo.
- La promoción a `PRODUCTION` exige doble aprobación.

### 1.2 Despliegue

- CDK con `DevStage`, `ProdStage` y `EvidenceStage`. Cada destino tiene recursos propios. Para certificación funcional se sintetiza exclusivamente DevStage según el [ADR 013](decisions/dev_celcer.md). El ensamblado general excluye las dos pilas de certificación de ProdStage. EvidenceStage conserva las réplicas históricas.
- El [mapa operativo](decisions/dev_celcer.md#mapa-operativo) distingue la rama de integración de la cuenta de dev. Verificar el destino físico y el inventario antes de crear recursos. Ningún reporte histórico autoriza un despliegue.
- El [despachador de GitHub](ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc) verifica identidad OIDC o procedencia del build. No asume roles ni despliega. Mantener sin aprovisionar el rol de producción.
- La [operación manual por SSO](../runbooks/deploy_prod.md) requiere autorización, cuenta y región verificadas, build de Quality por push al HEAD de `master` procedente de una fusión, digest y diferencial revisados. Fijar acciones por SHA y limitar `PassRole`, CloudFormation y bootstrap CDK. Solo Francisco tiene escritura.
- Prueba negativa en CI: `dev` no tiene permisos en `prod` ni en `evidence`.
- Acceso humano con IAM Identity Center y MFA.

---

## 2. Requisitos del esquema ecuatoriano

La ficha técnica del SRI es la **2.34 (julio de 2026)**. La **transmisión inmediata** rige desde el 1 de enero de 2026 y se mide desde la generación hasta el primer intento y hasta la recepción efectiva.
[Catálogo oficial y XSD](https://www.sri.gob.ec/nl-BE/facturacion-electronica) · [Transmisión inmediata](https://www.sri.gob.ec/detalle-noticias?idnoticia=1240&marquesina=1)

| Código | Comprobante | XSD publicados | Qué valida el módulo |
|---|---|---|---|
| 01 | Factura | 1.0.0, 1.1.0, 2.0.0, 2.1.0 | Adquirente, detalle, descuentos, bases, impuestos, totales, pagos y campos sectoriales. Transporte: código auxiliar por ítem y placa en `infoFactura` (anexo 25). |
| 03 | Liquidación de compra | 1.0.0, 1.1.0 | Vendedor, detalle, causal y valores. Entrega y firma según el criterio de §10.3. |
| 04 | Nota de crédito | 1.0.0, 1.1.0 | Documento afectado, motivo, valor y tributos. |
| 05 | Nota de débito | 1.0.0 | Documento afectado, motivos, valores e impuestos. |
| 06 | Guía de remisión | 1.0.0, 1.1.0 | Transportista, placa, fechas, partida, destinatarios y bienes. |
| 07 | Retención | 1.0.0, 2.0.0 | Sujeto retenido, período, sustentos, bases, códigos, porcentajes y valores (versión ATS). |

- Contrato JSON discriminado por `documentType`, con decimal exacto.
- El servidor selecciona el perfil XSD según fecha, régimen y emisor. Un perfil se habilita solo con casos autorizados en `CERTIFICATION`.

### 2.1 Matriz de cumplimiento

| Obligación | Reflejo en el producto | Evidencia para liberar |
|---|---|---|
| Registro del proveedor | Establecimiento y actividad exclusivos según NAC-DGERCGC26-00000027 | RUC actualizado y constancia |
| Identificación del proveedor | Campo `RUC Proveedor` en información adicional y en el RIDE (anexo 26) | XML y RIDE de los seis tipos |
| Habilitación y firma | Ambiente, establecimientos, puntos, certificado vigente, titular y facultad | Firma aceptada en `CERTIFICATION` |
| Transmisión inmediata | Firma y envío en cuanto hay trabajo; contrapresión antes de aceptar carga no despachable | Marcas de admisión, firma, intentos y recepción |
| Notificación y archivo | Matriz de §10.3; conservación de 7 años; exportación | XML, PDF entregado con hash, eventos de entrega, restauración probada |
| Corrección y anulación | Original, causa, revisiones y respuesta oficial | Expediente conciliado |

Fuentes: [RO suplemento 335](https://www.registroficial.gob.ec/quinto-suplemento-no-335/) · [Registro de proveedores](https://www.sri.gob.ec/detalle-noticias?idnoticia=1318&marquesina=1) · [Resolución 233](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/32be159b-8d66-47ad-86da-4d674321da7a/NAC-DGERCGC18-00000233.pdf) · [FAQ SRI](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/cef82829-f261-4374-a45c-96adb2c3ace8/Preguntas%2Bfrecuentes%2Bfacturaci%EF%BF%BDn%2Belectr%EF%BF%BDnica.pdf#page=6)

### 2.2 Clave de acceso, fecha, firma y servicios

- **Clave de 49 dígitos:** fecha ddmmaaaa (8), tipo (2), RUC (13), ambiente (1), establecimiento (3), punto (3), secuencial (9), código numérico (8), tipo de emisión (1) y verificador módulo 11 (1).
- **Fecha civil** según la zona IANA del establecimiento (`America/Guayaquil` o `Pacific/Galapagos`).
- Componentes de la clave persistidos antes del primer envío.
- **Firma XAdES-BES 1.3.2 enveloped**, con verificación de los bytes finales.

| Ambiente SRI | Recepción | Autorización |
|---|---|---|
| 1 · Pruebas | [WSDL](https://celcer.sri.gob.ec/comprobantes-electronicos-ws/RecepcionComprobantesOffline?wsdl) | [WSDL](https://celcer.sri.gob.ec/comprobantes-electronicos-ws/AutorizacionComprobantesOffline?wsdl) |
| 2 · Producción | [WSDL](https://cel.sri.gob.ec/comprobantes-electronicos-ws/RecepcionComprobantesOffline?wsdl) | [WSDL](https://cel.sri.gob.ec/comprobantes-electronicos-ws/AutorizacionComprobantesOffline?wsdl) |

- `validarComprobante` y `autorizacionComprobante`. Los lotes se despachan como envíos SOAP individuales.
- **Código 70 y rechazos corregibles:** según la ficha vigente; las causales de retransmisión están en §5.1.
- **Anulaciones:** expediente, sin anulación automática.
[Ficha 2.34](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/f8d9bb36-5632-4f96-b463-b9265b55338c/FICHA%20TE%CC%81CNICA%20COMPROBANTES%20ELECTRO%CC%81NICOS%20ESQUEMA%20OFFLINE%20Versio%CC%81n%202.34.pdf) · [Resolución 14](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar?id=137046a6-787c-47fb-a2d7-176595d292dc&nombre=NAC-DGERCGC25-00000014.pdf) · [Reforma 17](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar?id=e98fc8a6-299e-4ea9-8de7-2f6c70dbb4f5&nombre=NAC-DGERCGC25-00000017.pdf)

---

## 3. Componentes

| Componente | Responsabilidad | Permisos clave |
|---|---|---|
| `api` | JWT, bloqueo de cliente, autorización cliente ↔ emisor, validación, **admisión en cuatro pasos (§4.1)**, activación, consultas, emisión de URLs de descarga | `admissions/`: crear anchor y decisión `COMMITTED` (solo `If-None-Match`); transacciones de admisión; sin certificados |
| `client-codelabs` | Adaptador privado del piloto de facturas en dev. La API lo selecciona tras autorizar cliente y emisor | Solo invocado por la API por alias exacto, sin acceso a evidencia fiscal |
| `admission-activator` | Activa admisiones con decisión `COMMITTED` sin activar (reintento de la `api`, lecturas que se autocorrigen, restauración) | Lectura de `admissions/`; transacción de activación |
| `outbox-publisher` | Publica **solo ítems `INTENT#`** en estado `PENDING` | Colas e intenciones |
| `issue-interactive` / `issue-bulk` | Despacho serializado por serie, adjudicación, XML, XSD, `signer`, SOAP de recepción | Sin claves privadas |
| `signer` | Vínculo documento–emisor–ambiente, cotejo del certificado, firma | Única con acceso a certificados |
| `authorization-poller` | `autorizacionComprobante` | Sin certificados |
| `batch-importer` | Filas del manifiesto o del anchor; **solo lotes activados** | Lectura de `manifests/` y `admissions/` |
| `ride-generator` | Valida la referencia firmada, genera el RIDE y archiva la variante de la revisión | Lectura de `signed/` y escritura condicional en `delivered/` |
| `delivery-worker` | Solicita el RIDE por referencia, aplica `GuardedEmailSender` y mantiene el **diario de entregas en S3 (§10.5)** | Envío SES/Brevo, invocación privada del generador y escritura en `deliveries/` |
| `email-events-ingress` | Eventos SES del piloto, validación de ambiente y custodia en S3 antes del acuse | Sin permiso de envío; escritura en `email-events/` y `suppressions/` |
| `reconciler` | Intenciones vencidas, documentos y entregas inciertos, decisiones `ABANDONED`, huecos de serie | Lectura y escritura de estado; decisión `ABANDONED` en `admissions/` |
| `restore-orchestrator` | Procedimiento de §7.4 con compuertas manuales | Solo durante una restauración |

**Control de correo fuera de la tabla:** parámetro SSM `/invoicing/<env>/email/control` (§10.4). Sobrevive a PITR porque no está en DynamoDB.

```mermaid
flowchart TD
    ERP["ERP + outbox y diario de numeración"] --> CONN["Conector (HTTPS saliente)"]
    CONN --> API["HTTP API + api"]
    CONN -. "manifiesto" .-> S3UP["S3 staging/"]
    API --> ANCH["S3 admissions/ anchor"]
    API --> PEND["DynamoDB: ADMISSION_PENDING + reservas"]
    API --> DEC["S3 admissions/ decisión COMMITTED"]
    DEC --> ACT["Activación: HEADER ACCEPTED + INTENT + feed"]
    ACTV["admission-activator"] --> ACT
    ACT --> PUB["Streams → outbox-publisher (solo INTENT)"]
    REC["reconciler"] --> DEC
    PUB --> QI["SQS issue-interactive / issue-bulk"]
    QI --> WRK["issue-interactive / issue-bulk"]
    WRK --> CLAIM["S3 claim/"]
    WRK --> SIG["signer"]
    WRK --> LIM["Limitador SOAP"]
    WRK --> SRIR["SRI recepción"]
    WRK --> EVID["S3 signed/ y attempts/"]
    PUB --> QA["SQS authorization"] --> AUTH["authorization-poller"] --> SRIA["SRI autorización"]
    PUB --> QD["SQS delivery"] --> MAIL["delivery-worker"]
    MAIL --> DLV["S3 deliveries/"]
    CTRL["SSM email/control"] --> MAIL
    MAIL --> SES["Plan A: SES"]
    MAIL -. "envíos nuevos, fallo clasificado" .-> BREVO["Plan B: Brevo"]
    SES --> ING["email-events-ingress"]
    BREVO --> ING
    ING --> SUP["S3 email-events/ y suppressions/"]
    ANCH --> REPL["Réplica a evidence"]
    DEC --> REPL
    EVID --> REPL
    DLV --> REPL
    SUP --> REPL
```

---

## 4. Recorrido de una venta

1. **Origen de la venta.** En modalidad automática el operador conserva el cuerpo, `externalId` y la clave de idempotencia para reintentar la misma operación. Consulta el número asignado mediante el identificador devuelto. En modalidad externa se aplica el flujo siguiente.
   - PowerBuilder confirma en una transacción local la venta, la pareja `(fiscalSeries, sequential) ↔ externalId` y el pendiente.
   - El conector publica **en orden de secuencial por serie** y conserva el pendiente hasta recibir `202`.
2. **Admisión** en cuatro pasos (§4.1). El `202` se responde cuando existe la decisión `COMMITTED`.
3. **Emisión:**
   - La intención de emisión nace en la activación. Antes de ella no existe trabajo procesable.
   - El worker toma el documento con versión y `fenceToken`.
   - **Toma del turno de la serie** (§7.2): adjudicación en `claim/`, XML, XSD y `signer`.
   - `signed/`, `attempts/<id>.request.json` y `SUBMITTING`.
   - Slot y token del limitador, y `validarComprobante`, **siempre con el turno retenido**.
   - `attempts/<id>.result.json` y liberación condicional del turno según el resultado de la recepción.
4. **Autorización.**
   - Primera consulta a 3–5 s.
   - Un timeout, una consulta sin coincidencias o un código 70 → `RECONCILING`.
   - La retransmisión solo ocurre por las causales de §5.1. **El tiempo transcurrido no es una causal.**
5. **Entrega** según la matriz única de §10.3, con diario en S3 (§10.5).
6. **Cierre.** El conector lee el feed (§6.1).

### 4.1 Admisión con frontera única de confirmación (H-02)

Se aplica a todo POST mutante: documentos, lotes en línea, lotes por manifiesto, correcciones, reentregas y anulaciones.

| Paso | Escritura | Condición | Qué observa el ERP | Si el proceso se detiene aquí |
|---|---|---|---|---|
| 0 | `admissionKey = sha256(env, issuerId, clientId, operation, Idempotency-Key)`. Se resuelve la precedencia (§6.2). Se genera el ID candidato (ULID). | — | Nada | Nada persistido |
| 1 | **Anchor** `admissions/<env>/<issuerId>/<admissionKey>/anchor.json` con ID, operación, clave de negocio, hash canónico y payload (o `manifests/` + `VersionId`) | `If-None-Match: *` | Nada | El reintento lee el anchor y **reutiliza el ID** |
| 2 | **Transacción de reserva exclusiva:** `ADMISSION#<admissionKey>` (`state = PENDING`, ID); reserva de la clave de negocio (`EXT#`/`BATCHREF#`/…) con `state = RESERVED`, **`ownerAdmissionKey`, `resourceId` y `payloadHash`**; `HEADER` con `fiscalStatus = ADMISSION_PENDING` | Reserva **inexistente**, o existente con `ownerAdmissionKey = admissionKey` **y** `resourceId = ID` (reanudación del mismo propietario). Nunca basta con "mismo hash". | `GET` → `404 ADMISSION_NOT_CONFIRMED` | **Sin trabajo procesable:** no hay `INTENT#` ni evento de feed. Si la condición falla, se aplica la **resolución de colisión** (abajo). |
| 3 | **Decisión** `admissions/<…>/<admissionKey>/decision.json` = `{outcome: COMMITTED, id, hash, at}`. Antes de escribirla, la `api` relee la reserva con lectura fuerte y exige `ownerAdmissionKey = admissionKey` y `state = RESERVED`. | `If-None-Match: *` | `POST` → `202`. `GET` → `ACCEPTED` (lectura autocorrectiva) | Admisión **confirmada**. Si falta la activación, la completa el `admission-activator`. |
| 4 | **Transacción de activación (idempotente):** `ADMISSION#.state` `PENDING → ACTIVE`; reserva `RESERVED → ACTIVE`; `HEADER` → `ACCEPTED`; `IDEM#`; `INTENT#` procesable; evento de feed | `ADMISSION#.state = PENDING` **y** `resourceId = ID`; reserva con `ownerAdmissionKey = admissionKey` y `resourceId = ID`. Si `ADMISSION#` ya está `ACTIVE`, no se hace nada. | Estado normal y evento en el feed | Se activa una sola vez: las dos condiciones impiden la doble activación y la activación de un propietario ajeno |

**Resolución de colisión en el paso 2 (H-02, H-05).** Si la transacción falla porque la reserva pertenece a otro `admissionKey`, la `api` relee al ganador con lectura fuerte y aplica la precedencia de §6.2:

| Ganador | Mismo `payloadHash` | Distinto `payloadHash` |
|---|---|---|
| `RESERVED` | `409 ADMISSION_IN_PROGRESS` con `Retry-After` | `409 BUSINESS_KEY_CONFLICT` |
| `ACTIVE` | Replay: `202` con el **ID del ganador** e `Idempotent-Replay: true` | `409 BUSINESS_KEY_CONFLICT` |

- El perdedor escribe `decision.json = {outcome: SUPERSEDED, winnerId}` con `If-None-Match: *`. **Un anchor perdedor nunca puede confirmar**: sin reserva propia, el paso 3 está prohibido.
- Un reintento con la clave del perdedor lee `SUPERSEDED` y responde según el estado actual del ganador (tabla anterior).
- Si el perdedor cae antes de escribir `SUPERSEDED`, su anchor queda sin decisión y sin efecto. Un reintento repite la colisión. Si no hay reintento, el anchor expira por ciclo de vida: se crea con el tag `confirmed=false`, que caduca a los 35 días, y el tag pasa a `confirmed=true` al escribir `COMMITTED`.
- En un lote, la exclusividad de `BATCHREF#` garantiza un solo `batchId` y, por tanto, una sola familia de IDs de fila.

**Reglas:**
- **Frontera única:** solo una decisión `COMMITTED` en S3 convierte una solicitud en aceptada. Antes no hay `202`, ni intención, ni evento, ni firma, ni SOAP.
- **Abandono:** el `reconciler` escribe `decision.json = {outcome: ABANDONED}` con `If-None-Match: *` en las admisiones `PENDING` con más de 15 min. **Solo si gana esa escritura**, libera la reserva con un borrado condicionado a `ownerAdmissionKey = admissionKey` y `state = RESERVED`. Como la `api` y el `reconciler` compiten por la misma clave `decision.json`, solo un resultado puede existir. Si la `api` pierde la carrera, responde `409 ADMISSION_ABANDONED` y el cliente reenvía con una nueva `Idempotency-Key`.
- **Lectura autocorrectiva:** si un `GET` encuentra `ADMISSION_PENDING`, consulta `decision.json` (lectura fuerte en S3). Con `COMMITTED`, responde `ACCEPTED` e invoca la activación idempotente. Sin decisión, responde `404 ADMISSION_NOT_CONFIRMED`.
- **Respuesta HTTP perdida después del paso 3:** el reintento con la misma `Idempotency-Key` encuentra el anchor y la decisión `COMMITTED`. Responde `202` con el mismo ID y `Location` y la cabecera `Idempotent-Replay: true` (§6.2), y asegura la activación.
- **Lote en línea:** las filas viajan en el anchor y tienen `documentId = UUIDv5(batchId, position)`. El `batch-importer` solo procesa lotes con la intención `IMPORT` creada en la activación.
- **Lote por manifiesto:**
  - la copia inmutable en `manifests/` se hace antes del paso 1 y el anchor guarda su `VersionId`;
  - **el manifiesto se conserva mientras el anchor esté en su ventana de recuperación** (§7.5) y tiene Object Lock por ese plazo;
  - un manifiesto sin anchor se elimina a las 24 h, y uno en `staging/` sin copia a `manifests/` nunca fue admitido.
- **Fuente de recuperación:** `admissions/` (anchor + decisión), replicada a `evidence`. Con ella se reconstruye la admisión con el mismo ID en cualquier punto posterior al paso 3 (§7.4).

---

## 5. Modelo de estados

| Estado | Significado | ¿Público? |
|---|---|---|
| `ADMISSION_PENDING` | Reservado; sin decisión | No (`404 ADMISSION_NOT_CONFIRMED`) |
| `ACCEPTED` | Decisión `COMMITTED` (activado o en activación) | Sí |
| `ORDER_HOLD` | Espera turno en la serie (§7.2) | Sí |
| `GAP_DECISION_REQUIRED` | La espera venció y el emisor debe resolver el hueco (§7.2) | Sí |
| `NUMBER_CLAIMED` | Número adjudicado | Sí |
| `CONFLICT` | Terminal. Número de otro documento (`SEQUENTIAL_ALREADY_CLAIMED`) u orden inválido (`DATE_ORDER_VIOLATION`) | Sí |
| `SIGNED` | Revisión firmada archivada | Sí |
| `SUBMITTING` | Intento registrado antes de SOAP | Sí |
| `SRI_RECEIVED` | `RECIBIDA` | Sí |
| `RETURNED` | `DEVUELTA` clasificada | Sí |
| `RECONCILING` | Timeout, código 70, intento abierto o consulta sin coincidencias | Sí |
| `AUTH_PENDING` | Recibida, sin resultado de autorización | Sí |
| `AUTHORIZED` / `NOT_AUTHORIZED` | Resultado oficial | Sí |

### 5.1 Tiempos, escalamiento y retransmisión (H-08)

| Parámetro | Valor inicial | Uso |
|---|---|---|
| `soapConnectTimeout` / `soapReadTimeout` | 3 s / 20 s | — |
| `leaseDuration` | 90 s | ≥ 2 × (connect + read) + persistencia + 30 s |
| Timeout de la Lambda | 60 s | < lease |
| `reconcileAlertAfter` | 60 min `[MED]` | **Solo alerta y escalamiento**, nunca autoriza retransmitir |
| `reconcileEscalateAfter` | 24 h desde `RECIBIDA` o desde el intento | Expediente y gestión con el SRI |

**Causales de retransmisión** (mismos bytes, misma clave):

| Causal | Verificable por | Estado |
|---|---|---|
| R1 · El intento demuestra un fallo **antes de enviar bytes** (DNS, conexión o TLS no establecida). La retransmisión usa un `attemptId` nuevo (§7.2). | CodeLabs, con `attempts/` | Vigente |
| R2 · `DEVUELTA` con un código que, según la ficha vigente, indica que el comprobante no quedó registrado y admite reenvío | CodeLabs con asesor tributario: lista cerrada de códigos de la ficha 2.34 | **Pendiente** (§15). Hasta cerrarla, R2 no se aplica automáticamente. |
| R3 · Confirmación del SRI por canal oficial de que la clave no está registrada | Operación de CodeLabs, con constancia | Manual |

Fuera de R1–R3, el documento permanece en `RECONCILING`. Si pudo haber transmisión, **ninguna cantidad de consultas sin coincidencias acredita un rechazo**. Nunca se genera nueva clave ni nuevo secuencial para resolver una incertidumbre.

**Entrega:** ledger `deliveryRequestId + deliveryAttemptId` con estados monótonos: `PENDING`, `SENT`, `UNCERTAIN`, `REJECTED`, `DELIVERED`, `DEFERRED`, `DEFERRED_QUOTA`, `BOUNCED`, `COMPLAINED`, `POSSIBLE_DUPLICATE`, `PHYSICAL_DELIVERY`, `SUPPRESSED`.

---

## 6. Contrato REST

| Operación | Clave de negocio (permanente) |
|---|---|
| `POST /v1/issuers/{issuerId}/invoices` (y `purchase-settlements`, `credit-notes`, `debit-notes`, `waybills`, `withholding-certificates`) | `externalId` |
| `POST /v1/issuers/{issuerId}/batches` (en línea o con `uploadId`) | `batchExternalId` |
| `POST /v1/issuers/{issuerId}/batch-uploads` | — (no admite; solo entrega la URL de carga) |
| `POST /v1/documents/{id}/corrections` | `correctionId` |
| `POST /v1/documents/{id}/deliveries` | `deliveryRequestId` |
| `POST /v1/documents/{id}/cancellation-requests` | `cancellationRef` |
| `GET /v1/documents/{documentId}`, `/batches/{batchId}`, `/items` | — |
| `GET /v1/issuers/{issuerId}/changes?cursor=` y `/snapshot` | — |
| `POST /v1/issuers/{issuerId}/series/{seriesId}/gap-resolutions` | `gapResolutionId` (§7.2) |
| `POST /v1/documents/{id}/download-urls` (`variant = signed \| authorized \| ride`) | — (§9) |

### Corrección de un documento

`POST /v1/documents/{id}/corrections` exige alcance M2M de escritura y `Idempotency-Key`. El cuerpo contiene `correctionId`, `baseRevision` y el comprobante corregido en `document`. La autorización comprueba el emisor y ambiente del documento vigente. La corrección mantiene el mismo `documentId`, clave de acceso, serie, secuencial y fecha de emisión. La nota de crédito conserva además la factura de origen y el importe de su reserva.

Solo se admite una corrección activa por documento. La operación `CORRECTION` aplica §4.1. Antes del anchor se exige el estado `RETURNED` o `NOT_AUTHORIZED`, la revisión base vigente y una causa corregible según la clasificación de §15 y `correctionEnabled` activo en el perfil. La reserva vincula `CORRREF#<correctionId>` al propietario de la admisión y a la revisión de destino. La activación condiciona la revisión base y crea la revisión siguiente, su permiso e intención de emisión en la misma transacción. El resultado es `202` con el mismo documento y la revisión de la corrección.

Operación administrativa auditada: cerrar sin corrección un expediente `RETURNED` o `NOT_AUTHORIZED` registra la causa y conserva el estado fiscal. Para una nota de crédito, libera el importe reservado una sola vez. El plazo de rectificación de 24 horas se vigila desde la primera evidencia de rechazo, con una alerta antes de vencer y una incidencia al vencer. El reloj no se reinicia con cada revisión y el plazo no rechaza admisiones. Ver el [dictamen normativo de T3.2](../reviews/T3.2-sri-criteria.md#4-plazos-verificados).

### 6.1 Feed de cambios (H-31)

- Cabecera `PK = FEED#<env>#<issuerId>`, `SK = HEAD`, con `lastSeq` numérico.
- Evento: `SK = SEQ#` + decimal de **20 dígitos con ceros a la izquierda**, con los atributos `seq` (numérico) y `eventId`.
- **Escritura:** se lee `lastSeq = n` con lectura fuerte y, en un solo `TransactWriteItems`:
  - `HEAD` con `lastSeq = n+1`, condicionado a `lastSeq = n`;
  - `Put` de `SEQ#pad(n+1)` con `attribute_not_exists(SK)`;
  - el cambio de estado.
- Los eventos solo se crean en la **activación** y en transiciones posteriores, nunca en `ADMISSION_PENDING`.
- **Lectura:** `Query` con `ConsistentRead=true` y `SK BETWEEN SEQ#pad(cursor+1) AND SEQ#99999999999999999999`, paginando con `LastEvaluatedKey`. Nunca se salta un hueco.
- **Cursor:** opaco y firmado con HMAC (ambiente, emisor, generación del feed y última secuencia **entregada**). Retención de 30 días; fuera de cobertura → `410 Gone` y resync. Tras un PITR, nueva generación del feed.
- `HEAD` conserva `feedGeneration` y `oldestAvailableSeq` cuando cambia `lastSeq`. Los eventos nuevos fijan `expiresAt` a 30 días. La lectura comprueba el vencimiento aunque DynamoDB todavía no haya borrado el evento. Si un evento anterior carece de TTL, calcula su edad a partir del ULID de `eventId`. Si encuentra un hueco o un cursor de otra generación, responde `410 FEED_RESYNC_REQUIRED`.
- Las transiciones de entrada o retorno a `ORDER_HOLD` se publican en el feed. Si adjudicar al predecesor devuelve otro documento a `ORDER_HOLD`, ambos cambios reciben secuencias consecutivas en una sola transacción.
- **Snapshot:** en la misma transacción del evento se actualiza `FEED#<env>#<issuerId>/DOC#<documentId>` con la última secuencia, revisión y estado fiscal. Esta proyección se pagina con lectura fuerte y no expira con los eventos. La primera página captura el corte de `HEAD` antes de leer; todas las páginas conservan ese corte y devuelven su `feedCursor`. El ERP termina el snapshot y reanuda cambios desde ese cursor. Debe aplicar únicamente secuencias posteriores a la que ya tiene para cada documento, porque una página puede incluir un estado posterior al corte. Un `HEAD` histórico sin proyección completa devuelve `503 FEED_SNAPSHOT_NOT_READY`.
- `changes` devuelve `events`, `cursor` y `hasMore`. `snapshot` devuelve `documents`, `feedCursor` y `nextPage`. Ambos aceptan `limit` de 1 a 100 y `cursor` en la consulta. `seq` se serializa como cadena decimal para conservar los 20 dígitos posibles.

### 6.2 Idempotencia, precedencia y códigos (H-05)

**Precedencia al recibir un POST:**

1. **Clave de transporte (`admissionKey`)** con anchor existente:
   - mismo hash → se sigue su decisión: `COMMITTED` → replay del recurso original; sin decisión → se continúa desde el paso pendiente; `ABANDONED` → `409 ADMISSION_ABANDONED`;
   - otro hash → `409 IDEMPOTENCY_KEY_REUSED`.
2. **Clave de negocio** existente (aunque la clave de transporte sea nueva):
   - `ACTIVE` y mismo hash → **replay del recurso original**, sin crear anchor;
   - `RESERVED` y mismo hash → `409 ADMISSION_IN_PROGRESS` con `Retry-After`;
   - otro hash → `409 BUSINESS_KEY_CONFLICT`.
3. Sin coincidencias → admisión nueva (§4.1).

**La precedencia se impone también al escribir.** La lectura del paso 0 es solo una optimización. La garantía la da la condición exclusiva del paso 2 (`ownerAdmissionKey`): dos solicitudes simultáneas con distinta `Idempotency-Key` y la misma clave de negocio producen **un solo propietario y un solo ID**, y la perdedora recibe la respuesta de la tabla de colisión de §4.1.

**Código unificado del replay:** se devuelve **siempre `202 Accepted`** con el mismo ID, la misma `Location`, el estado actual en el cuerpo y la cabecera `Idempotent-Replay: true`. Esto aplica dentro y fuera del TTL de 30 días y con clave de transporte nueva o repetida. Repetir la misma operación devuelve el mismo recurso.

**Replay de corrección.** La precedencia anterior se aplica a `CORRECTION` y a `DOC#<id>/CORRREF#<correctionId>`. El replay conserva la revisión adjudicada, con la misma o con otra clave de transporte. Un cambio de contenido bajo el mismo `correctionId` con otra clave de transporte devuelve `409 BUSINESS_KEY_CONFLICT`. Una revisión base distinta de la vigente devuelve `409 REVISION_CONFLICT`. Fuera de los estados elegibles o con una corrección activa devuelve `422 DOCUMENT_NOT_CORRECTABLE`. Un perfil deshabilitado o una causa no corregible devuelve `422 CORRECTION_NOT_ENABLED`.

**Reconstrucción tras PITR** de `CORRREF#`, `DELIVREF#`, `CANCELREF#`, `BATCHREF#` y `EXT#`: las posteriores al punto restaurado salen de las decisiones `COMMITTED` de `admissions/`, porque el anchor contiene la operación y la clave de negocio. Las anteriores están en la tabla restaurada.

**Otros códigos síncronos:** `400` forma, `413 DOCUMENT_TOO_LARGE` si el XML sin firmar supera 3 MiB, `422` negocio, `422` con `INVALID_INVOICE` o `RIMPE_PROFILE_NOT_ENABLED` si el XML no puede generarse en el paso 0, `429` con `Retry-After`, `503` admisión no disponible. El paso 0 mide el XML con el perfil del emisor, el generador del firmante y una clave de acceso de longitud fija. Si supera el límite, responde antes de escribir el anchor, la reserva o `IDEM#`. Se reservan 64 KiB para cambios de perfil y la firma. Los conflictos detectados después del `202` son estados con `errorCode`, nunca códigos HTTP tardíos.

---

## 7. Datos e integridad fiscal

### 7.1 DynamoDB (tabla única `invoicing`)

| Entidad | `PK` | `SK` |
|---|---|---|
| Emisor | `ISSUER#<issuerId>` | `PROFILE#<env>` (certificado activo, huella, estado, `gapPolicy`, `orderHoldMax`, `ruc`, `businessName`, `headOffice`, `providerRuc`, `accountingRequired`, `rimpeProfile`, `activationGeneration`) |
| Cliente | `CLIENT#<clientId>` | `PROFILE` (`disabledAt`, `tokensValidAfter`, `tokenProfile`) |
| Permiso | `CLIENT#<clientId>` | `ISSUER#<issuerId>#<env>` |
| Admisión | `ADMISSION#<admissionKey>` | `STATE` (`PENDING` \| `ACTIVE` \| `ABANDONED` \| `SUPERSEDED`, `resourceId`, operación) |
| Serie | `SERIES#<env>#<ruc>#<estab>#<point>#<docType>` | `COUNTER` (`owner`, `frozen`, `nextToDispatch`, `inFlightSeq`, `inFlightAttemptId`, `inFlightDocumentId`, `inFlightKind`, `inFlightRevision`, `turnVersion`, `lastDispatchedDate`, `openGap`, `gapDocumentId`, `initializedFrom`); `NUMBER#<seq de 9 dígitos>` (`documentId`, sin TTL); `GAPRES#<gapResolutionId>` (`resolution`, `sequential`, `payloadHash`, `clientId`, `at`, sin TTL); `GRANT#<seq>#rev-<n>` (documento, revisión, motivo, estado y resultado) |
| Documento | `DOC#<documentId>` | `HEADER` (`clientId` al reservar. También incluye `seriesKey`, `sequential`, `issueDate` y `accessKey` al adjudicar), `REV#<n>`, `ATTEMPT#<attemptId>` (`phase`, `turnVersion`, `notBefore`, slots y `sendLeaseUntil`), `INTENT#<intentId>` |
| Claves de negocio | `ISSUER#<issuerId>#<env>` o `DOC#<documentId>` | `EXT#`, `BATCHREF#`, `CORRREF#`, `DELIVREF#`, `CANCELREF#` (`state`: `RESERVED` \| `ACTIVE`; `ownerAdmissionKey`, `resourceId`, `payloadHash`; sin TTL) |
| Idempotencia | `IDEM#…` | `REQUEST` (TTL 30 días) |
| Feed | `FEED#<env>#<issuerId>` | `HEAD` / `SEQ#<20 dígitos>` |
| Lote | `BATCH#<batchId>` | `HEADER`, `ITEM#<position>`, `COUNTER#<shard>#<state>` |
| Entrega | `DOC#<documentId>` | `DELIVERY#<deliveryRequestId>#<deliveryAttemptId>` |
| Supresión | `SUPPRESSION#<recipientHmac>` | `SCOPE#GLOBAL` \| `SCOPE#ISSUER#<issuerId>` (`state`: `PENDING_BARRIER` \| `ACTIVE`, `eventId`) |
| Salud de correo | `EMAIL_HEALTH#<env>` | `ACCOUNT#<provider>`, `ISSUER#<issuerId>`, `CREDITS#BREVO` |
| Limitador SOAP del ambiente | `SOAP_LIMIT#<env>#<operation>` | `SLOT#<n>` (`holder`, `leaseUntil`), `SHARD#<k>#<epochSecond>` (`calls`, `bulkCalls`, `expiresAt` a 2 min), `BREAKER` (`openUntil`, `circuitVersion`, `probeOwner`, `backoffMs`, `recovering`) |
| Limitador SOAP del emisor | `SOAP_LIMIT#<env>#<operation>#ISSUER#<issuerId>` | `SLOT#<n>` (`holder`, `leaseUntil`), `WINDOW#<epochSecond>` (`calls`, `expiresAt` a 2 min) |

**Vencimiento de admisiones (H-02):**

- Al reservar, `ADMISSION#<admissionKey>/STATE` recibe `dueShard` calculado a partir de `admissionKey` y `dueAt` igual al instante de la reserva más 15 minutos, en milisegundos UTC.
- El `reconciler` usa `GSI_DUE`, identifica la admisión por `ADMISSION#` y relee el registro base con lectura fuerte. Solo actúa si la admisión sigue `PENDING` y su vencimiento ya llegó.
- Intenta escribir `ABANDONED` en `decision.json` con `If-None-Match: *` antes de liberar la reserva. Si ya existe `ABANDONED`, reintenta la liberación condicional. Si existe `COMMITTED`, activa la admisión. Ambas transacciones terminales eliminan `dueShard` y `dueAt` de `ADMISSION#`. [Contrato de `GSI_DUE`](ADDENDUM_02_infra_specs.md#índice-de-vencimientos)

**Intenciones y efectos (H-07):**
- Estados `PENDING → CLAIMED → PUBLISHED → DONE`, con `dueAt` en `GSI_DUE` hasta `DONE`.
- **Efectos locales** (transiciones en DynamoDB): `DONE` se escribe en la misma transacción que el efecto, condicionado a la versión de la intención. Garantiza una transición local única.
- **Efectos externos** (SOAP, correo): `DONE` solo certifica que **el resultado del intento quedó registrado**, y puede ser incierto. La aceptación por el SRI o el proveedor la decide la evidencia externa: `attempts/` para SOAP y `deliveries/` + `email-events/` para correo. Los intentos inciertos los concilia el `reconciler` con su propia política (§5.1 y §10.1).
- Un mensaje en DLQ o expirado deja la intención en `PUBLISHED` con `dueAt` vencido. El `reconciler` la republica con el mismo `intentId` y el efecto se deduplica por `intentId`, revisión y evidencia.

**Contadores de lote:** transición de fila condicionada a `rowState` y `ADD` de contadores en la misma transacción (cerrado en la v3.1).

En la reserva se fija `clientId` en `HEADER` con el valor del anchor de admisión. El anchor conserva ese mismo campo para reconstruir el vínculo documento–cliente al restaurar (§7.4). Para las rutas por emisor, el ambiente lo fija la configuración del servidor y el perfil del emisor aporta el RUC y `activationGeneration`.

### 7.2 Numeración y orden por serie (H-09)

**ADR 014 actualizado.** Cada serie tiene un único numerador. La identidad comprende ambiente, RUC, establecimiento, punto y tipo de comprobante. El operador fija `numberingMode` al inicializar. La ausencia del atributo conserva `EXTERNAL`. El cliente nunca selecciona la modalidad en el POST. Codelabs usará `AUTOMATIC` para facturas 01. El [ADR 015](decisions/production_pilot.md) mantiene el cierre hasta aprobar el cambio del contador ya existente y la apertura independiente.

**Alta y admisión.** El caso de uso administrativo `InitializeSeries` recibe la identidad fiscal de la serie y el corte verificado por el titular. Crea `COUNTER` con condición de ausencia, `nextToDispatch = cutSequential + 1`, `lastDispatchedDate = cutDate`, `turnVersion = 0`, `frozen = false` e `initializedFrom = {cutSequential, cutDate, cutEvidence}`. Las referencias de evidencia son opacas. Una serie nueva usa corte cero y fecha nula. Repetir el mismo corte y modalidad es idempotente. Cambiar el corte o la modalidad devuelve `SERIES_ALREADY_INITIALIZED`. Cada ambiente tiene su propio corte, incluido `CERTIFICATION`. El alta se invoca por operación administrativa, sin endpoint público.

**Automática.** El operador comprueba que la serie esté libre de reservas, índices, admisiones y adjudicaciones anteriores. El alta crea de forma atómica `COUNTER` y `NUMBERING`. Una primera reserva externa anterior al alta fija también el marcador en su propia transacción. No se convierte una serie por repetición del alta.

**Cambio de modalidad.** `ChangeSeriesNumbering` convierte una serie 01 ya inicializada solo si su contador sigue idéntico al del alta, con el mismo corte, versión de turno cero y sin reserva del siguiente número. Reemplaza `COUNTER` y `NUMBERING` en una transacción condicionada y conserva `initializedFrom` y `nextToDispatch`. La misma operación en sentido inverso permite volver mientras nadie haya reservado un número. Después devuelve `SERIES_NUMBERING_LOCKED`. `NUMBERING` conserva la referencia opaca de la autorización vigente. Se ejecuta por la función administrativa, sin endpoint público. Una segunda lectura fuerte tras confirmar devuelve `SERIES_NUMBERING_REVIEW_REQUIRED` si alguien reservó ese número durante el cambio. En ese caso la modalidad ya cambió y se requiere conciliación. La admisión externa y la asignación automática no modifican el contador, y la función no detecta documentos admitidos sin número. Por ello el cambio exige el ingreso cerrado y el [inventario previo](../runbooks/deploy_prod.md#cambiar-la-modalidad-de-una-serie).

En una factura nueva individual o fila de lote se omite `secuencial`. Se rechazan valores explícitos, incluso nulos. Tras confirmar la admisión, el trabajador compite por el cursor disponible según el orden de toma de turno. No se promete orden de llegada. La transacción verifica modalidad, versión, cursor, ausencia de hueco y turno libre, vincula `NUMBER#` y cabecera, y deja trabajo reanudable. No incrementa el cursor. El claim inmutable conserva además el código numérico para reconstruir la misma clave tras un fallo. Solo después de persistir la clave puede aparecer `secuencial` de nueve dígitos en `GET /v1/documents/{id}`. Las correcciones habilitadas exigen repetir el número adjudicado. Una serie agotada rechaza nuevas filas con `SERIES_EXHAUSTED`. La fecha debe respetar la última fecha despachada.

**Externa.** La admisión toma el RUC del contexto autorizado. El validador de factura aporta `estab`, `ptoEmi`, `secuencial` (nueve dígitos) y `fechaEmision` (dd/mm/aaaa). La reserva guarda `seriesKey`, `sequential` e `issueDate` en `HEADER` tras verificar la modalidad de factura. La activación lee con consistencia fuerte `NUMBER#<seq>` y, si falta, lo crea con condición de ausencia en su transacción. Si existe, la activación conserva el registro. Al adjudicar se respeta el claim existente y, cuando falta, solo el documento indexado puede crearlo. Una activación que pierde la condición se reintenta. Si el worker encuentra la serie sin inicializar, conserva el documento en `ACCEPTED`, guarda `SERIES_NOT_INITIALIZED` en `errorCode`, emite `SeriesNotInitialized` y devuelve `RETRY` con la intención vigente.

**Despacho serializado por serie con turno único (H-09):**
- `SERIES#…/COUNTER` guarda `nextToDispatch`, `inFlightSeq`, `inFlightAttemptId`, `turnVersion` y `lastDispatchedDate`.
- **Tomar el turno:** actualización condicional con `inFlightSeq` vacío, `nextToDispatch = seq` y `turnVersion = v`. Se escriben `inFlightSeq = seq`, el `attemptId` y `turnVersion = v+1`. Un documento con un número mayor espera en `ORDER_HOLD`.
- **Tomar el turno con permiso:** la misma transición de turno admite un `seq < nextToDispatch` si existe un permiso `SERIES#…/GRANT#<seq>#rev-<n>` en `PENDING` para ese documento y revisión. El permiso contiene `reason = CORRECTION | OUT_OF_ORDER`. Se exige el turno libre, la versión vigente del contador y la revisión del `HEADER`. La transacción marca el permiso `HELD` y registra tipo y revisión en `COUNTER`. Antes de escribir, la lectura del claim inmutable debe acreditar el mismo `documentId`; claim ausente, ajeno o `VOIDED` rechaza la toma. El permiso no crea otro claim ni mueve el cursor.
- **El dueño conserva el turno** desde la adjudicación, pasando por firma, `SUBMITTING`, **espera del slot y del token del limitador** y llamada a `validarComprobante`, **hasta registrar el resultado de la recepción**. Mientras tanto, ningún otro número de la serie puede tomar el turno: el 1043 produce cero llamadas mientras el 1042 lo conserve.
- **Liberar y avanzar**, con transición condicional a `turnVersion` y `inFlightAttemptId`:

| Resultado de la recepción | Efecto sobre la serie |
|---|---|
| `RECIBIDA` | `nextToDispatch = seq + 1`, `lastDispatchedDate = max(actual, fecha)`, turno liberado |
| `DEVUELTA` clasificada en turno ordinario | Igual que `RECIBIDA` ordinaria. Según la ficha 2.34 §11, nota 1, el SRI no guarda la devolución. La serie avanza y el claim conserva el número reservado al documento para su corrección con un permiso nuevo. |
| `RECIBIDA` o `DEVUELTA` clasificada en turno con permiso | Limpia el turno y marca el permiso `DONE` con el resultado del intento vigente. Conserva `nextToDispatch` y `lastDispatchedDate`. |
| `DEVUELTA` con código 70 exclusivo verificado | El documento queda en `RECONCILING`. El turno ordinario avanza igual que en `RECIBIDA`. Si había permiso se consume una vez y el cursor ordinario queda intacto. La consulta sigue con la misma clave y `authorizationHoldsTurn=false`. |
| 70 sin prueba de coincidencia, códigos mixtos, 43, 45 o 50 | Se conserva el turno hasta aclarar el resultado. Una respuesta ambigua no permite avanzar. |
| Fallo previo al envío de bytes (R1) | El intento se **cierra** con su `result.json` (`PRE_SEND_FAILURE`). El turno y el secuencial se conservan, y la siguiente llamada recibe un **`attemptId` nuevo** mediante una actualización de `COUNTER` condicionada a `turnVersion` y a `inFlightAttemptId = <intento cerrado>`. Cada llamada tiene su propio par `request.json`/`result.json`. |
| Timeout o respuesta perdida tras un posible envío | **El turno se conserva** con la serie en `RECONCILING`. Se resuelve por consulta de la clave (§5.1) o por la excepción auditada `RELEASE_TURN`, con doble aprobación y constancia. |

- Al liberar se lee con consistencia fuerte el `NUMBER#` del cursor resultante. En un turno ordinario es `seq + 1`; con permiso es el `nextToDispatch` ya vigente. Si existe, la misma transacción crea su intención.
- **La serie avanza una sola vez**, al registrar el resultado habilitante (`RECIBIDA` o `DEVUELTA`) del **intento vigente**. La condición `inFlightAttemptId = attemptId` impide que el resultado de un intento cerrado mueva la serie.
- La autorización fiscal posterior sigue en paralelo al liberar el turno. Esta decisión de despacho se toma por serie y por intento. El código 70 indica procesamiento de la clave según la ficha del SRI. La liberación anticipada es una política de Codelabs. Siguen vigentes la consulta, las alertas y la prohibición de reenviar o renumerar ese comprobante por tiempo transcurrido.
- La admisión individual rechaza con 422 `DATE_ORDER_VIOLATION` una `fechaEmision` menor que `lastDispatchedDate`, sin reservar el número. En un lote se rechaza solo esa fila. Si la serie avanza después de admitir, el despacho aplica `CONFLICT DATE_ORDER_VIOLATION`. Con numeración automática el número se asigna por orden de despacho: usar una sola fecha por lote.
- La numeración automática está disponible para los seis tipos de comprobante. Cada serie se convierte por separado.

**Cuando vence `orderHoldMax` (60 s `[MED]`) con el 1042 sin admitir y el 1043 listo:**
- Si la lectura fuerte de `NUMBER#000001042` encuentra un registro cuyo documento no está en `CONFLICT`, o hay un turno vigente, el 1043 sigue en `ORDER_HOLD`. Si falta el registro, o si su documento terminó en `CONFLICT`, la transacción exige ese mismo estado (ausencia del registro, o el mismo `documentId` con el documento en `CONFLICT`) y la versión vigente de `COUNTER`, abre `openGap = 1042`, mueve el 1043 a `GAP_DECISION_REQUIRED` y publica un evento con `missingSequential` en el feed. Cada hueco recién abierto tiene un evento, incluso si el documento ya estaba en `GAP_DECISION_REQUIRED`.
- **Decide el emisor**, a través de su ERP: `POST …/series/{seriesId}/gap-resolutions` con una de estas resoluciones:

| Resolución | Efecto |
|---|---|
| `WAIT` | El 1042 existe y se enviará. La serie sigue esperando, con alerta creciente. |
| `SKIP_AND_CONTINUE` | El 1042 no se emitirá (anulado en el ERP). Se registra el hueco con causa y se despacha el 1043. |
| `TRANSMIT_OUT_OF_ORDER` | **Deshabilitada en el piloto** hasta disponer de política escrita del emisor y criterio del asesor tributario. Diseño previsto: crea un `GRANT#<seq>#rev-<n>` con motivo `OUT_OF_ORDER` y `gapResolutionId` idempotente. Usa la misma toma de turno con permiso de §7.2 y exime de `DATE_ORDER_VIOLATION` solo a la revisión autorizada. |

- `seriesId` usa `<estab>-<ptoEmi>-<docType>` en el contexto autorizado del emisor y ambiente. El cuerpo contiene `gapResolutionId`, `sequential` y `resolution`. Para saltar exige `cause = VOIDED_IN_ERP` y `erpReference` como identificador opaco de hasta 128 caracteres, normalizado a NFC y sin datos personales. `TRANSMIT_OUT_OF_ORDER` devuelve `422 RESOLUTION_NOT_ENABLED` en el piloto.
- El servicio guarda cada resolución en `GAPRES#<gapResolutionId>`. Repetir el mismo ID y hash devuelve `202` con `Idempotent-Replay: true`. Si cambia el hash, devuelve `409 BUSINESS_KEY_CONFLICT`.
- `WAIT` registra la decisión y devuelve el documento a `ORDER_HOLD` con otra ventana de espera. El hueco sigue abierto. Cada reevaluación vencida con el hueco abierto emite `SeriesGapStillOpen`. Puede llegar un `SKIP_AND_CONTINUE` con un ID nuevo.
- `SKIP_AND_CONTINUE` reserva el hash del ID en `GAPRES#` con `preparationState = PREPARING`. Luego crea el claim inmutable del número saltado con `If-None-Match: *` y `{outcome: VOIDED, gapResolutionId, cause, erpReference, clientId, at}`. El mismo ID y contenido permiten reanudar la escritura de estado. Otro claim devuelve `409 GAP_NOT_OPEN`. En una transacción se exige `openGap = sequential`, la versión vigente y el turno libre, se avanza a `sequential + 1`, se limpia el hueco, se confirma `GAPRES#` sin la marca de preparación y se publica una intención en el outbox para continuar la serie. El documento en espera se adjudica al conseguir su turno.
- Si el 1042 toma el turno antes de la resolución, la toma cierra el hueco y devuelve el 1043 a `ORDER_HOLD`. Una resolución posterior sin registro previo devuelve `409 GAP_NOT_OPEN`.
- El conector puede responder automáticamente porque conoce su outbox: si el 1042 existe y está pendiente → `WAIT`; si el ERP lo anuló → `SKIP_AND_CONTINUE`.
- **Política por defecto del emisor (`gapPolicy`):** `WAIT_FOR_ERP`. La tabla la configura el emisor por escrito, con criterio del asesor tributario.

**Tensión explícita:** con `WAIT`, el orden se preserva pero la transmisión inmediata del 1043 se demora. Con `SKIP_AND_CONTINUE` o `TRANSMIT_OUT_OF_ORDER`, se preserva la transmisión inmediata pero aparece un hueco o un desorden. **Ninguna política preserva ambas cosas si el 1042 no llega**; la decisión es del emisor y la registra el sistema.

**Costo operativo de serializar:** como el turno se conserva hasta el resultado de la recepción (incluida la espera del limitador), el throughput por serie queda limitado a ≈ 1 documento por cada ciclo de firma + recepción (≈ 0,5 doc/s a 2 s, ≈ 1.800 doc/h `[MED]`). Un lote de 10.000 en la misma serie de la caja tardaría ≈ 5,5 h y la caja quedaría en la cola de esa serie.
- **Opción para el emisor que necesite independencia:** habilitar un **segundo punto de emisión** para el masivo. Implica un trámite ante el SRI y configurar la serie en el ERP; no tiene costo AWS adicional.

**Adjudicación en S3:** `claim/<env>/<ruc>/<estab>/<point>/<docType>/<sequential>` con `If-None-Match: *`. Si ya pertenece a otro documento o contiene `VOIDED`, el documento pasa a `CONFLICT SEQUENTIAL_ALREADY_CLAIMED`. Un claim del mismo documento permite reanudar la toma del turno. La transacción de `NUMBER_CLAIMED` guarda la clave de acceso completa en `HEADER` y agrega la intención de firma. El firmante lee esa clave y coteja el ambiente del XML y de la clave contra el encabezado. La política del bucket prohíbe borrar o expirar.

### 7.3 Evidencia por revisión e intento

- `signed/…/<accessKey>/rev-<n>.xml.gz`, con hash y `VersionId`.
- `attempts/<env>/<issuerId>/<accessKey>/<attemptId>.request.json` y `.result.json` se escriben con `If-None-Match: *`. La solicitud contiene identidad del intento, documento y emisor, ambiente fiscal, clave, revisión, clave S3 del XML firmado, `VersionId`, SHA-256, `turnVersion`, operación y hora. El resultado guarda resultado fiscal o técnico, clasificación, mensajes del SRI, hash de la respuesta cuando existe y hora. Los mensajes quedan en la evidencia de S3.
- Se guarda `request.json` antes de la transacción que registra `SUBMITTING` y el intento en `WAITING_SLOT`. El limitador asigna los dos slots y los dos contadores de tasa en una transacción con el cambio a `SENDING`. Solo tras confirmar se llama a SOAP.
- `WAITING_SLOT` reusa el intento. `SENDING` con lease vigente espera. Con lease vencido y sin resultado, la recuperación guarda `UNCERTAIN`, pasa a `RECONCILING` y retiene el turno. El tiempo solo escala.
- **Cerco por revisión:** firma, despacho, finalización, autorización y entrega comprueban el `documentId` y la revisión vigente antes de producir efectos. Las escrituras condicionadas incluyen la revisión; las del intento activo incluyen también `turnVersion` e `inFlightAttemptId`. Un efecto de una revisión anterior se descarta aunque conserve su mensaje o su evidencia. Al autorizarse una revisión corregida, se entrega al receptor esa revisión autorizada.
- Tras escribir `result.json`, la finalización actualiza el documento, el feed y la intención en una transacción. `RECIBIDA` y `DEVUELTA` clasificada también liberan el turno y despiertan el número del cursor resultante, cuando existe, en la misma transacción según §7.2. Un reintento con resultado persistido aplica esa evidencia sin repetir SOAP. R1 guarda primero su resultado y una solicitud nueva, renueva el intento con versión y propietario vigentes y espera al menos 30 s antes de enviar los mismos bytes. El catálogo solo clasifica códigos de recepción de la ficha 2.34. Las claves registradas o en procesamiento, el secuencial registrado y el error interno quedan en conciliación. Un código desconocido o una respuesta ininterpretable emite `UnclassifiedReturn`.
- `authorized/<env>/<issuerId>/<accessKey>/rev-<n>.xml.gz` guarda una sola entrada definitiva `<autorizacion>` por revisión, serializada con `etree.tostring` y comprimida en gzip. Para `AUTORIZADO` contiene el comprobante autorizado de la entrega. Para `NO AUTORIZADO` contiene la entrada con sus mensajes. La clasificación coteja ambiente fiscal, clave de acceso y `ds:SignatureValue` con el XML firmado de esa revisión, leído por `VersionId` y verificado con SHA-256.
- Para el 70, verificar una sola respuesta y un solo comprobante con la clave del XML firmado, mensajes escalares inequívocos y solo identificadores 70. La evidencia requiere `processingKeyVerified=true`, hash de respuesta, clasificación de conciliación y ausencia de fallo de transporte. El diario anterior sin marca conserva el turno. La autorización tardía actualiza el documento sin volver a avanzar. Restaurar un resultado de este tipo exige evidencia definitiva archivada coincidente con la consulta al SRI.
- El poller escribe la evidencia con `If-None-Match: *` antes de actualizar `HEADER`, feed e intención. Guarda `authorizedKey`, `authorizedVersionId`, `authorizedSha256`, `authorizationNumber` y `authorizedAt`. Si la revisión conserva el turno, la misma transacción libera y avanza la serie según §7.2. En un reintento, verifica el SHA-256 de la evidencia y la reclasifica sin llamar al SRI. Una evidencia persistida sin resultado definitivo o de otra revisión falla cerrada. Las consultas sin resultado definitivo solo reprograman la intención y registran métricas.
- Versionado, Object Lock (gobernanza), fuera de PITR y réplica a `evidence`.

### 7.4 Restauración de DynamoDB

1. **Congelar:**
   - `/invoicing/<env>/email/control` = `PAUSED_RESTORE` (SSM, fuera de la tabla), esperando el TTL de caché de los workers (10 s);
   - series congeladas, publicadores detenidos, nueva generación de workers;
   - `email-events-ingress` en la generación `g` con `S3_ONLY` (§10.4; las barreras de la tabla antigua se reconcilian como supresiones durante el replay de `C1`): guarda eventos y supresiones en S3 y no escribe en ninguna tabla;
   - el ERP congela sus asignadores o acuerda un corte.
2. **Restaurar** en una tabla nueva y revalidar índices, TTL, Streams, IAM y PITR. Nueva generación del feed.
3. **Admisiones (H-02).** Cada `decision.json = COMMITTED` posterior al punto restaurado menos 5 min se procesa así, sin esperar un nuevo POST o GET del ERP:
   - **Recrear lo ausente** desde el anchor, con el mismo ID y propietario: `ADMISSION#` (`PENDING`), reserva (`RESERVED`, `ownerAdmissionKey`, `resourceId`) y `HEADER` (`ADMISSION_PENDING`).
   - **Activar** si `ADMISSION#` está en `PENDING`, **tanto si ya existía en la tabla restaurada como si se acaba de recrear**. Este es el caso `COMMITTED + PENDING`: PITR a un instante entre los pasos 2 y 3.
   - **Omitir** si `ADMISSION#` ya está en `ACTIVE`.
   - **Comparar siempre** el propietario y el ID de la reserva con el anchor.
   - **Discrepancia de propietario:** la tabla restaurada muestra la reserva de A y S3 acredita el `COMMITTED` de B para la misma clave de negocio. Antes de bloquear, se lee la `decision.json` de A (lectura fuerte en S3):

| Decisión de A | Acción |
|---|---|
| `ABANDONED` o `SUPERSEDED` | Se registra `ADMISSION#A.state` con esa decisión. Se libera **solo** la reserva de A, con un borrado condicionado a `ownerAdmissionKey = A` y `state = RESERVED`. Se recrea la reserva de B con su `ownerAdmissionKey` y su ID original, y se **activa B**, sin un nuevo POST ni GET del ERP. |
| `COMMITTED` (dos commits incompatibles) | Se mantiene el bloqueo, con incidencia y conciliación manual |
| Sin decisión, o evidencia incompleta | Se mantiene el bloqueo, con incidencia y conciliación manual |

   - Las decisiones `COMMITTED` se procesan en orden cronológico (`at`), de modo que el abandono de A siempre se evalúa antes de activar a B.
   - Los lotes se reimportan desde el anchor o desde `manifests/` con IDs de fila determinísticos.
   - Los anchors sin decisión no se recrean: el cliente reintenta y continúa desde el paso 2.
4. **Claves de negocio:** salen de los mismos anchors (§6.2).
5. **Identidad fiscal:** desde `claim/`, `signed/` y `attempts/`, contrastada con consultas al SRI y, en modalidad externa, con el diario del ERP. En automática, Codelabs forma la relación de documentos, revisiones y claves desde el diario de admisión y la evidencia fiscal. Antes de reconstruir el índice se verifica también el código numérico del claim. Si falta evidencia o hay un resultado incierto, se conserva el bloqueo. Se recalculan `nextToDispatch` y `lastDispatchedDate`.
6. **Entregas (H-07):** desde `deliveries/` (§10.5):
   - toda solicitud sin estado terminal recibe una intención `PENDING`, **también para comprobantes fiscalmente finales**;
   - un intento sin `result.json` y sin evento del proveedor queda `UNCERTAIN`.
7. **Supresiones y reapertura del correo (H-13):** §10.4.
8. **Reabrir** solo las series conciliadas. Si la réplica en `evidence` no acredita el último envío, la serie queda bloqueada.

### 7.5 S3

| Prefijo | Contenido | Retención | Réplica |
|---|---|---|---|
| `staging/` | Cargas sin copiar | 7 días | No |
| `manifests/` | Manifiestos inmutables | **El mayor entre** cierre del lote + 90 días y la retención de su anchor; 24 h sin anchor | Sí |
| `admissions/` | Anchor (con payload) y `decision.json` | 90 días tras el estado final (≥ ventana PITR de 35 días) | Sí |
| `claim/` | Adjudicación de secuenciales | Sin expiración (Object Lock de 7 años y denegación de borrado, §7.2) | Sí |
| `signed/`, `attempts/`, `authorized/`, `delivered/` | Evidencia fiscal | 7 años | Sí |
| `deliveries/` | Solicitudes e intentos de entrega | 7 años | Sí |
| `templates/` | Artefactos versionados de correo y RIDE, incluidos candidatos que no se publican | Bloqueo `GOVERNANCE` de 7 años. Sin expiración configurada para el prefijo | Sí |
| `delivered/…/*.template.json` | Pin por revisión y variante del RIDE. Incluye la selección base `{}` | Bloqueo `GOVERNANCE` de 7 años. Expira con `delivered/` | Sí |
| `deliveries/…/email-template.json` | Pin por solicitud de entrega cuando está habilitado el catálogo de correo | Bloqueo `GOVERNANCE` de 7 años. Expira con `deliveries/` | Sí |
| `email-events/` | Eventos de entrega, rebote, queja y rechazo (no `send` ni `open`) | 90 días | Sí |
| `suppressions/gen-<g>/<yyyy>/<mm>/<dd>/<hh>/<eventId>.json` | Ledger de supresiones por generación de ingreso | Hasta su levantamiento | Sí |
| `raw-sensitive/` | Respuestas crudas con PII | Corta | No |

- Todo en S3 Standard.
- La retención predeterminada `GOVERNANCE` se aplica a las versiones que se escriben en el bucket fiscal. La réplica fiscal de producción cubre todos los prefijos, incluidas las versiones SSE-KMS, mediante el filtro vacío. Los marcadores de borrado quedan excluidos y dev, incluido dev-celcer, no configura un destino de réplica. Ver [almacenamiento](../../infra/storage.py), [regla de réplica](../../infra/replication.py) y [entornos de despliegue](../../infra/app.py).
- Bucket Keys activado en los buckets de evidencia y **desactivado** en el de certificados.

---

## 8. Escalabilidad y control de carga

En el candidato de dev Celcer prevalece [ADR 014](decisions/multi_issuer_capacity.md) para el cupo agregado por emisor, el reparto SOAP, la espera masiva de 1 a 3 segundos y las ventanas separadas de conciliación. Las tasas de certificación se conservan. El despliegue exige conciliar primero el trabajo pendiente.

- **Carriles:** `issue-interactive` e `issue-bulk` con concurrencia reservada. **Dentro de una serie manda el despacho serializado (§7.2)**; los carriles sirven entre series y entre emisores.
- **Fair queues** con `MessageGroupId = issuerId`.
- **Limitador SOAP:** llamadas simultáneas y tasa por ventana de un segundo. Cada llamada adquiere un slot del ambiente, un slot del emisor, un token de tasa del ambiente y otro del emisor. El shard se elige con SHA-256 de `attemptId`. Los cupos por shard suman el límite del ambiente. El carril masivo tiene un subconjunto de slots y un contador adicional `bulkCalls` dentro de la misma fila de tasa para preservar la reserva para caja. Si su cupo es menor que el número de shards, la asignación de ese cupo rota por segundo y cada intento conserva su shard.
- **Configuración inicial en `CERTIFICATION`:** 4 slots por ambiente, 2 por emisor, 1 reservado para caja, 2 llamadas/s por ambiente, 2 por emisor, 1 llamada/s reservada para caja y 1 shard. Los límites se inyectan por ambiente. Reducir el rango de slots deja vencer los leases vigentes.
- **Contrapresión y circuito.** Ante falta de cupo, el mismo intento espera 1–2 s con jitter. El lease de slot y envío dura 90 s. Tras confirmar el resultado, cada slot se libera con condición de propietario. La tasa no se devuelve. El circuito se comparte por ambiente y operación. La admisión, la firma y la aplicación de evidencia archivada continúan cuando el SRI está indisponible. Recepción y autorización se recuperan de forma independiente.
- **Suspensión y recuperación, ADR 004.** El primer fallo de disponibilidad suspende las llamadas nuevas a esa operación durante 30 s. Un fallo de sonda duplica el intervalo hasta 300 s. Cada intención pendiente se reprograma para la próxima oportunidad con dispersión de hasta 5 s. Mientras hay una sonda en curso se reevalúa en 5–10 s como máximo. Se conservan las alertas de conciliación a 1 h y 24 h sin contar consultas omitidas. Los errores de cupo local, el vencimiento local de envío y los HTTP 4xx propios de una solicitud quedan aislados. Los HTTP 408, 429 y 5xx se tratan como indisponibilidad. El resultado fiscal se clasifica por separado.
- **Sonda.** Al vencer el plazo, una sola llamada de trabajo real toma el circuito con `attemptId` y versión en la transacción que reserva cupos y tasa. En recepción también pasa a `SENDING`. Dos respuestas válidas seguidas, separadas al menos por un segundo, restablecen la capacidad ordinaria. La primera puede ser un rechazo fiscal válido. La reserva vence a los 90 s. Un resultado tardío conserva su valor fiscal y pierde autoridad sobre una generación posterior del circuito. Solo el titular vigente puede confirmar la sonda junto con el efecto de negocio. Los registros anteriores con solo `openUntil` se interpretan como suspensión de primera generación.
- **Recuperación de evidencia.** R1 está reservado al fallo demostrado antes de enviar. Su nuevo identificador deriva del instante y del identificador del intento fallido. Así se reutiliza una única solicitud inmutable si la transacción pierde una carrera. Ni la indisponibilidad general ni el vencimiento del circuito habilitan retransmisión ante incertidumbre. Se mantienen §5.1, §7.2, §7.3 y el tratamiento específico del 70 verificado.
- **Referencia de capacidad** (no es cuota del SRI): 10.000 documentos en 10 min ≈ 67–100 slots y 33–50 llamadas/s, **repartidos en varias series**. En una sola serie aplica el límite de §7.2.
- **Firmante:** caché acotada; presupuesto STS (600/s) y SSM (40/s); ensayo con caché fría.
- **Visibilidad SQS** ≥ 6 × timeout + batching; `ReportBatchItemFailures`.
- Procesos largos con checkpoint, por debajo de 900 s.

---

## 9. Seguridad

- **M2M:** Cognito con client credentials; token de 4 h por defecto y de 24 h solo en integraciones evaluadas; scopes por ruta.
- **Bloqueo de cliente (H-14):** el instante de referencia es **`T0` = escritura de `disabledAt`**.

| Operación | Regla | Límite medido desde `T0` |
|---|---|---|
| Llamadas generales a la API | Caché de ≤ 30 s, lectura fuerte al refrescar, fail-closed | ≤ 60 s |
| **Solicitud nueva de URL de descarga** (`POST …/download-urls`) | **Sin caché**: lectura fuerte de `CLIENT#/PROFILE` en cada emisión | Denegada desde `T0` + latencia de lectura (segundos) |
| URL emitida antes de `T0` | Vence a los 5 min del **instante de la verificación de autorización** (`authCheckedAt`). La firma se genera con `expiresIn = 300 s − (ahora − authCheckedAt)`, de modo que el tiempo de generación no alarga el plazo. | ≤ 5 min |
| Descarga ya iniciada con una URL válida | S3 valida la firma al iniciar la petición; una transferencia en curso puede terminar | Empieza antes de `T0` + 5 min |
| Firma nueva | El worker verifica el cliente del documento antes de tomar el turno y adjudicar. Un intento que ya inició continúa. | ≤ 60 s |

  Con esta regla no puede emitirse una segunda URL a los 29 s del bloqueo, porque la emisión no usa caché. El acceso por URL termina como máximo **5 min después de `T0`**.
- **Firma:**
  - `signer` con `sts:TagSession` exclusivo y vínculo documento–emisor–ambiente desde la tabla;
  - cotejo de `activeCertificateVersion`, `activeCertificateFingerprint` y `certificateStatus` en cada firma (lectura fuerte), incluso con la caché caliente;
  - ABAC por ARN de parámetro y prefijo S3, `kms:Decrypt` condicionado a `PARAMETER_ARN` y `aws:s3:arn`;
  - Bucket Keys desactivado en certificados;
  - función dedicada para los emisores que la requieran.
- **Aislamiento multiempresa:** matriz de pruebas en CI.
- **Datos personales:**
  - logs por esquema;
  - colas y DLQ solo con referencias;
  - destinatarios en `deliveries/` cifrados con KMS y buscables por HMAC;
  - revisión LOPDP pendiente (§15).
- **Red:** Lambdas sin VPC y sin NAT.

---

## 10. Correo transaccional

Interfaz `EmailSender` con `SesEmailSender`, `BrevoEmailSender` y `SimulatedEmailSender`, detrás de `GuardedEmailSender` según el destino. El adaptador simulado solo se usa en local y CI aislada. Un solo proveedor por intento.

### 10.1 Intento, proveedor y suspensión

1. **Intento:** se registra en `deliveries/` antes del envío (§10.5) y lleva el tag `deliveryAttemptId`. Un 5xx, timeout o respuesta perdida → `UNCERTAIN`. **Política de duplicados:** tras el plazo calibrado con el p99,9 de los eventos `[MED]`, se permite **un** reenvío marcado `POSSIBLE_DUPLICATE`, nunca más.
   Un rechazo confirmado (`429` o cuota agotada) no consume el aviso: cierra su intento como `REJECTED` y abre un único sucesor no marcado después de que se cierre el circuito. Un `4xx` de contenido o destinatario es terminal `REJECTED`.
2. **Proveedor de los envíos nuevos:** circuit breaker por causa. Desvía a Brevo solo los envíos nuevos y sanos ante fallo técnico, cuota de SES agotada o `FORCE_BREVO`.
3. **Ámbitos de suspensión** (cerrado en la v3.1):
   - **dirección:** rebote permanente o queja;
   - **emisor:** al menos 200 envíos aceptados en 30 días UTC, con rebotes permanentes > 2 % o quejas > 0,05 % `[MED]`. La suspensión se limita al ambiente y bloquea todos los proveedores, incluido el simulador, sin conmutación;
   - **cuenta:** reputación (sin conmutación de los emisores implicados) o fallo técnico (con conmutación).

La ventana agrupa los intentos por el día UTC de su `startedAt`. Para filas antiguas sin ese atributo se fija el día del primer evento contado. `REPUTATION_ATTEMPT#<env>#<attemptId>/STATE` conserva la cohorte, la época y los indicadores de aceptación, rebote permanente y queja. Una transacción condicionada por los indicadores incrementa `REPUTATION#<env>#<issuerId>/E#<epoch>#DAY#<cohort>`. `SENT` y los eventos vinculados `DELIVERED`, `DEFERRED`, `BOUNCED` y `COMPLAINED` prueban aceptación. Solo `BOUNCED` cuenta como rebote. Cada indicador se cuenta una vez por intento y los eventos tardíos quedan en su cohorte original. Se verifica el vínculo con el proveedor y el HMAC del destinatario antes de atribuir el evento. El conteo del ingress ocurre después de la persistencia en S3 y la aplicación al intento. El replay del modo `S3_ONLY` queda para el orquestador de restauración de la etapa 5.

Tras un rebote permanente o una queja se evalúa la ventana de la época vigente. Al superar el umbral se crea condicionalmente `EMAIL_SUSPENSION#<issuerId>/STATE` y se emite `IssuerEmailSuspended` por ambiente. La entrega queda en `DEFERRED_QUOTA` con `deferReason=ISSUER_SUSPENDED` solo en la fila de entrega. El feed conserva `DELIVERY_DEFERRED`. El bloqueo se lee con consistencia fuerte al seleccionar proveedor y justo antes de enviar. Si se detecta después de registrar un intento local, se deja evidencia inmutable de que el proveedor no fue llamado. La entrega puede abrir un intento nuevo sin duplicar la posición en la cola. Cada entrega suspendida reintenta en una hora y recupera su turno original al reactivarse.

Operaciones reactiva el emisor mediante una invocación directa de Lambda con `issuerId` y un motivo operativo sin datos personales. Una transacción borra la suspensión de la época leída, guarda `RESET` con la época siguiente y `since`, y escribe la auditoría. Los intentos previos a `since` quedan fuera de los contadores de la época nueva. La suspensión y la reactivación no cambian la admisión fiscal.

### 10.2 Dimensionamiento de Brevo y cuota (H-12)

**Créditos requeridos para la contingencia:**

`créditos ≥ pico diario de documentos × destinatarios por documento × avisos por documento × días de autonomía + segundos avisos por corrección + pruebas de humo`

- **Avisos por documento:** 2 en el modelo conservador (firmado y autorizado), porque la entrega empieza en la emisión. Baja a ≈ 1 cuando la autorización ya existe al despachar `[MED]`.
- **Ejemplo de control:** 1.000 documentos al día × 1 destinatario × 2 avisos × 3 días = **6.000 créditos + pruebas**. El tramo de 5.000/mes no cubre este caso; se necesita el tramo siguiente `[COT]`.
- **Brevo como proveedor principal todo el mes** (SES sin aprobar): `créditos ≥ documentos del mes × destinatarios × avisos + reenvíos + pruebas`. Por ejemplo, 10.000 documentos × 2 = **20.000 créditos/mes** `[COT]`.

**Cuando se agota el saldo:**
- **La admisión fiscal nunca se limita por la cuota de correo.** La transmisión al SRI no depende del correo.
- Saldo `CREDITS#BREVO/BALANCE` actualizado con cada reserva y conciliado cada hora. Las alarmas al 50 %, 20 % y 5 % se definen antes de abrir Brevo (§11).
- Con saldo cero, o sin proveedor disponible:
  - las entregas pasan a `DEFERRED_QUOTA`;
  - el feed emite `DELIVERY_DEFERRED`, para que el ERP imprima o entregue el RIDE si el receptor lo necesita;
  - al recargar, se envían en orden de antigüedad.
- **Conciliación.** El [ADR 015](decisions/production_pilot.md) permite al primer piloto compartir la cuenta de Brevo con la web. Facturación usa su propia clave de acceso completo, almacenada una sola vez en SSM como SecureString. El trabajador de entrega y el conciliador de saldo y eventos leen el mismo parámetro. El saldo se consulta cada hora y el calendario independiente de eventos revisa cada minuto las referencias vencidas según el ADR 015. La autenticación de eventos conserva su propio secreto. Fuera de esa excepción se mantiene la exclusividad del plan por servicio y ambiente. Celcer permanece sin Brevo conforme al ADR 013. La reserva incrementa `version` en la misma transacción que decrementa `remaining` y escribe el marcador idempotente y el índice temporal `CREDIT_RESERVATIONS#BREVO/AT#<reservedAt>#<attemptId>`. Ambos ítems expiran a los dos días. El TTL solo limpia ítems.
- El saldo es global y las reservas locales solo contabilizan facturación. `brevoCreditCapacity` sirve para las bandas de capacidad y las alarmas. El saldo disponible puede cambiar por consumo de la web entre consultas. Medir el margen frente al pico de ambos servicios y comprobar el diferimiento al alcanzar la cuota.
- El conciliador lee la versión y consulta `GET /v3/account`. De `plan[]` obtiene la parte entera inferior de la suma de créditos de correo `sendLimit` con tipo `free`, `subscription` o `payAsYouGo`. La previsión operativa usa el plan gratuito. Con lectura fuerte del índice resta las reservas de los últimos 15 min `[MED]` a ese saldo y aplica un mínimo de cero. Guarda `remaining`, `providerCredits`, `reconciledAt` y la siguiente versión con condición sobre la versión leída. Un conflicto se descarta y la próxima ejecución programada vuelve a consultar. Una clave ausente o respuesta no válida deja el libro intacto y emite su métrica.
- **Capacidad en banda:** `GET /v1/issuers/{issuerId}/delivery-capacity` exige `invoicing/documents.read` y el permiso del emisor. Un emisor sin permiso recibe el mismo 404 que uno inexistente. La respuesta contiene exactamente `capacity`, `basis=BREVO_CREDITS` y `reconciledAt` (ISO-8601 UTC o `null`). La precedencia es `SUSPENDED` si hay suspensión, `UNKNOWN` si la capacidad configurada es cero, falta una conciliación exitosa o tiene más de 26 h, `EXHAUSTED` si el saldo dividido entre destinatarios y avisos no alcanza un documento, `LOW` por debajo del 20 % de `brevoCreditCapacity`, y `SUFFICIENT` en los demás casos. Los factores configurables empiezan en un destinatario y dos avisos. El saldo compartido y el porcentaje no se exponen. La banda informativa no cambia la elegibilidad de envío, que sigue usando `remaining`.

### 10.3 Matriz única de entrega por caso (H-10)

Esta matriz es la referencia única para §4, §15, §16 y §18.

| Caso | Regla provisional del piloto | `PRODUCTION` | Responsable | Evidencia pendiente |
|---|---|---|---|---|
| Factura, notas, retención y guía con correo del receptor | Entrega desde la emisión; aviso autorizado si cambia | **Habilitado** | — | — |
| Sin correo del receptor | RIDE para entrega física por el ERP, con registro `PHYSICAL_DELIVERY` | **Habilitado** | — | — |
| **Consumidor final** (sin identificación) | Igual que sin correo; correo si el comprador lo proporciona | **Habilitado** | Asesor tributario | Criterio escrito que confirme la regla |
| **Solicitud de impreso** por el receptor | El ERP imprime el RIDE archivado en `delivered/` o lo descarga; sin flujo especial | **Habilitado** | Asesor tributario | Criterio escrito |
| **Liquidación de compra** | Se entrega al vendedor por correo, o el RIDE impreso si no tiene. Firma solo el emisor. Reglamento de Comprobantes de Venta, arts. 13 y 22 y Disposiciones Generales Sexta y Décima | **Habilitado** con `purchaseSettlementEnabled` | — | — |

### 10.4 Supresiones, pausa y reapertura tras restauración (H-13)

El piloto compartido consulta eventos de Brevo por identificador y aplica la misma barrera de ingreso. Drenar esta tarea antes de cambiar la generación. En `S3_ONLY` se conservan las referencias sin avanzar. Reanudar la consulta antes de cerrar C2 y mantener los requisitos de listas bloqueadas por proveedor.

- **Control que sobrevive a la tabla:** el parámetro SSM `/invoicing/<env>/email/control` contiene:
  - `mode`: `OPEN` \| `PAUSED_RESTORE` \| `FORCE_BREVO`;
  - un indicador de habilitación por proveedor (`ses`, `brevo`);
  - **`ingressGeneration`** y su modo (`S3_ONLY` \| `S3_THEN_TABLE`).

  Cada función lo lee con caché de 10 s y **falla cerrado** si no puede leerlo.
- **Generaciones de ingreso (H-13):**
  - Cada invocación de `email-events-ingress` fija su generación `g` al empezar.
  - Escribe cada evento en `suppressions/gen-<g>/<yyyy>/<mm>/<dd>/<hh>/<eventId>.json` (`If-None-Match: *`, replicado). El evento queda **persistido**.
  - Un evento está **aplicado** cuando el ítem `SUPPRESSION#` de la tabla destino contiene su `eventId`.
  - Los cortes se definen por **generación sellada y conjunto aplicado**, nunca por el máximo de un ULID.
- **Ingreso en modo normal (`S3_THEN_TABLE`) con barrera previa (H-13).** Para todo evento que genera supresión, en este orden:

| Paso | Escritura | Si se interrumpe aquí |
|---|---|---|
| 1 | **Barrera** en la tabla: `SUPPRESSION#<recipientHmac>/SCOPE#…` con `state = PENDING_BARRIER` y `eventId`, **antes del PUT** | Sin PUT ni acuse; el proveedor reintenta. El destinatario ya está bloqueado. |
| 2 | PUT `suppressions/gen-<g>/…/<eventId>.json` (persistido) | Barrera vigente; sin acuse |
| 3 | `PENDING_BARRIER → ACTIVE` (aplicado), condicionado a `eventId` | Barrera vigente; sin acuse |
| 4 | Acuse al proveedor | — |

  - **Los workers tratan `PENDING_BARRIER` exactamente como una supresión, para ambos proveedores.** Así, ningún evento puede quedar persistido sin efecto en la tabla.
  - Si falla el paso 1, no hay PUT ni acuse, y el proveedor reintenta.
  - El `reconciler` concilia las barreras de más de 2 min: con objeto en S3 → paso 3; sin objeto → la barrera se mantiene hasta que el proveedor reenvíe el evento, y a las 24 h pasa a revisión manual. **Mientras no se concilie, el destinatario sigue bloqueado.** Métrica `SUPPRESSION_BARRIER_STALE`, sin alarma.
  - Los eventos que no generan supresión (entrega, aplazamiento) no llevan barrera. Un evento autenticado que genera supresión se aplica en ámbito global aunque el intento no exista tras restaurar la tabla. Si existe, sigue siendo obligatorio verificar el proveedor y el HMAC del destinatario.
  - La generación sellada `g` en `S3_ONLY` no tiene tabla destino: se sigue cubriendo con el replay de `C1`.
- **Procedimiento de reapertura tras PITR:**
  1. `mode = PAUSED_RESTORE`; ingreso en la generación `g` con `S3_ONLY` (persiste y acusa; no aplica en ninguna tabla).
  2. **Sellado de `g`:** el control pasa a la generación `g+1` con `S3_THEN_TABLE` contra la tabla nueva. Las invocaciones nuevas usan `g+1`.
  3. **Drenaje de `g`:** se espera el timeout máximo de `email-events-ingress` (30 s) + 60 s de margen. Ninguna invocación de `g` puede seguir viva pasado ese plazo, porque Lambda la termina al vencer su timeout.
  4. **Corte `C1`:** se enumera **todo** el prefijo `suppressions/gen-<g>/` (y las generaciones anteriores pendientes) y cada objeto se aplica por `eventId` en la tabla nueva, sin descartar identificadores menores. `C1` queda acreditado cuando el número de objetos enumerados coincide con el número de `eventId` aplicados.
  5. **Corte `C2`:** se enumera el prefijo `suppressions/gen-<g+1>/` y se verifica que **todo objeto persistido esté aplicado**. Si falta alguno, se aplica y se repite. `C2` queda acreditado con cero pendientes en una pasada.
  6. **Listas de los proveedores:** se importan y fusionan la lista de supresión de SES y los contactos bloqueados de Brevo, con cambios desde el punto restaurado menos 1 h.
  7. **Intentos inciertos:** se concilia cada intento `UNCERTAIN` o `SENT` posterior al punto restaurado con `email-events/`.
- **Condición común para cualquier proveedor:** `C1` y `C2` acreditados. Cubren las supresiones de **ambos orígenes** (SES y Brevo), porque las dos fluyen por el mismo ledger.
- **Condición propia de cada proveedor:**
  - **SES:** paso 6 para SES completo y paso 7 sin pendientes de SES.
  - **Brevo:** paso 6 para Brevo completo y paso 7 sin pendientes de Brevo.
  - Cada uno se habilita por separado en el parámetro SSM.
- **Cobertura de las dos ventanas detectadas:**
  - **PUT antiguo retenido tras la conmutación:** cae en `gen-<g>`, queda dentro del drenaje y se aplica en `C1`, sea cual sea su ULID.
  - **Fallo entre S3 y la tabla en `g+1`, antes o después de declarar `C2`:** la barrera del paso 1 ya existe en la tabla nueva **antes del PUT**, de modo que el destinatario está bloqueado aunque el proveedor se habilite antes del siguiente barrido. `C2` sigue verificando cero objetos persistidos sin aplicar.
- **Comprobación final:** cada envío consulta la supresión con lectura fuerte justo antes de llamar al proveedor, y trata `ACTIVE` y `PENDING_BARRIER` como bloqueo.
- **Conciliación normal:** la barrera queda indexada en `GSI_DUE` en el shard del `eventId`. La primera revisión vence en 2 min. Con evidencia se aplica el mismo evento y se retiran las claves de vencimiento. Sin evidencia se conserva el bloqueo, se reprograma y a las 24 h se registra revisión manual y se emite `SUPPRESSION_BARRIER_STALE`. El ingreso autenticado en `S3_ONLY` usa el ambiente del origen y conserva el evento aun si el intento falta en la tabla nueva.
- **Riesgo residual aceptado:** una queja que el proveedor genera mientras un envío ya está en curso.

### 10.5 Diario de entregas fuera de PITR (H-07)

En el piloto, el registro de un intento Brevo incorpora de forma atómica una referencia de consulta y un marcador de reconstrucción. La recuperación del diario repone referencias previas al índice sin duplicar las ya procesadas. El identificador del proveedor se lee del resultado inmutable.

| Objeto | Momento | Contenido |
|---|---|---|
| `deliveries/<env>/<documentId>/<deliveryRequestId>/request.json` | Al crear la solicitud (inicial `initial-rev<n>` o reentrega con su `deliveryRequestId`), `If-None-Match: *` | `deliveryRequestId`, `intentId`, revisión, destinatario cifrado + HMAC, origen (sistema o cliente) |
| `…/<deliveryAttemptId>.attempt.json` | **Antes** de llamar al proveedor | `deliveryAttemptId`, `intentId`, proveedor, revisión, hora |
| `…/<deliveryAttemptId>.result.json` | Después de la respuesta | `MessageId` o error; `UNCERTAIN` si no hubo respuesta |

- **Recuperación:** toda solicitud sin estado terminal se reconstruye y se reprograma, incluidas las de comprobantes `AUTHORIZED`.
- Un intento sin `result.json` se concilia por el tag `deliveryAttemptId` en `email-events/` y en el proveedor. Si no se resuelve, queda `UNCERTAIN` con la política de duplicados de §10.1.
- La transacción de `SIGNED` crea la intención inicial, y la de `AUTHORIZED` crea la intención de revisar si corresponde un segundo aviso. `initial-rev<n>` usa la evidencia autorizada cuando ya existe al adquirir el intento. El RIDE se archiva en `delivered/<env>/<issuerId>/<documentId>/rev-<n>.<signed|authorized>.ride.pdf`. En `CERTIFICATION`, un destinatario fuera de la allowlist del emisor se trata como `PHYSICAL_DELIVERY`. En dev-celcer se utiliza entrega física durante #77. El escenario P-13 con proveedores simulados se ejecuta solo en pruebas aisladas. La factura recibe opcionalmente `deliveryEmail`; el diario guarda cifrado KMS con el identificador de solicitud como contexto y un HMAC separado para comparar supresiones.
- Un intento incierto puede tener un único sucesor con identidad propia y `possibleDuplicate=true`. Solo se habilita si se configura el plazo medido de conciliación, tras comprobar que ningún evento resolvió el intento original. El comportamiento por defecto conserva `UNCERTAIN`.
- El feed publica `eventType=DELIVERY_DEFERRED` junto con el estado fiscal vigente. El diferimiento no cambia la proyección fiscal del snapshot. La cola de espera se ordena por fecha del primer diferimiento dentro del emisor, y el saldo de Brevo se reserva condicionalmente por intento.

### Plantillas por emisor y ambiente

El catálogo interno mantiene la propiedad, las revisiones de correo y RIDE y su publicación condicional. La API administrativa y la fijación de versiones en los generadores se habilitan una vez aprobada la identidad de publicación y el mecanismo de recuperación. [Decisión del catálogo](decisions/template_catalog.md). La plantilla publicada se aplica al correo y al RIDE de las seis familias. La selección del RIDE se fija por documento, revisión y variante, y la del correo por solicitud de entrega. Una nota de crédito no comparte la de su factura.

El asunto y el cuerpo del correo indican si la autorización está pendiente o confirmada, según la evidencia que adjunta cada aviso. El texto de pendiente también es válido para un comprobante devuelto o no autorizado, porque un aviso inicial demorado puede salir después de esa respuesta. Un intento ya registrado conserva su estado al reanudarse.

### 10.6 Reglas generales

- `authorized-rev<n>` se procesa cuando el aviso inicial usó evidencia firmada. Si el comprobante no tiene destinatario, solo archiva el RIDE autorizado para descarga. El proceso no llama al proveedor ni consume cuota.
- Eventos y webhooks por ambiente, con rechazo de cualquier evento de otro ambiente (cerrado en la v3.1).
- Dominio: `From` verificado, `Reply-To` del emisor, DKIM por proveedor, un DMARC y MAIL FROM propio.
- Alarmas antes de la suspensión de SES (rebotes 10 %, quejas 0,5 %), en 8 % y 0,4 %. Los umbrales de revisión (5 % y 0,1 %) se consultan como métricas.
- El [piloto](decisions/production_pilot.md) usa SES como principal. Antes de activar Brevo exigir alarmas de saldo y conciliación (§11), capacidad, aislamiento de eventos y control de supresiones. Si no hay proveedor habilitado, diferir la entrega.

---

## 11. Observabilidad

- Correlación por `requestId`, `admissionKey`, `documentId`, `intentId`, `attemptId`, `deliveryRequestId` y `deliveryAttemptId`.
- EMF en grupos de log Standard; sin dimensiones por documento ni por dirección.
- **Alarmas.** Solo existen con ambiente fiscal de producción. Cada una invoca `alarm-notifier`, que envía desde `alerts@` un correo con diseño en español con el sistema y el ambiente, qué pasó, cuándo, qué hacer, la urgencia y dos enlaces a AWS: la alarma y los registros de esa hora. Los enlaces pasan por el portal de acceso configurado en `stage2.alarmPortal`; sin él abren la consola directamente. Si el envío falla o no se confirma, publica el aviso en texto en el tema de operaciones. El texto está en la descripción de la alarma. Si la función falla, el tema recibe el evento original. Un reintento puede duplicar el aviso. Los demás despliegues no tienen alarmas: sus métricas, colas y registros se consultan en CloudWatch.
  1. `InvoiceRejected`: comprobante en `RETURNED` o `NOT_AUTHORIZED`.
  2. `InvoiceStuck`: `ADMISSION_PENDING` > 5 min, decisión `COMMITTED` sin activar > 2 min, intención vencida, `RECONCILING` > `reconcileAlertAfter` o registro que el conciliador no pudo procesar.
  3. `DecisionRequired`: `CONFLICT`, `GAP_DECISION_REQUIRED` u origen no disponible.
  4. `SigningUnavailable`: firma bloqueada o certificado no coincidente.
  5. `CertificateExpiring`: certificado próximo a vencer.
  6. `FailedWork`: mensajes en cualquiera de las siete DLQ.
  7. `ApiFailures`: respuestas 5xx de API Gateway.
  8. `MailUndelivered`: `UNCERTAIN`, `DEFERRED_QUOTA`, `IssuerEmailSuspended` o error al recibir eventos de correo. La incertidumbre fiscal conserva la alerta de conciliación.
  9. `SesBounceCritical`: rebotes desde 8 %.
  10. `SesComplaintCritical`: quejas desde 0,4 %.
  11. `ReconcilerStoppedOrMailPaused`: control de correo distinto de `OPEN` durante 30 min o conciliador sin publicar la muestra en ese plazo. Mientras el correo esté pausado a propósito, esta alarma no distingue una detención del conciliador: comprobar sus ejecuciones a mano.
  12. `CustodyMonitorOverdue`: vigilancia de custodia sin éxito durante 15 min.
  13. `BackupMailAtRisk`: saldo de Brevo menor de 20 %, consulta de eventos fallida o sin éxito durante 15 min.
- Una alarma agrupa señales con la misma respuesta. Mientras siga activa no avisa de una segunda señal del grupo. Al atenderla, revisar todas sus métricas.
- Las limitaciones de Lambda, la presión y el rezago del masivo, el limitador SOAP, los conflictos del feed y el barrido de admisión se consultan como métricas. No envían avisos.
- Brevo se vigila aunque esté cerrado, para que el respaldo esté listo al abrirlo.
- p50/p95/p99 de admisión, despacho, autorización y entrega.
- EventBridge filtra `Token_POST` de CloudTrail por pool, `client_credentials` y HTTP 200. La métrica cuenta las emisiones exitosas por cliente y el log conserva el identificador durante siete días. No tiene alarma. El conector solicita el token en `/oauth2/token` y lo reutiliza hasta antes de su vencimiento.

---

## 12. Recuperación

- PITR en DynamoDB (hasta 35 días).
- Admisiones, evidencias, entregas y supresiones en S3 versionado con Object Lock y réplica a `evidence`.
- Control de correo en SSM.
- Procedimiento de §7.4 y §10.4. RPO/RTO medidos `[MED]`. Una región escritora; RTO pactado por contrato.

---

## 13. Presupuesto (H-25)

**Base:** us-east-1, USD, 30 días, sin capa gratuita, créditos ni impuestos.
- Modelo histórico anterior al ADR 013, sin vigencia para presupuestar dev `[PUB]`: `prod` USD 11,74 fijo + USD 2,62062 por cada 10.000 documentos; `dev` USD 4,14 con 1.000 sintéticos.
- **Cifras de control de la v3.1:** incremento de USD 0,7227 por cada 10.000; variable `prod` USD 3,34332 por cada 10.000; subtotales AWS de USD 16,21 / 19,22 / 49,31 / 350,21.

### 13.1 Escrituras S3 por flujo (origen)

**Delta D4, 15-12-2026.** [R2](../reviews/stage-5-plan.md) no añade PUT de objetos al admitir. Se incluyen 97 días de retención en origen y dos comprobaciones de extensión por lote al cierre, con hasta dos PUT de retención si hace falta ampliar. Para 10.000 admisiones diarias, 1.800 LIST a USD 0,005 por mil son USD 0,009 diarios. Por cada 10.000 pares candidatos, tres GET (decisión y dos retenciones) a USD 0,0004 por mil añaden USD 0,012. El subtotal modelado de esas solicitudes es USD 0,021 diarios, antes de etiquetas, versiones adicionales, renovaciones, lecturas fuertes, ejecuciones, almacenamiento y réplica. DeleteObjectVersion no añade cargo de solicitud. Supuestos de [S3 Standard en us-east-1](https://aws.amazon.com/s3/pricing/), sin medición de facturación.

| Flujo | Antes de SOAP | Después de SOAP | Entrega (2 avisos) | Total |
|---|---|---|---|---|
| **Individual** (1 admisión, 1 revisión, 1 intento, autorización, PDF) | anchor, decisión, `claim`, `signed`, `attempt.request` = 5 | `attempt.result`, `authorized`, `delivered` = 3 | `request` + 2 × (`attempt` + `result`) + 2 eventos = 7 | **15** |
| **Lote de N filas** | anchor y decisión del lote = 2; por fila `claim`, `signed`, `attempt.request` = 3N | 3N | 7N | **13N + 2** (+1 manifiesto si aplica) |
| **Recuperación** (por evento de restauración) | S3: LIST y GET de `admissions/`, `deliveries/` y `suppressions/` en la ventana; **sin PUT de documentos** (solo los de control). DynamoDB: una transacción de recreación más una de activación por admisión faltante (≈ 16 WRU c/u) | — | — | `[MED]` por evento; no recurrente |

**Supuesto de entrega:** una sola solicitud lógica (`request.json`) por documento para sus dos avisos. Si cada aviso lleva su propio `request.json`, son **16** PUT por documento individual y **14N + 2** por lote. Cada revisión adicional suma `signed` + intento (3 PUT). Cada reenvío de correo suma 2–3 PUT.

**Plantillas y RIDE.** La tabla es la base histórica. Al generar una variante nueva, suma un PUT de `*.template.json`, incluso para la selección base `{}`, y su réplica donde esté configurada. Si se generan las dos variantes para un documento, cuenta dos pins y un PDF adicional frente al supuesto de un PDF de la tabla. Cuando opera el catálogo de correo, suma un PUT de `email-template.json` por solicitud que fija selección y su réplica donde corresponda. El pin se reutiliza tras recuperar el PDF o repetir la solicitud.

Sin catálogo, una preparación de RIDE que necesita llamar al generador requiere una invocación v1. Con catálogo y sin PDF ni pin, requiere dos invocaciones, v2 para verificar la ausencia y v1 para generar. Con PDF o pin existente, una llamada v2 basta para recuperar el RIDE. Un intento con referencias de adjuntos en el diario puede reutilizarlas sin invocar al generador. Cada publicación que necesita archivar un candidato nuevo suma un PUT por canal y revisión y su réplica si está configurada. La reactivación de una revisión archivada reutiliza su referencia. Ver [selección de RIDE](../../src/invoicing/application/delivery/delivery_source.py), [diario de entrega](../../src/invoicing/application/delivery/delivery_journal.py) y [archivo de publicaciones](../../src/invoicing/application/templates/template_publication_archive.py).

### 13.2 Incremento v3.2 por cada 10.000 documentos individuales (2 avisos)

| Partida | Cantidad de uso | Tarifa | USD |
|---|---|---|---:|
| PUT de entrega y eventos en origen | 7 × 10.000 `[MED]` | 0,005/1.000 `[PUB]` | 0,3500 |
| Réplica de esos PUT en destino | 70.000 `[MED]` | 0,005/1.000 `[PUB]` | 0,3500 |
| Almacenamiento y transferencia de esos objetos | ≈ 3 KB/doc `[MED]` | 0,023/GB-mes y 0,02/GB `[PUB]`/`[COT]` | 0,0013 |
| Transacciones de reserva y activación | +8 WRU/doc `[MED]` | 0,625/millón `[PUB]` | 0,0500 |
| Limitador SOAP (slots y tasas) | 4 escrituras transaccionales por llamada y liberación condicional de los slots | 0,625/millón WRU `[PUB]` | ≈ 0,15 `[MED]` |
| Lectura fuerte de supresión antes de cada envío | 20.000 RRU `[MED]` | 0,125/millón `[PUB]` | 0,0025 |
| **Segundo aviso por SES** | 10.000 correos + 1 GB `[MED]` | 0,10/1.000 + 0,12/GB `[PUB]` | 1,1200 |
| **Incremento v3.2** | | | **1,8738** |
| **Incremento con limitador T2.5** | | | **≈ 2,0238** |

Las cantidades `[MED]` son supuestos de uso que se sustituyen por consumo medido; las tarifas `[PUB]` son públicas de us-east-1. El turno de serie y las generaciones de ingreso de la v3.3 reutilizan escrituras ya contadas (actualizaciones de `COUNTER` dentro de transacciones existentes y el mismo PUT de supresión), así que su incremento es despreciable frente a estas partidas `[MED]`.

T2.3 agrega un ítem `NUMBER#` por documento en la transacción de activación. Eso agrega lecturas fuertes de `HEADER` y `NUMBER#` en la activación, y una escritura transaccional por documento con número nuevo. Para un ítem de hasta 1 KB, son 2 WRU adicionales, aproximadamente USD 0,0125 por 10.000 documentos a la tarifa de la tabla. Cada resolución agrega un `GAPRES#`. Cada salto agrega también una escritura condicional de preparación y un PUT retentivo `claim/` en origen, con su réplica.

T2.7 agrega la proyección `FEED#…/DOC#<documentId>` en la transacción de cada evento del feed: una escritura transaccional de hasta 1 KB (2 WRU) por evento. Con 6 a 7 eventos por documento en el camino feliz son 12 a 14 WRU, aproximadamente USD 0,075 a 0,09 por 10.000 documentos `[MED]`. La proyección no expira: unos 0,25 KB por documento, despreciable frente al almacenamiento de la tabla.

**Variable `prod` v3.2:** 3,34332 + 1,8738 = **USD 5,21712 por cada 10.000** (2 avisos). Con 1 aviso: −1,12 (SES) − 0,30 (3 PUT menos en origen y réplica) = **USD 3,79712**.

**Partidas adicionales del diseño actual.** Estos cargos se suman al modelo según los conteos de §13.1. Usa USD 0,005 por 1.000 PUT Standard y por 1.000 PUT de réplica para el supuesto de tarifa de esta sección. Para Lambda se aplica la primera escala on-demand de arm64 en us-east-1, USD 0,20 por millón de invocaciones y USD 0,0000133334 por GB-s. El generador tiene 512 MiB. [Precios de S3](https://aws.amazon.com/s3/pricing/) y [precios de Lambda](https://aws.amazon.com/lambda/pricing/).

| Partida | Cuenta | USD |
|---|---|---:|
| Pin de RIDE en origen | 10.000 variantes × USD 0,005 / 1.000 | 0,05 |
| Réplica del pin de RIDE | 10.000 variantes replicadas × USD 0,005 / 1.000 | 0,05 |
| Pin de correo | 10.000 solicitudes con selección × USD 0,005 / 1.000 | 0,05 en origen + 0,05 si se replica |
| Invocaciones del generador sin catálogo | 10.000 variantes nuevas × 1 × USD 0,20 / 1.000.000 | 0,002 |
| Invocaciones con catálogo y sin evidencia | 10.000 variantes nuevas × 2 × USD 0,20 / 1.000.000 | 0,004 |
| Duración facturable del generador | 0,5 GB × segundos facturados acumulados de todas las invocaciones × USD 0,0000133334 | USD 0,0000066667 por segundo acumulado |
| Candidato de publicación nuevo | 1 PUT × USD 0,005 / 1.000 | 0,000005 en origen + 0,000005 si se replica |
| PDF adicional sobre la base histórica | 10.000 PDF adicionales × USD 0,005 / 1.000 | 0,05 en origen + 0,05 si se replica |

Para 10.000 variantes nuevas sin catálogo, un pin por variante y réplica habilitada, el incremento por solicitudes es USD 0,102. Para el mismo volumen con catálogo, sin evidencia previa, un pin por RIDE y un pin de correo por documento con ambas réplicas, el incremento por solicitudes es USD 0,204. Para dev se omiten los PUT de réplica. A esas cifras se añaden los candidatos nuevos y, cuando corresponda, el PDF adicional. La duración, lecturas de S3 y DynamoDB, almacenamiento y transferencia se calculan con el tamaño y uso medidos por ambiente. Estos ejemplos no presuponen un tiempo de renderizado.

### 13.3 Escenarios mensuales (2 avisos)

| Documentos/mes `prod` | `prod` | Simulación retirada | **Subtotal histórico AWS** | Recargo `F` | Correo plan B |
|---:|---:|---:|---:|---:|---|
| 1.000 | 12,26 | 4,20 | **16,46** | + 0,024 F | Tramo de 5.000/mes, USD 9 `[PUB]`: cubre 1.000 × 2 |
| 10.000 | 16,93 | 4,20 | **21,13** | + 0,132 F | Tramo ≥ pico × 2 × 3 días (6.000 en el ejemplo) `[COT]` |
| 100.000 | 63,66 | 4,20 | **67,86** | + 1,212 F | `[COT]` |
| 1.000.000 | 530,95 | 4,20 | **535,15** | + 12,012 F | `[COT]` o plan privado |

Modelo previo al ADR 013. El valor de USD 4,20 corresponde a la simulación retirada y no estima el dev actual. Para Celcer usar las [mediciones de #77](../reports/issue-77-dev-celcer.md). Fórmula del subtotal histórico de AWS `11,74 + (5,21712 − 0,025) × documentosProd / 10.000 + 4,20`.

**Notas del cálculo:**
- **Simulador histórico de `dev` sin dev-celcer (1.000 sintéticos/mes, correo simulado, sin réplica):** 4,14 + 9 PUT/doc × 1.000 × 0,005/1.000 (0,045) + DynamoDB (≈ 0,01) = **4,20**.
- **Recargo `F`:**
  - **Valor unitario regional:** tarifa pública `[PUB]` **pendiente de verificar** en la página de precios de SQS para us-east-1; se contrasta con la primera factura.
  - **Solicitudes calificadas:** consumo `[MED]`. Supuesto: 12 por documento (envío, recepción, borrado y cambio de visibilidad en varias colas) → 120.000 por cada 10.000 en `prod`.
- **Réplica:** el origen y la cuenta `evidence` están en `us-east-1`, la región que permite la SCP `region-guard` de la OU `Workloads`. Los escenarios descuentan ≈ USD 0,025 por cada 10.000 documentos del modelo histórico por la transferencia interregional. La custodia usa una cuenta separada y Object Lock y comparte el riesgo de una interrupción regional.
- **KMS con Bucket Keys:** las solicitudes residuales (una por clave de datos de bucket y período) se estiman en < USD 0,01/mes por bucket `[MED]`.
- **Brevo como principal todo el mes** (SES sin aprobar): se restan los USD 2,24 de SES por cada 10.000 y se suma un tramo ≥ 20.000 créditos/mes para 10.000 documentos `[COT]`.

**Total mensual = subtotal AWS + coeficiente × `F` + plan de correo B.** Con el tramo de entrada (USD 9) a 10.000 documentos son ≈ USD 30,13 + 0,132 F, **pero ese tramo no cubre la contingencia de 6.000 créditos**.

**Pendiente para cerrar el total:**
- tramo de Brevo `[COT]`;
- importe de `F` `[MED]`;
- avisos reales por documento, GB-s, tamaño de artefactos, logs y reintentos `[MED]`;
- histórico de DynamoDB, PITR y S3, transferencia de salida y soporte AWS.

---

## 14. Decisiones de arquitectura (ADR)

Los números de la tabla son los del diseño original. Para distinguir las decisiones posteriores con numeración coincidente, consultar por título [capacidad por emisor](decisions/multi_issuer_capacity.md) y [primer emisor](decisions/production_pilot.md).

| ADR | Decisión |
|---|---|
| 001 | Serverless; procesos fragmentados; funciones separadas por permisos y duración |
| 002 | DynamoDB on-demand |
| 003 | Intenciones hasta `DONE`; `DONE` local certifica la transición; los efectos externos se deciden por evidencia en S3 |
| 004 | SQS Standard, distribución por emisor, carriles y límites de cupo y tasa. Circuitos por operación y ambiente con una sonda transaccional y recuperación gradual según §8. |
| 005 | SOAP individual por clave |
| 006 | SES plan A, Brevo plan B; conmutación de envíos nuevos; dimensionamiento por pico y autonomía; la cuota de correo nunca limita la admisión fiscal |
| 007 | Parameter Store + KMS por ARN + `signer` con ABAC y cotejo en cada firma |
| 008 | Token de 4 h; API ≤ 60 s desde `T0`; emisión de URL sin caché; acceso por URL ≤ 5 min desde `T0` |
| 009 | Matriz única de entrega (§10.3), con el criterio de la liquidación de compra |
| 010 | XML y PDF entregado con hash en S3 Standard |
| 011 | Firmante Python 3.12 con SignXML 5.4.0 y perfil XAdES-BES 1.3.2 enveloped del SRI (RSA-SHA1, SHA-1, C14N inclusiva); conformidad demostrada con `AUTORIZADO` en `CERTIFICATION` para factura 2.1.0 (reporte T0.5); `xades4j` descartado sin ejecución en certificación. |
| 012 | Una región, sin VPC, réplica a `evidence` |
| 013 | [Cuatro cuentas y custodia por destino](decisions/dev_celcer.md). Fiscal 1 en dev aislado y 2 en producción, fijado al admitir |
| 014 | Un único numerador por serie (ERP externo o API automática para facturas) y un turno por serie hasta el resultado de recepción. El código 70 exclusivo verificado según §7.3 permite liberar el turno y consultar el documento de forma independiente. Un permiso explícito por revisión concede ese mismo turno una vez a un número menor que `nextToDispatch`, con claim vigente y sin retroceder el cursor ni la última fecha. La resolución de huecos sigue a cargo del emisor. `TRANSMIT_OUT_OF_ORDER` sigue deshabilitada en el piloto. Segundo punto opcional. |
| 015 | Feed con `SEQ#<20 dígitos>` y lectura desde la última secuencia entregada + 1 |
| 016 | **Frontera única de confirmación:** anchor → reserva exclusiva por propietario → decisión `COMMITTED` en S3 → activación idempotente de la admisión y la reserva; diarios de admisión, entrega y supresión en S3 fuera de PITR; control de correo e `ingressGeneration` en SSM |
| 017 | Replay unificado: `202` con el recurso original y `Idempotent-Replay: true`; precedencia transporte → negocio → nuevo |
| 018 | Retransmisión SOAP solo por las causales R1–R3; el tiempo solo escala |

---

## 15. Validaciones pendientes y efecto sobre el piloto

La cuenta `evidence` opera en `us-east-1` junto con los orígenes fiscales. La prueba de réplica entre cuentas queda para el primer despliegue de los orígenes fiscales.

| Tema | Responsable | Evidencia pendiente | Efecto sobre la salida a producción |
|---|---|---|---|
| Firmante XAdES conforme | CodeLabs | Factura 2.1.0 autorizada en `CERTIFICATION` (T0.5). Falta un comprobante autorizado por cada tipo restante | **Bloquea** cada tipo sin evidencia |
| Leyenda RIMPE negocio popular | Emisor, con asesor tributario; CodeLabs para la prueba en `celcer` | Criterio escrito sobre la leyenda y factura de ese régimen autorizada en `CERTIFICATION` | **Bloquea** solo a emisores de ese régimen |
| Diario de numeración del ERP en `EXTERNAL` | Cliente piloto (ERP) | Pareja `(serie, secuencial) ↔ externalId` persistida y exportable; corte verificable | **Bloquea** la salida |
| Numeración `AUTOMATIC` | Codelabs | Corte confirmado, exclusividad, repetición idempotente y recuperación desde evidencia fiscal | **Bloquea** la apertura automática sin verificación |
| Envío en orden por serie y respuesta de `gap-resolutions` en `EXTERNAL` | Cliente piloto (ERP) | Conector que publica en orden y responde `WAIT` o `SKIP_AND_CONTINUE` | **Bloquea** la salida |
| `gapPolicy` del emisor | Emisor, con asesor tributario | Política escrita | Sin política escrita: `WAIT_FOR_ERP` (orden sobre inmediatez) |
| Tratamiento de huecos | Emisor, con asesor tributario | Política y referencia de anulación en el ERP | El emisor autoriza `SKIP_AND_CONTINUE` al registrar la anulación. CodeLabs registra la evidencia según §7.2. |
| Causal R2 (códigos `DEVUELTA` que admiten reenvío) | CodeLabs con asesor tributario | Lista cerrada de la ficha 2.34 | No bloquea; sin la lista, solo R1 y R3 |
| Habilitación de correcciones | Operación de CodeLabs | Clasificación de recepción y autorización según la [matriz de T3.2](../reviews/T3.2-sri-criteria.md#4-matriz-de-códigos); `correctionEnabled` se administra en el perfil de emisor y ambiente | Deshabilitada por defecto en todos los ambientes. R2 mantiene su política. Conforme al dictamen normativo de T3.2, se registra el plazo de rectificación del art. 9 de la Res. 233. Queda pendiente el alcance del inciso de emisores masivos del art. 7. |
| Matriz de entrega (§10.3): consumidor final, impreso | Asesor tributario | Criterio escrito | No bloquea; regla provisional habilitada |
| Segundo punto de emisión para masivo | Emisor | Trámite SRI y configuración ERP | No bloquea la caja; sin él, el masivo comparte el límite de la serie (§7.2) |
| Capacidad SOAP sostenible | CodeLabs con el SRI | Medición; límite acordado | **Limita** el volumen inicial |
| Acceso a producción de SES | CodeLabs | Aprobación | Sin SES, exigir contingencia verificada antes de enviar por Brevo |
| Tramo de Brevo | CodeLabs | Cotización ≥ pico × avisos × autonomía | **Bloquea** si no cubre el pico del emisor piloto |
| `F`, avisos reales | CodeLabs | Factura y medición | No bloquea; afecta el precio |
| Parámetros `[MED]` (`orderHoldMax`, `reconcileAlertAfter`, umbrales, p99,9 de eventos) | CodeLabs | Medición en `CERTIFICATION` | Se sale con los valores conservadores |
| IP fija | CodeLabs | Confirmación de que no aplica | Si aplica, **bloquea** |
| LOPDP | CodeLabs | Contratos y región | **Bloquea** la salida |

---

## 16. Plan de implementación

| Etapa | Entregable | Criterio para avanzar |
|---|---|---|
| 0 · Fundaciones | Cuatro cuentas, verificación OIDC, simuladores locales, spike del firmante, solicitud de SES, parámetro SSM de control | Factura autorizada en `CERTIFICATION`; pruebas negativas de `dev` |
| 1 · Tributación y piloto | Diario y conector del ERP en orden, `gapPolicy`, matriz §10.3, tramo de Brevo | Bloqueos de §15 con responsable y fecha |
| 2 · Factura individual E2E | Admisión de cuatro pasos, activador, despacho serializado, `signer`, SOAP R1–R3, feed, diario de entregas, correo | P-01, P-02, P-03, P-04, P-10, P-11 y P-12 según el [alcance de aceptación de la etapa 2](decisions/stage_two_acceptance.md) |
| 3 · Seis familias y revisiones | Correcciones, reentregas y anulaciones con clave de negocio | P-05, P-06, P-07, P-09, P-13 |
| 4 · Masivo | Lotes en línea y por manifiesto, importador, contadores | P-02 (lotes), P-08, P-14, P-15 |
| 5 · Producción controlada | Un emisor en `PRODUCTION` con la matriz §10.3 | Todas las pruebas de §17 superadas y §15 sin bloqueos abiertos |

---

## 17. Pruebas de aceptación

Las ejecuciones en dev con simuladores son históricas. Repetir fallos y carga únicamente en local o CI aislada. El [reporte T2.12](../reports/T2.12.md) adjunta la evidencia de la etapa 2 en dev. El estado de la matriz indica el alcance ejecutado de cada caso y conserva los escenarios de etapas posteriores.

| ID | Prueba | Resultado requerido | Estado |
|---|---|---|---|
| P-01 | Corte de internet, reinicio y replay | Una venta, un documento, una identidad fiscal | Ejecutada en dev |
| P-02 | **Frontera de admisión (H-02, H-05).** En tres variantes (individual, lote en línea y lote por manifiesto): (a) detener la `api` después de cada paso de §4.1, dejando correr Streams, publicador, importador y workers; (b) perder la respuesta HTTP tras el paso 3; (c) **A y B con la misma operación y distinta `Idempotency-Key`, intercaladas antes de reservar**; (d) **PITR al instante exacto entre la reserva y la decisión**, con el `COMMITTED` ya escrito en S3; (e) **cambio de propietario tras un abandono:** A reserva → punto PITR → `ABANDONED` para A y reserva liberada → B reserva, obtiene `COMMITTED` y recibe su `202` → restauración | **Antes de la decisión:** cero admisiones públicas, cero eventos, cero firmas y cero SOAP. **Después:** el mismo ID se recupera y se activa una sola vez. En (c): **un solo ID de negocio y una sola activación**; el perdedor recibe `ADMISSION_IN_PROGRESS` o el ID ganador. En (d): **el `restore-orchestrator` activa sin un nuevo POST ni GET**. En (e): A queda `ABANDONED`, su reserva se libera condicionalmente y **B se activa con su ID original**, sin bloqueo de serie ni un nuevo POST. El manifiesto sigue disponible durante la ventana del anchor. | (a–c) ejecutadas para factura individual |
| P-03 | **Efectos externos (H-07).** Mensaje en DLQ y mensaje expirado. **Secuencia 1:** SES acepta la reentrega de una factura `AUTHORIZED`, se pierde la respuesta y ocurre PITR antes del evento del proveedor. | **Una transición local por intención** y, ante incertidumbre externa, **como máximo un reenvío marcado** `POSSIBLE_DUPLICATE`. La solicitud original se recupera desde `deliveries/` con su `deliveryRequestId` y queda `UNCERTAIN` hasta conciliarse por el tag; como máximo un `POSSIBLE_DUPLICATE`. | Recuperación de cola ejecutada en dev. Secuencia 1, etapa 5 |
| P-04 | Timeout tras el envío; 2 h de consultas sin coincidencias | `RECONCILING` sostenido; alerta a los 60 min; **cero retransmisiones** sin R1–R3 | Ejecutada en dev con reloj controlado |
| P-05 | Dos revisiones del mismo número con un worker antiguo y competencia por el turno entre la revisión con permiso y el siguiente número. Restauración antes del 1042 con pendiente en el ERP. | Un solo turno, mismo claim y secuencial; la liberación con permiso conserva el cursor; cero efectos de la revisión vieja. Tras restaurar, solo se reabren series conciliadas. | Escenario sin restauración en T3.2; PITR en etapa 5 |
| P-06 | Lote de certificación retenido durante la promoción del emisor | Cero firmas con ambiente 2 y cero llamadas a `cel` | Propuesta |
| P-07 | Referencias cruzadas entre emisores; certificado rotado con la caché caliente | Nada aparece en otro ámbito; `CERTIFICATE_NOT_ACTIVE` | Propuesta |
| P-08 | Conflicto de número después del `202` | `CONFLICT` en `GET` y en el feed; ningún `409` tardío | Propuesta |
| P-09 | **Replay (H-05):** repetir corrección, reentrega, lote y anulación después de 30 días, con la misma y con otra `Idempotency-Key`; PITR y repetición | `202` + `Idempotent-Replay: true` con el mismo recurso en todos los casos; contenido distinto → `409 BUSINESS_KEY_CONFLICT`; referencias reconstruidas desde `admissions/` | Corrección en T3.2; reentrega y anulación en T3.3; matriz en T3.4, lotes en etapa 4 y PITR en etapa 5 |
| P-10 | **Bloqueo (H-14):** bloquear en `T0`; pedir una URL nueva a `T0` + 29 s; descargar con una URL emitida en `T0` − 10 s | URL nueva denegada; la URL previa deja de servir a los 5 min de su emisión; API denegada en ≤ 60 s | Bloqueo aislado y expiración real en dev |
| P-11 | **Feed (H-31).** (a) Insertar 1–105; leer desde los cursores 0, 9, 10, 99 y 100 con páginas de 1, 3, 4 y 7. (b) Insertar 1–99; leer desde el cursor 0 con páginas de 7; confirmar 100–105 durante la lectura; si una página termina sin `LastEvaluatedKey` antes del commit, reconsultar desde el cursor. | (a) Desde el cursor `c`, el **sufijo** entregado es exactamente `[c+1..105]`; con el cursor 99, `[100..105]`; sin omisiones ni repeticiones. (b) El prefijo consumido más el sufijo posterior dan exactamente `[1..105]`; nunca se entrega 101 antes que 100. | Ejecutada en dev |
| P-12 | **Supresión tras PITR (H-13).** (a) **Secuencia 2:** entra una queja después del último conteo y antes de la reapertura. (b) **Retener un PUT de la generación `g` hasta después de la conmutación**, con un ULID menor que los ya aplicados. (c) **Detener una invocación de `g+1` entre S3 y DynamoDB.** (d) **Fallo de la escritura en la tabla después de declarar `C2` y antes de habilitar el proveedor**, con un worker listo para enviar a ese destinatario. | En (a)–(c), **la supresión está aplicada en la tabla nueva antes de habilitar cualquier envío** a ese destinatario. En (d), **la barrera `PENDING_BARRIER` bloquea el envío** con los dos proveedores hasta conciliar. `C1` y `C2` se acreditan por conteo de enumerados frente a aplicados. Cada proveedor se reabre solo con su condición. | Barreras (a,c,d) ejecutadas en dev. Conmutación completa, etapa 5 |
| P-13 | SES acepta y devuelve error; evento de otro ambiente; envío de prueba fuera de la allowlist; saldo de Brevo en cero | `UNCERTAIN`; evento rechazado; simulador usado; `DEFERRED_QUOTA` sin afectar la admisión fiscal | Propuesta |
| P-14 | **Orden (H-09).** (a) **Bloquear el 1042 después de registrar el intento y antes de obtener el slot.** (b) Timeout del 1042 tras un posible envío. (c) 1043 listo con el 1042 sin admitir; vence `orderHoldMax`; el ERP responde `WAIT` y `SKIP_AND_CONTINUE`. (d) Fecha decreciente. (e) **R1 seguido de `RECIBIDA`:** el primer intento del 1042 falla antes de enviar bytes y el segundo obtiene `RECIBIDA`. (f) 70 verificado, reanudación y autorización tardía. | (a) **El 1043 produce cero llamadas** mientras el 1042 conserve el turno. (b) El turno se conserva en `RECONCILING` hasta la consulta o `RELEASE_TURN`. (c) `GAP_DECISION_REQUIRED`; cada resolución produce su efecto; `TRANSMIT_OUT_OF_ORDER` rechazada en el piloto. (d) `DATE_ORDER_VIOLATION`. (e) Dos `attemptId` distintos, cada uno con su par request/result; la serie avanza una sola vez con el segundo; **cero llamadas del 1043 entre ambos**. (f) El 1043 despierta una vez. Sin avance ante 70 ambiguo ni segundo avance al autorizar. Throughput por serie medido. | Propuesta |
| P-15 | [Lote de 500 en local o CI aislada](decisions/batch_limit.md) en varias series con reinicio en 250, caché fría y latencia SOAP reducida | Contadores exactos; tasa SOAP ≤ límite; SLO de caja sostenido; costo por 1.000 medido | Propuesta |

**Objetivos internos:**
- Admisión individual p95 < 1 s (dos PUT condicionales y dos transacciones) `[MED]`.
- Cero duplicados fiscales.
- Trazabilidad completa de cada documento.
- API ≤ 60 s y URLs ≤ 5 min desde `T0`.

---

## 18. Tabla de cierre

### 18.0 Intercalaciones de la verificación de la v3.3 (cerradas en la v3.4)

| ID | Sección cambiada | Criterio de aceptación | Evidencia pendiente |
|---|---|---|---|
| H-02 / H-05 | §7.4 paso 3, P-02 (e) | Ante una discrepancia de propietario, se consulta la decisión del propietario restaurado. Con `ABANDONED` o `SUPERSEDED`: liberación condicional de su reserva y activación de B con su ID original. Con dos commits o evidencia incompleta: bloqueo. Sin un nuevo POST del ERP. | Ejecución de P-02 (e) (CodeLabs) |
| H-13 | §7.1, §10.4, P-12 (d) | Barrera `PENDING_BARRIER` en la tabla antes del PUT; los workers la tratan como supresión para ambos proveedores; aplicación y acuse después; interrupción = bloqueo hasta conciliar; replay de `C1` para la generación previa | Ejecución de P-12 (d) (CodeLabs) |
| H-09 | §5.1, §7.2, P-14 (e) | R1 cierra el intento; `attemptId` nuevo condicionado a `turnVersion` e intento previo; un par request/result por llamada; avance único con el resultado del intento vigente | Ejecución de P-14 (e) (CodeLabs) |
| H-25 (pulido) | §13.3 | Valor unitario de `F` como `[PUB]` pendiente de verificar; solicitudes calificadas como `[MED]` | Primera factura (CodeLabs) |

### 18.1 Bloqueos de la verificación de la v3.2 (cerrados en la v3.3)

| ID | Sección cambiada | Criterio de aceptación | Evidencia pendiente |
|---|---|---|---|
| H-02 / H-05 · bloqueo 1 | §4.1 (paso 2, colisión, abandono, paso 4), §6.2, §7.1, §7.4 paso 3, ADR 016, P-02 | Reserva exclusiva por `ownerAdmissionKey` + `resourceId`; el perdedor nunca confirma; la activación pasa la admisión y la reserva a `ACTIVE`; recuperación de `COMMITTED + PENDING` sin un nuevo POST o GET | Ejecución de P-02 (c) y (d) en tres variantes (CodeLabs) |
| H-13 · bloqueo 2 | §7.4, §7.5, §10.4 | Generaciones de ingreso selladas y drenadas; `C1` y `C2` por conteo de persistidos frente a aplicados; acuse tras aplicar; condición común de ambos orígenes y condición propia de cada proveedor | Ejecución de P-12 (b) y (c) (CodeLabs) |
| H-09 · bloqueo 3 | §4, §7.1, §7.2, ADR 014, P-14 | Turno único desde la adjudicación hasta el resultado de la recepción, incluida la espera del limitador; avance condicional; turno retenido ante incertidumbre; `TRANSMIT_OUT_OF_ORDER` deshabilitada | Ejecución de P-14 (a) y (b) (CodeLabs); `gapPolicy` escrita (emisor) |
| H-25 | §13.1–§13.3 | Subtotal de 1 millón = USD 537,65; fórmula visible; cantidades `[MED]` separadas de tarifas `[PUB]`; supuesto de `request.json` explícito (15/16 y 13N+2/14N+2) | Consumo medido en el piloto (CodeLabs) |
| Pulido | §9, §13.1, P-03 | URL anclada a `authCheckedAt`; recuperación contada como transacciones DynamoDB; redacción de P-03 alineada con §10.1 | — |

### 18.2 Cierres de la v3.2 que se conservan

Resolución **documental**. La ejecución de pruebas se registra por separado en §17.

| ID | Sección cambiada | Criterio de aceptación | Evidencia pendiente |
|---|---|---|---|
| H-02 | §1, §3, §4.1, §5, §6.1, §7.4, §7.5, ADR 016, P-02 | Frontera única = decisión `COMMITTED` en S3. Antes de ella no hay trabajo público ni procesable; después, mismo ID y activación única; manifiesto conservado durante la ventana del anchor | Ejecución de P-02 en tres variantes (CodeLabs) |
| H-05 | §6.2, §7.1, §7.4, ADR 017, P-09 | Replay siempre `202` + `Idempotent-Replay`; precedencia transporte → negocio; referencias reconstruidas desde `admissions/` | Ejecución de P-09 (CodeLabs) |
| H-07 | §7.1, §7.4, §10.5, ADR 003, P-03 | `DONE` local separado de la aceptación externa; diario `deliveries/` fuera de PITR; solicitudes recuperables también en comprobantes finales | Ejecución de P-03, secuencia 1 (CodeLabs) |
| H-08 | §4, §5.1, §15, ADR 018, P-04 | El tiempo solo alerta y escala; retransmisión solo por R1–R3 | Lista de códigos R2 (CodeLabs con asesor tributario); P-04 |
| H-09 | §4, §5, §7.2, §8, §15, ADR 014, P-14 | Punto actual y numerador único; despacho serializado; el emisor resuelve el hueco; costo de throughput declarado; segundo punto opcional | `gapPolicy` escrita (emisor con asesor); conector con `gap-resolutions` (ERP); P-14 |
| H-10 | §2, §10.3, §15, §16, ADR 009 | Una sola matriz con regla, habilitación, responsable y evidencia por caso, usada en todo el documento | Criterios escritos (asesor tributario) |
| H-12 | §10.2, §13, §15, ADR 006 | Fórmula de créditos por pico, avisos y autonomía; capacidad expuesta; el saldo agotado no limita la admisión fiscal | Cotización del tramo (CodeLabs); P-13 |
| H-13 | §7.4, §10.4, §12, P-12 | Control en SSM; cortes `C1` y `C2`; ingress conmutado antes del catch-up; habilitación separada por proveedor | Ejecución de P-12, secuencia 2 (CodeLabs) |
| H-14 | §6, §9, ADR 008, P-10 | Medición desde `T0`; emisión de URL sin caché; acceso ≤ 5 min | Ejecución de P-10 (CodeLabs) |
| H-25 | §13 | Flujos individual (15 PUT), lote (13N + 2) y recuperación; cifras de control reproducidas; réplica en `us-east-1`; `[PUB]`, `[COT]` y `[MED]` separados | Cotización de Brevo y `F` (CodeLabs) |
| H-31 | §6.1, ADR 015, P-11 | 20 dígitos; lectura desde la última entregada + 1; sufijo y concatenación distinguidos; prueba concurrente con reconsulta | Ejecución de P-11 (CodeLabs) |
