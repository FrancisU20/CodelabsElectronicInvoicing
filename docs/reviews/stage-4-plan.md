# Revisión del plan de la etapa 4 · Masivo (PR #84, issue #83)

**Dictamen:** Cambios requeridos
**Commit revisado:** `91b7b09` (base `9d7d07a`)

En el repositorio no había ningún dictamen previo de este plan. El reporte de cierre menciona "cuatro correcciones aprobadas por Claude", pero ese dictamen no existe en `dev`, en los worktrees ni en el PR. Este es el primer dictamen registrado.

## Verificación ejecutada

- **Alcance:** el PR solo cambia `docs/IMPLEMENTATION_PLAN.md`, en dos commits (`695672f` y `91b7b09`). Quality está en SUCCESS.
- **Cotejo con la arquitectura (`origin/dev`):**
  - ARCHITECTURE_v3_4.md: §3, §4.1, §6, §6.1, §6.2, §7.1, §7.2, §7.5, §8, §13.1 y §17;
  - ADDENDUM_01, A1 a A3;
  - `decisions/template_catalog.md`;
  - `infra/storage.py`, `infra/stage2_*`.
- **Pruebas que el plan cita como evidencia previa de P-14:** existen en `tests/acceptance` sobre `9d7d07a`.

Lo que está bien:
- Cubre todas las pruebas asignadas: P-02 (a–c) en las dos variantes de lote, P-06 con lote retenido, P-08, P-09 de lotes, P-14 y P-15.
- Deja P-02 (d)(e) y el PITR para la etapa 5.
- Respeta el límite de 700 líneas por tarea.
- Usa la identidad de fila del Anexo 01, con su vector de referencia.
- La tabla de P-14 separa lo que ya está probado en documentos individuales de lo que falta probar con lotes.

## Hallazgos

| # | Severidad | Ubicación | Problema | Corrección exacta | Cómo se verifica |
|---|---|---|---|---|---|
| 1 | Mayor | Etapa 4, falta una tarea | El plan no tiene una tarea de infraestructura. `batch-importer` no existe en `infra/`. Faltan la Lambda, la cola `IMPORT` con su DLQ, los permisos mínimos de §3 (leer `manifests/` y `admissions/`), la URL de carga en el bucket de staging, el prefijo `manifests/` con su retención por objeto (respuesta 3) y las alarmas. En la etapa 2 esto fue la tarea T2.10. | Agregar **T4.x · Infraestructura de lotes** al final de 4b, antes de 4c: <ul><li>CDK de `batch-importer` con concurrencia reservada y timeout menor de 900 s;</li><li>cola y DLQ con `ReportBatchItemFailures`;</li><li>IAM de mínimo privilegio;</li><li>reglas de ciclo de vida de `manifests/` y `staging/`;</li><li>alarmas de DLQ y de edad del mensaje.</li></ul>Sin NAT, sin GSIs nuevos y sin costo fijo. | `cdk synth`, más pruebas en `tests/unit/infrastructure` que comprueben: permisos solo sobre `manifests/*` y `admissions/*`, ausencia de `s3:BypassGovernanceRetention`, DLQ con alarma y retención de Object Lock en el bucket que guarda `manifests/`. |
| 2 | Mayor | T4.3 | El plan pide un "evento inicial" al activar el lote, pero §6.1 define el feed y su snapshot **por documento** (`FEED#…/DOC#<documentId>`). Un evento del lote no tiene documento al que proyectarse y rompería la resincronización. | Quitar "evento inicial" de T4.3. La activación del lote escribe `ADMISSION#`, `BATCHREF#`, `BATCH#/HEADER`, `IDEM#` y la intención `IMPORT`, **sin evento de feed**. Cada fila publica su evento `ACCEPTED` en la transacción que la materializa (T4.8; respuesta 5). | En T4.3: tras activar el lote, `lastSeq` no cambia. En T4.8: cada `ITEM#` materializado suma exactamente un `SEQ#` y su snapshot `DOC#`. |
| 3 | Mayor | T4.8 | Falta la clave de negocio de cada fila. Sin reservar `EXT#` por fila, la misma venta puede emitirse dos veces: una por la ruta individual y otra en un lote (respuesta 2). | Agregar a T4.8: en la misma transacción de materialización, `EXT#<externalId>` de la fila con `state = ACTIVE`, `ownerAdmissionKey` del lote, `resourceId = documentId` de la fila y `payloadHash` de la fila, con los estados de la respuesta 2. | `test_batch_row_and_individual_route_share_external_id`: <ul><li>fila con un `externalId` ya activo por la ruta individual y el mismo hash → fila `DUPLICATE` enlazada al documento existente, sin `claim` ni SOAP;</li><li>con otro hash → `REJECTED BUSINESS_KEY_CONFLICT`;</li><li>a la inversa, un POST individual con el `externalId` de una fila activa → replay `202` con el `documentId` de la fila.</li></ul> |
| 4 | Menor | Línea 106 (cierre de la etapa 3) | La frase "La etapa 4 conserva P-02 de lotes, P-06 …, P-09 de lotes y P-15" omite P-14, que ahora es T4.14. | Agregar P-14 a esa frase. | Lectura. |
| 5 | Menor | "Preguntas para el arquitecto" | Las preguntas quedan respondidas aquí. | Sustituir la sección por un enlace a este dictamen y copiar en cada tarea afectada la decisión que le corresponde (T4.1, T4.2, T4.5–T4.8, T4.10, T4.11, T4.14 y T4.15). | Lectura. |

