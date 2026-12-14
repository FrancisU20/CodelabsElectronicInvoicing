# Revisión issue #38 · Demora del despacho en dev

**Dictamen:** Cambios requeridos (se encontró un defecto y la evidencia queda incompleta)
**Commit revisado:** `8f9e4cc` (PR #55, solo documentación)

El reporte es veraz y no expone datos sensibles. Puede fusionarse como evidencia. Su conclusión sobre D2 se queda corta: los tiempos que registra, leídos contra el código, muestran un defecto.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 1 | Mayor | `src/invoicing/application/dispatch/dispatch_invoice.py:138-140` y `src/invoicing/composition/intent_batch.py:57-61` | La arquitectura (§540) dice: "Ante falta de cupo, el mismo intento espera 1–2 s con jitter". `_retry` calcula ese `retry_at`, pero `OutboxPublisher._defer_effect` solo lo guarda en `DUE_TIME`. El consumidor borra el mensaje de SQS porque cambió la versión del intento, y nada vuelve a publicarlo hasta la siguiente pasada del reconciliador (`rate(1 minute)`, `infra/stage2_stack.py:227`). La espera real llega a 60 s, y durante ella el documento retiene el turno de su serie (§432). En D2, la ejecución de 159 ms (00:06:43.327–43.486) registró la solicitud y se difirió. La siguiente (00:07:32.360) envió, 49 s después, y coincide con la pasada del reconciliador un minuto después de la anterior. | Cuando un efecto de outbox se difiere con un `retry_at` de 900 s o menos, `after_commit` debe volver a publicar el mismo intento con `DelaySeconds = ceil((retry_at − now) / 1 s)`. Debe usar el protocolo de redrive existente de `OutboxPublisher._publish`: lease, `PUBLISHING`, `publishCount + 1` y condición de versión. Extiende `_publication` para que calcule el retraso desde `due_at` en cualquier operación fiscal, como ya hace con la autorización; no crees un publicador paralelo. El reconciliador sigue como respaldo. La publicación inicial (no diferida) no cambia su latencia. | `test_slot_deferral_is_redriven_after_its_retry_delay_without_the_reconciler`. El limitador niega el slot una vez. `worker.process` devuelve `RETRY` y la cola falsa registra el mismo intento con un retraso de 1 a 2 s. Sin invocar el reconciliador, al avanzar el reloj ese retraso y procesar el mensaje, el envío ocurre y hay una sola recepción. La mutación que quita la republicación debe hacer fallar la prueba. |
| 2 | Mayor | Consumidores de `composition/intent_batch.py` y `DispatchInvoice._retry` | Sin `messageId`, `intentId` ni motivo del diferimiento en los logs no se puede atribuir una ejecución a un mensaje. Por eso #38 no pudo cerrarse con evidencia. | Registrar un log estructurado por mensaje procesado con `messageId`, la huella del `intentId`, `operation`, `ApproximateReceiveCount` y el resultado (`APPLIED`, `RETRY`, `IGNORED` o `ALREADY_DONE`). Registrar también un log por diferimiento con su motivo (`context`, `register`, `attempt`, `slot` o `not_before`) y el retraso. No registrar datos del comprobante, el emisor en claro ni el RUC. | Una prueba por cada log que verifique sus campos y la ausencia de datos sensibles, extendiendo las pruebas existentes de `intent_batch` y de despacho. |

## Lecturas adicionales antes de corregir (solo lectura en dev)

1. `SoapLimiterSaturated` del minuto 00:06 del 14/12. Si vale 0, la negación vino de la transacción de `acquire` y no de la falta de cupo, y hay que decir cuál condición falló.
2. Las líneas START del reconciliador entre 00:06:00 y 00:07:40, para confirmar la pasada de ~00:07:32.
3. `publishCount` del intento de despacho de `a3229ad8dea5`. Si vale 2, confirma el redrive por el reconciliador.
4. Los ítems de slots del limitador en dev (`holder`, `leaseUntil`), para descartar leases huérfanos.

## Respuestas sobre D1

- El mensaje de la DLQ es un fallo de configuración aislado del 12/12 a las 16:36, anterior a la ventana de #38. Esa ventana registró 33 invocaciones por minuto, sin errores. D1 no causa #38.
- **Riesgo operativo:** mientras el mensaje siga en la DLQ, `ReconcilerFailures` permanece en `ALARM` y no avisará de una falla nueva. La evidencia ya quedó en `docs/reports/issue-38.md`. Para que la alarma vuelva a `OK`, Francisco debe autorizar el borrado de ese único mensaje.
- **Decidido por Francisco (14/12/2026):** se borra ese mensaje sin reprocesarlo. Era una pasada programada del reconciliador, y las pasadas de cada minuto ya la reemplazaron. Antes de borrarlo se confirma que es el mismo mensaje: `SentTimestamp` 12/12/2026 16:39:23.229, `RetriesExhausted` y `Suppression requires a 256-bit matching key`. No se purga la cola. La alarma debe volver a `OK`.

## Criterio de cierre de #38

La causa del caso histórico no puede reconstruirse con los logs de entonces. #38 se cierra con cuatro condiciones:
- el mecanismo reproducido (hallazgo 1) corregido y probado;
- la observabilidad del hallazgo 2;
- una corrida en dev en la que un diferimiento por slot se reenvía en 1–2 s y el documento pasa de `SIGNED` a `AUTHORIZED` sin intervención, con una sola recepción;
- el replay que conserva la admisión, el secuencial y la evidencia fiscal.

## Para Francisco

- #55 puede fusionarse como evidencia.
- La corrección va en un PR nuevo con `Closes #38` y se despliega en dev junto con #56.
- Antes de ese despliegue conviene autorizar el borrado del mensaje de la DLQ del reconciliador.

## Segunda revisión · PR #57 y evidencia de #55

| PR | Commit revisado | Dictamen |
|---|---|---|
| #55 (evidencia) | `58f3461` | Aprobado |
| #57 (corrección) | `7de514e` | Aprobado |

### Verificación ejecutada

- Árbol aislado con `git archive` y entorno sincronizado con `uv.lock`: Ruff OK, formato de 617 archivos, mypy OK sobre 528 archivos y 763 pruebas aprobadas (26 deseleccionadas).
- Quality pasó sobre `7de514e`.
- Mutación repetida: sin la republicación en `_defer_effect`, fallan la prueba nueva, las de la cola de autorización y las de espera de turno del feed.
- `git merge-tree` combina #56 y #57 sobre dev sin conflictos, y #55 tampoco choca con #57.

### Hallazgos

- **1:** `_defer_effect` republica en `after_commit` con el protocolo de `_publish`: condición de versión, `PUBLISHING`, `publishCount + 1`, y un lease y un plazo de publicación desplazados por el retraso.
  - `_publication` calcula el retraso desde `due_at` solo cuando el intento ya está `PUBLISHED`, así que la publicación inicial sigue sin retraso.
  - El redrive del reconciliador sale con retraso 0. Un retraso mayor de 900 s no publica y queda el reconciliador como respaldo.
  - El mensaje original se confirma porque cambió la versión del intento, así que no hay duplicados.
  - Si la republicación falla después del commit, el consumidor devuelve el mensaje y el reconciliador lo recupera en el siguiente minuto.
  - Los diferimientos por turno usan `ORDER_HOLD_MAX` (60 s) y no generan ciclos rápidos. Solo el slot y la consulta de autorización por slot usan 1–2 s, como dice §540.
  - Cada worker recibe `sqs:SendMessage` solo sobre su propia cola, y el carril masivo republica en su cola. Cerrado.
- **2:** el consumidor registra `messageId`, la huella del `intentId`, `operation`, `ApproximateReceiveCount` y el resultado. `DispatchInvoice` registra el motivo y el retraso de cada diferimiento. Las pruebas verifican que no aparecen el emisor, la clave de acceso, el documento ni el RUC. Cerrado.

### Lecturas de dev

- `publishCount=2`, y la segunda publicación coincide con la pasada del reconciliador. Eso confirma el mecanismo del hallazgo 1.
- `SoapLimiterSaturated` no tuvo muestras y los slots estaban libres. Por eso la negación vino de la transacción de `SoapLimiter.acquire` (circuito abierto, token de tasa o guardas de recepción) o de otra rama de `prepare`. La prueba nueva reproduce justo ese camino con el circuito abierto.
- DLQ: se borró solo el mensaje autorizado (`6d18b6e2824e`). La cola quedó en 0, `ReconcilerFailures` volvió a `OK` y el reconciliador siguió sin errores.

### Seguimientos (no bloquean)

- `SoapLimiter.acquire` devuelve `None` sin ninguna señal cuando falla su transacción, y el log de despacho lo reporta como `slot`. Conviene una métrica `SoapLimiterConflict` para distinguir conflicto de saturación. Si la verificación en dev muestra un diferimiento `slot` sin `SoapLimiterSaturated`, se abre como issue.
- El redrive del reconciliador publica las intenciones fiscales en la cola interactiva, también las del carril masivo. Esto ya existía antes de este PR. Hay que revisarlo con el importador de lotes de la etapa 4.

### Para Francisco

- Fusiona #55, #56 y #57 en ese orden. No hay conflictos.
- El cierre de #38 y #54 queda pendiente del despliegue en dev y de su verificación.

## Tercera revisión · despliegue en dev (PR #58)

**Dictamen sobre #58:** Aprobado como evidencia. **Commit revisado:** `d1e6ff4`. Solo añade `docs/reports/dev-deploy-38-54.md`.

**Dictamen sobre el código desplegado (`ff97a63`):** Cambios requeridos, en un issue nuevo. #38 puede cerrarse.

### Qué explica la evidencia

La corrida en dev deja ver dos defectos que las pruebas no cubrían. Ninguno lo introdujo #57.

**A · Todo documento se difiere a sí mismo al registrar el intento.**
- `DispatchInvoice.prepare` lee el reloj en la línea 68, antes de `_register`.
- `_register` vuelve a leer el reloj y guarda `notBefore` con ese segundo instante (`dispatch_state.py:98-109`).
- La línea 94 compara `state.not_before > now_ms` con la lectura vieja. En AWS pasan milisegundos entre las dos lecturas, así que la condición se cumple siempre.
- Las pruebas usan un reloj congelado y nunca lo ven.
- Resultado: cada documento en `SIGNED` registra el intento, se difiere con `reason=not_before` y `delayMs=0`, y necesita una segunda publicación y una segunda invocación.
- **Esto también explica D2.** Antes de #57, ese diferimiento esperaba la pasada del reconciliador: los 49 s de D2, con slots libres y sin `SoapLimiterSaturated`. #57 lo redujo a una republicación inmediata, pero el viaje sobra.

**B · Un mensaje que llega antes de que el publicador confirme se descarta.**
- `OutboxPublisher._publish` escribe `CLAIMED`, envía a SQS y después confirma `PUBLISHED` en `_finalize_publication`.
- Con `BATCH_WINDOW_SECONDS = 0` y un worker caliente, el mensaje puede llegar antes de esa confirmación.
- En ese caso, `apply_effect` devuelve `RETRY` sin llamar a `prepare` (`outbox_publisher.py:104-105`), así que no hay log `dispatch_deferred`.
- El consumidor relee y ve que la versión cambió (`intent_batch.py:86-90`). Ese cambio es la confirmación del mismo envío, no una publicación nueva.
- El consumidor confirma y borra el mensaje. El intento queda `PUBLISHED` sin mensaje en vuelo hasta que vence `PUBLICATION_SECONDS = 360`.
- La factura normal de #58 coincide al milisegundo:
  - el plazo de respaldo es 01:01:53.932, exactamente 360 s después de la confirmación (00:55:53.932);
  - el `RETRY` fue 22 ms después (00:55:53.954), sin `dispatch_deferred`;
  - hubo tres publicaciones: la inicial, la del reconciliador y la del diferimiento A;
  - el resultado fueron unos 7 minutos de espera.
- La prueba `test_outbox_returns_retry_when_delivery_precedes_publish_confirmation` documenta este camino, pero solo verifica que el reconciliador lo recupere a los 360 s.
- `apply_effect` es común a todas las operaciones, así que también afecta a la consulta de autorización y a la entrega de correo, que siempre publica sin retraso.
- A y B se combinan: A añade a cada documento una segunda publicación sin retraso, y con ella una segunda oportunidad de caer en B.

### Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 3 | Mayor | `src/invoicing/application/dispatch/dispatch_invoice.py:68,91,94` | Cada documento en `SIGNED` se difiere a sí mismo después de registrar el intento (A). Cuesta una publicación y una invocación extra por documento, fuera del modelo de costo de §13, y duplica la exposición a B. | Eliminar `now = self._clock.now()` de la línea 68. En la línea 91, usar `now_ms = epoch_ms(self._clock.now())`, leído después de `_register`. No cambiar nada más de `prepare`. | En `tests/acceptance/test_soap_dispatch.py`: `test_signed_document_is_sent_in_the_same_pass_that_registers_the_attempt`. Usar un reloj que avance 1 ms en cada lectura (extender `MemoryClock` con un avance opcional por lectura si no existe; no crear un reloj paralelo). La primera llamada al worker envía, el receptor recibe una sola vez, el resultado es `APPLIED`, `publishCount` sigue en 1 y no hay log `dispatch_deferred`. Si se restaura la lectura de la línea 68, la prueba debe fallar. |
| 4 | Mayor | `src/invoicing/application/outbox/outbox_publisher.py:104-105` y `src/invoicing/composition/intent_batch.py:85-90` | Un mensaje que llega antes de la confirmación de su publicación se confirma y se borra. El intento espera 360 s al reconciliador (B). Afecta a todas las operaciones de outbox. | (1) Añadir `PUBLICATION_PENDING` a `OutboxEffectOutcome`. (2) En `apply_effect`, devolverlo en lugar de `RETRY` cuando `intent.state == CLAIMED` o `_publish_lease_is_open(intent)`. (3) En `intent_batch._apply`, ante `PUBLICATION_PENDING`, releer con lectura fuerte. Si el intento ya está `PUBLISHED` y sin `PUBLISHING`, procesarlo una sola vez más en la misma invocación, aplicando la regla actual al nuevo resultado. Si sigue en publicación, no confirmar el mensaje: SQS lo devuelve y el reconciliador queda como respaldo. (4) Incrementar la métrica `IntentPublicationPending` cada vez que se recibe ese resultado. Sin bucles, sin esperas y sin un segundo reprocesamiento. (5) Adaptar mecánicamente la aserción `RETRY` de la prueba existente al nuevo valor, sin cambiar nada más de ella. | En `tests/unit/composition/test_intent_batch.py`: `test_consume_reprocesses_a_message_delivered_before_publication_was_confirmed`, parametrizada. **[confirmed]:** la primera llamada devuelve `PUBLICATION_PENDING` y guarda el intento `PUBLISHED` con una versión nueva; la segunda devuelve `APPLIED`. Se esperan `batchItemFailures` vacío, dos llamadas y un solo log `intent_processed` con `result=APPLIED`. **[pending]:** el intento sigue `CLAIMED`. Se esperan el mensaje en `batchItemFailures`, una sola llamada y la métrica incrementada. Si se quita el reprocesamiento, el caso [confirmed] debe fallar. |

### Criterio de cierre de #38, revisado

- El tercer criterio pedía un diferimiento por `slot` en dev. La evidencia muestra que D2 era un diferimiento `not_before` (hallazgo 3), no un slot.
- El redrive es el mismo para cualquier motivo, porque `_defer_effect` no distingue el motivo. Quedó demostrado en dev con `not_before`: republicación, una sola recepción, `AUTHORIZED` sin intervención y replay íntegro.
- El retraso de 1–2 s del slot ya está probado en código, y la prueba falla si se quita la republicación.
- Doy por cumplido el tercer criterio así. Forzar la saturación de slots en dev exigiría cambiar la configuración y no añade información.
- **#38 puede cerrarse.** Los hallazgos 3 y 4 van a un issue nuevo, que bloquea la aceptación de la etapa 3 en dev: una factura normal no puede tardar 7 minutos.

### Pregunta abierta para la evidencia del issue nuevo

En el segundo control, el circuito estaba abierto de 01:05:02.399 a 01:05:04.049. La invocación que terminó en `APPLIED` empezó 114 ms después del diferimiento, dentro de esa ventana. Aun así, `publishCount=2` descarta un diferimiento por slot.

Hay que explicar esa secuencia en dev, en solo lectura:
- la clave y el valor `openUntil` que se escribieron, y su unidad;
- la hora de `acquire` y del envío en esa invocación.

Si el `BREAKER` que se escribió no bloquea `acquire`, la suspensión R1 tampoco bloquearía en dev, y eso es otro defecto.

### Para Francisco

- Fusiona #58 como evidencia.
- #38 y #54 pueden cerrarse. Sus correcciones están en `dev` y verificadas.
- Hay que abrir un issue nuevo para los hallazgos 3 y 4, con su PR y un nuevo despliegue en dev. La aceptación de la etapa 3 espera ese despliegue.

## Nota posterior

Los hallazgos 3 y 4 de la tercera revisión se resolvieron en #59 (PRs #60, #62 y #63) y se verificaron en dev en el PR #64. Ver `docs/reviews/issue-59.md`.