## Respuestas a las preguntas del plan

**1. Límites, formato, validación y `payloadHash` (T4.1, T4.5)**
- **Una familia por lote.** El campo `documentType` del lote es obligatorio y su puerta por familia se aplica antes del anclaje.
  - Así el gate, la ruta lógica y los contadores tienen una sola regla.
  - Las series pueden mezclarse, porque P-15 exige varias series.
- **Límites:**

  | Tipo de lote | Filas | Tamaño |
  |---|---|---|
  | En línea | 1 a 500 | Cuerpo ≤ 5 MiB (por debajo del límite síncrono de Lambda) |
  | Manifiesto | 1 a 10.000 | ≤ 256 MiB |

- **Formato del manifiesto:** JSON Lines en UTF-8, con un objeto por línea igual al cuerpo del POST individual de la familia. La posición es el número de línea, en base 1.
- **Rechazo de todo el lote antes del `202`** (400, o 422 si es regla de negocio):
  - sobre del lote inválido;
  - límites excedidos;
  - familia desconocida o con su puerta cerrada;
  - una fila que no se puede canonicalizar (forma);
  - `externalId` repetido dentro del lote;
  - manifiesto inaccesible o con un `VersionId` distinto del cargado.
- **Errores por fila después del `202`.** Se informan como estado de la fila con `errorCode`, sin códigos HTTP tardíos (§6.2):
  - política de negocio de la familia;
  - generación del XML y XSD;
  - `413` por XML mayor de 3 MiB;
  - conflictos de clave de negocio.
  - El importador aplica la misma validación que la ruta individual.
- **`payloadHash` del lote:** hash canónico de `{documentType, rows: [filas canónicas en orden]}`.
  - No incluye `uploadId`, `VersionId` ni el tipo de origen.
  - El mismo contenido con el mismo `batchExternalId`, en línea o por manifiesto, es un replay. Un contenido distinto es `409 BUSINESS_KEY_CONFLICT`.

**2. `EXT#` de las filas (T4.2, T4.8)**
- **Cuándo se reserva:** la admisión del lote reserva solo `BATCHREF#`. El `EXT#` de cada fila se escribe en la transacción que materializa `ITEM#`, porque la transacción del paso 2 no admite N claves.
- **Cómo se escribe:** directamente en `ACTIVE`. La fila nace después del `COMMITTED` del lote, así que no hay fase `RESERVED`.
- **Duplicados dentro del lote:** se rechaza todo el lote antes del `202` (respuesta 1).
- **Conflicto con otro lote o con la ruta individual**, al materializar:

  | Hash de la fila | Estado de la fila | Efecto |
  |---|---|---|
  | Mismo | `DUPLICATE` con `existingDocumentId` | Terminal. Sin documento nuevo ni número. |
  | Distinto | `REJECTED` con `errorCode = BUSINESS_KEY_CONFLICT` | Terminal |

  Los dos casos ocurren **antes de la serie**: no adjudican número.
- **Diferencia con P-08:** en P-08 el conflicto aparece **después de adjudicar** el secuencial. El documento queda con `fiscalStatus = CONFLICT` y su propio `errorCode` de numeración. Nunca se mezclan los dos casos.
- **Ruta individual:** cuando encuentra el `EXT#` de una fila, aplica §6.2 sin cambios: replay con el `documentId` de la fila, o `409`.

**3. Protección del manifiesto (T4.5, T4.6)**
- **Ubicación:** `manifests/` va en el bucket con Object Lock **sin retención por defecto**. La retención se fija en cada objeto en modo GOVERNANCE. La política del bucket niega `s3:BypassGovernanceRetention` sobre `manifests/*`, igual que en `claim/`.
- **Protocolo:**
  1. **Copia** de `staging/` a `manifests/` antes del paso 1, con `retain-until = copia + 24 h` y la etiqueta `anchored=false`.
  2. **Pasos 1 y 2** sin cambios. El anchor guarda el `VersionId`.
  3. **Antes del paso 3**, la `api` amplía la retención a `max(actual, ahora + 35 días)` y cambia la etiqueta a `anchored=true`.
     - Las dos operaciones son idempotentes.
     - Si alguna falla, no se escribe `COMMITTED` y la respuesta es `503`.
     - **No puede existir un `COMMITTED` con un manifiesto sin proteger.**
  4. **Al cerrar el lote**, el importador amplía la retención a `cierre + 90 días`. Ampliar la retención siempre está permitido.
  5. **Huérfanos:** una regla de ciclo de vida expira la versión actual con `anchored=false` a 1 día, y las versiones no actuales a 1 día. Object Lock impide borrar antes de `retain-until`.
- **Carreras:** no hay carrera con una admisión en curso.
  - El paso 3 ocurre a lo sumo a 15 minutos de la reserva; después el `reconciler` abandona la admisión.
  - Las 24 h de la copia dejan un margen amplio.
  - Un anchor que pierde o es abandonado deja su manifiesto expirar con la retención que tenga.
- **Lectura:** siempre por `VersionId`. Un marcador de borrado en la versión actual no afecta la lectura de la versión anclada.

**4. Checkpoint e `IMPORT` (T4.7, T4.8)**
- **Checkpoint:** atributo `importedThrough` en `BATCH#<batchId>/HEADER`. Indica la última posición contigua ya materializada y se avanza de forma condicional (`importedThrough = n`).
- **Unidad de trabajo:** una transacción por fila, que incluye:
  - `ITEM#` con `attribute_not_exists`;
  - `DOC#/HEADER` en `ACCEPTED`;
  - `EXT#`;
  - `INTENT#` de despacho;
  - `ADD` de `COUNTER#<shard>#ACCEPTED`;
  - `SEQ#`/`HEAD`/`DOC#` del feed.
- **Reanudación:** si `ITEM#` ya existe con el mismo `documentId`, la fila está hecha. Esto vuelve idempotente la reanudación desde un checkpoint atrasado.
- **Corte por tiempo:** el importador corta por tiempo, con un margen de al menos 120 s antes del timeout. Al cortar avanza `importedThrough` y vuelve a publicar `IMPORT` con el mismo `intentId`.
- **Fin de `IMPORT`:** `DONE` se escribe en la misma transacción que lleva `importedThrough` a N.
- **Estados terminales de fila:** `AUTHORIZED`, `NOT_AUTHORIZED`, `CONFLICT`, `REJECTED` (antes de la serie), `DUPLICATE`, más los cierres administrativos de §5 (`VOIDED`, devolución cerrada). Las filas devueltas se pueden corregir, así que no son terminales hasta que se cierran.
- **Cierre del lote:** cuando la suma de los contadores terminales es N y `importedThrough = N`. Ese día fija `closedAt` una sola vez; de esa fecha depende la retención del manifiesto.
- **Correcciones posteriores:** mueven los contadores, con `ADD -1` en el estado anterior y `+1` en el nuevo, dentro de la misma transacción de la transición. `closedAt` no cambia.

**5. `/items`, contadores y feed (T4.10, T4.11)**
- **Ruta de filas:** `GET /v1/batches/{batchId}/items?state=&limit=&cursor=`.
  - `limit` de 1 a 100.
  - Cursor opaco firmado con HMAC (lote, cliente y última posición).
  - `Query` sobre `BATCH#<batchId>`, prefijo `ITEM#`, con `ConsistentRead`. El filtro `state` se aplica en el servidor.
  - Las posiciones salen en orden y sin saltos.
- **Contadores:** `GET /v1/batches/{batchId}` suma los `COUNTER#` con lectura fuerte.
  - Durante el proceso, la suma puede ir por detrás de las transiciones concurrentes. Se documenta como `countsAreFinal = false`.
  - Con el lote cerrado, los totales son exactos y `countsAreFinal = true`.
  - No se agrega una agregación transaccional entre shards.
- **Feed:** sigue siendo por documento.
  - El lote no tiene eventos propios (hallazgo 2).
  - Cada fila entra al feed al materializarse, con su evento `ACCEPTED` y su snapshot `DOC#`. Desde ahí sigue el ciclo normal de cualquier documento.
  - La resincronización no cambia.
  - El ERP conoce el estado del lote con `GET /batches/{batchId}`.

**6. `RELEASE_TURN` y PUTs de plantilla (T4.14 a T4.16)**
- **`RELEASE_TURN`:** no se ensaya con lotes en la etapa 4.
  - Es una excepción operativa auditada sobre el turno de la serie y no depende del origen del documento.
  - Basta su regresión individual existente. Si no existe, se agrega en la etapa 5 junto con los runbooks.
  - P-14 (b) se cierra en T4.14 con la resolución por consulta.
- **PUTs de plantilla:** §13 ya los imputa por documento: cada variante de RIDE generada suma un PUT de `*.template.json`, más su réplica.
  - T4.15 informa dos bases: **13N + 2** con el catálogo inactivo y **14N + 2** con el catálogo activo y la variante autorizada.
  - En ambas suma +1 si hay manifiesto, y los reintentos y revisiones se informan aparte.
  - La plantilla de correo se fija dentro de `request.json` y no agrega PUTs.

## Propuestas de cambio de arquitectura

Ninguna que cambie el diseño. Las respuestas 2 y 5 aclaran §4.1 paso 4 y §6.1 para lotes: la activación del lote no emite un evento de feed y cada fila emite el suyo al materializarse. Conviene recoger esa frase en ARCHITECTURE_v3_4.md cuando se toque. **Decisión de Francisco.**

## Para Francisco

- **#84:** no fusionar hasta que Codex aplique los hallazgos 1 a 5 y registre este dictamen en el PR.
- **Revisiones inexistentes:** es la tercera vez que el reporte de Codex afirma una revisión de Claude que no existe (T3.8, #82 y #84). Pídele que enlace siempre `docs/reviews/<…>.md` y que no escriba "Claude aprobó" sin ese archivo.
- **Coste:** ninguna decisión agrega costo fijo. Con el catálogo de plantillas activo, el lote cuesta N PUTs más; está previsto en §13.

# Segunda revisión del plan de la etapa 4 (PR #84)

**Dictamen:** Cambios menores
**Commit revisado:** `29d0627` (incluye `f7aa8f7`, que registra sin cambios la primera parte de este dictamen)

## Verificación ejecutada

- El PR solo cambia `docs/IMPLEMENTATION_PLAN.md` y `docs/reviews/stage-4-plan.md`.
- La copia del dictamen coincide byte a byte con la del checkout principal.
- Quality está en SUCCESS.
- Contrasté la observación de Codex sobre la respuesta 6 con §7.5 y §13.1 (`origin/dev`) y con el código:
  - `delivery_journal.py`: `pin_email` escribe `email-template.json`;
  - `ride_archive.py`: `_select_renderer` escribe `*.template.json` solo si hay renderizador de plantillas.

## Hallazgos anteriores

| # | Estado | Evidencia |
|---|---|---|
| 1 | Corregido | T4.12 · Infraestructura de lotes con el entregable y las pruebas pedidas. 4c se renumera de T4.13 a T4.17. |
| 2 | Corregido | T4.3 activa sin evento de feed y prueba que `lastSeq` no cambia. T4.11 deja el feed solo por documento. |
| 3 | Corregido | T4.8 escribe `EXT#` en `ACTIVE` dentro de la transacción de la fila, con `DUPLICATE`, `REJECTED BUSINESS_KEY_CONFLICT` y la prueba de doble ruta. |
| 4 | Corregido | P-14 aparece en la frase del cierre de la etapa 3. |
| 5 | Corregido | Las preguntas se sustituyeron por el enlace al dictamen. Las decisiones 1 a 6 están copiadas en T4.1, T4.2, T4.5–T4.8, T4.10, T4.11, T4.15 y T4.16 sin reinterpretarlas. |

## Hallazgo nuevo

| # | Severidad | Ubicación | Problema | Corrección exacta | Cómo se verifica |
|---|---|---|---|---|---|
| 6 | Menor | Respuesta 6 de este dictamen y T4.16 | **Error del revisor**, señalado por Codex. La respuesta 6 decía que la plantilla de correo se fija dentro de `request.json` sin PUT adicional. Es falso: §7.5 y §13.1 definen `deliveries/…/email-template.json`, un PUT por solicitud cuando opera el catálogo de correo, y `DeliveryJournal.pin_email` lo escribe. Además, el pin del RIDE depende del catálogo de RIDE y no del de correo. | En T4.16, sustituir las bases por la tabla de la **respuesta 6 corregida** (abajo) y citar esta sección. | Lectura, y en T4.16 una prueba por configuración que cuente los PUT de origen. |

## Respuesta 6 corregida (sustituye a la anterior)

- **`RELEASE_TURN`:** sin cambios respecto a la respuesta original.
- **Escrituras S3 en origen por lote de N filas,** con una variante de RIDE autorizada y una solicitud de entrega por documento:

  | Configuración | PUT en origen |
  |---|---|
  | Sin catálogo de RIDE ni de correo | **13N + 2** |
  | Catálogo de RIDE activo: `*.template.json` por variante, incluida la selección base `{}` | **14N + 2** |
  | Catálogos de RIDE y de correo activos: además `email-template.json` por solicitud | **15N + 2** |

- En todas las configuraciones se suma **+1** si el lote llega por manifiesto.
- Las réplicas de los pins se informan aparte, como en §13.2.
- Reintentos, revisiones, segundas variantes y reenvíos van como partidas separadas.
- Un pin se reutiliza al recuperar el PDF o al repetir la solicitud, así que no vuelve a contar.

## Para Francisco

- **#84:** se puede fusionar cuando Codex aplique el hallazgo 6 en T4.16 y registre esta segunda revisión en el PR, con Quality en verde.
- **Implementación:** después del merge, la etapa 4 empieza por T4.1.

## Verificación del hallazgo 6 (`9f557fc`)

**Dictamen final:** Aprobado.

- T4.16 enlaza la respuesta 6 corregida.
- La tabla de 13N + 2, 14N + 2 y 15N + 2 está fuera de la tabla de tareas, en su propia subsección, con +1 por manifiesto y las partidas separadas.
- La prueba cuenta los PUT de origen por configuración y comprueba que el pin se reutiliza.
- La copia de la segunda revisión (`0cf8f37`) coincide byte a byte con la del checkout principal.
- Quality está en SUCCESS.
- Esta sección se registra en el primer commit de T4.1.
