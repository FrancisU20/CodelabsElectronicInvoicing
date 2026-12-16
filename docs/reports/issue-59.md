# Issue #59 · Registro de despacho y entrega temprana

El cambio de reloj permite registrar y enviar en la misma ejecución. El consumidor distingue ahora una publicación sin confirmar de un reintento de negocio y conserva el mensaje si la publicación sigue en curso.

## Hallazgos 3 y 4

- **Registro.** `DispatchInvoice.prepare` calcula `now_ms` después de `_register`. `MemoryClock` admite avance opcional por lectura. Con 1 ms de avance, la prueba confirma que la primera ejecución devuelve `APPLIED`, el receptor se invoca una sola vez, `publishCount` sigue en 1 y no se emite `dispatch_deferred`.
- **Entrega temprana.** `OutboxPublisher.apply_effect` devuelve `PUBLICATION_PENDING` si ve `CLAIMED` o un lease de publicación abierto. El consumidor cuenta cada resultado de este tipo en `IntentPublicationPending` y relee con lectura fuerte. Si encuentra la misma revisión y emisor en `PUBLISHED` y sin `PUBLISHING`, procesa una sola vez más en la misma invocación y aplica la regla de confirmación al nuevo resultado. Si sigue pendiente, SQS conserva el mensaje para reentrega. La operación mantiene un único log de resultado por mensaje.
- Se actualizó mecánicamente el resultado esperado en la prueba indicada por el dictamen y en `test_local_effect_can_complete_after_failed_republication_lease_expires`. Esta segunda prueba ejerce el mismo contrato con el lease de republicación abierto y sigue verificando que el efecto se aplica después de su vencimiento. Solo cambió el enum esperado en ambas pruebas.

La revisión extrajo la relectura fuerte a `_confirmed_publication`, que acepta un intento `PUBLISHED` del mismo emisor y delega la detección del lease abierto a `apply_effect`.

## Mutaciones

La copia aislada se ejecutó con `PYTHONPATH=<árbol mutado>/src:<árbol mutado>` y `PYTHONDONTWRITEBYTECODE=1`. Se confirmó que ambos módulos se importaron de la copia y que no se produjo `__pycache__`. Pasaron los tres casos sin cambios y los tres casos de una mutación neutra ejecutada antes de las dos mutaciones de regresión.

| Mutación independiente | Prueba que falló | Evidencia |
|---|---|---|
| Restaurar la lectura previa a `_register` | `test_signed_document_is_sent_in_the_same_pass_that_registers_the_attempt` | Devolvió `RETRY` en vez de `APPLIED` y emitió `reason=not_before`, `delayMs=0`. Salida 1. |
| Quitar el reprocesamiento tras confirmar | `test_consume_reprocesses_a_message_delivered_before_publication_was_confirmed[confirmed]` | El mensaje quedó en `batchItemFailures`. Salida 1. |

## Pregunta de #58 · Segundo control del circuito

Se confirmó por STS la cuenta de dev terminada en **8156** y se hicieron solo lecturas en `us-east-1`. La escritura registrada para el segundo control usó `PK=SOAP_LIMIT#CERTIFICATION#validarComprobante`, `SK=BREAKER` y `openUntil=1797228304049` **milisegundos desde el epoch**. Una lectura fuerte del mismo ítem aún devolvía ese valor. El permiso de recepción usa esa partición y `SoapLimiter.acquire` condiciona la transacción a que `openUntil` esté ausente o sea menor que `now + 1`, también expresado en milisegundos. Referencias de la revisión desplegada: `ff97a63:src/invoicing/application/dispatch/dispatch_permit.py` y `ff97a63:src/invoicing/application/dispatch/soap_limiter.py:55,69,102,152,219`.

| Evento del 14/12/2026 | Hora de Ecuador | Método |
|---|---|---|
| Apertura del circuito | 01:05:02.399 | Evidencia del control original. |
| START de la invocación que luego registró `APPLIED` | 01:05:03.109 | CloudWatch Logs, correlación en el mismo stream. |
| Vencimiento de `openUntil` | 01:05:04.049 | Conversión del valor a la zona de Ecuador. |
| Reloj de `SoapLimiter.acquire` | **01:05:04.337** | Lectura fuerte de `sendLeaseUntil=1797228394337` menos los 90 s de `SEND_LEASE` de esa revisión. |
| Ingreso observable de la solicitud SOAP | **01:05:05.164** | Único START del simulador entre `acquire` y el registro de recepción. El instante exacto de salida de `client.post` no está registrado. Queda acotado entre `acquire` y ese START. |
| Registro de la recepción | 01:05:08.099 | Tiempo del identificador del registro `validarComprobante` en el simulador. |
| Resultado `APPLIED` | 01:05:08.291 | `intent_processed` en CloudWatch Logs. |

**Conclusión.** La clave y la unidad eran las del breaker que consulta `acquire`. La invocación empezó durante la apertura, pero `acquire` leyó el reloj **288 ms después del vencimiento**, por lo que la escritura ya permitía adquirir. El control no aporta evidencia de que la suspensión R1 falle.

## Verificación local

Ruff y formato sobre 620 archivos, mypy con `--strict src infra simulators tests` sobre 528 fuentes, pytest sin integración con **770 pruebas aprobadas y 26 deseleccionadas**, y `fab guard --target origin/dev`. La corrección no se desplegó. La verificación de su comportamiento en dev requiere un despliegue posterior autorizado.

## Hallazgo 5 · Visibilidad de la primera entrega pendiente

La segunda factura del PR #61 se autorizó tras unos 380 s. Su primer mensaje de despacho quedó en `PUBLICATION_PENDING` y SQS reentregó ese mismo mensaje después de la ventana de visibilidad de 360 s.

`intent_batch.consume` recibe `MessageVisibility`. SOAP y correo inyectan `SqsMessageVisibility` con el cliente SQS de su `Runtime`. Si el resultado final es `PUBLICATION_PENDING` en la primera recepción, el consumidor acorta la visibilidad de ese mensaje a 1 o 2 s a partir de `eventSourceARN` y `receiptHandle`, mantiene el mensaje en `batchItemFailures` y registra `visibilityDelayS` en `intent_processed`. Las recepciones siguientes conservan la ventana de la cola. Si la llamada falla, el manejo de excepciones existente devuelve el fallo del ítem y registra `IntentConsumerFailure`. El reconciliador sigue como respaldo.

La síntesis local con `infra/targets.example.json` y `cdk synth --quiet --no-lookups --no-notices` confirmó que `issue-interactive`, `issue-bulk`, `authorization-poller` y `delivery-worker` ya tienen `sqs:ChangeMessageVisibility` limitado a su propia cola. Se comprobaron las tres plantillas Stage 2 (dev, certificación y producción) con cuentas de ejemplo. Los recursos IAM y las asociaciones Lambda–SQS coinciden con la síntesis base de `0d6d254`.

### Pruebas y mutación

`test_consume_shortens_visibility_of_a_first_pending_delivery` verifica ambos casos de recepción y el campo de log. `test_sqs_message_visibility_uses_the_event_source_queue_url` verifica la URL y los parámetros entregados al cliente falso.

Se confirmó la importación de `intent_batch` desde la copia aislada, con `PYTHONPATH=<árbol mutado>/src:<árbol mutado>` y `PYTHONDONTWRITEBYTECODE=1`. El árbol se mantuvo sin `__pycache__`.

| Variante | `[first]` | `[repeated]` |
| --- | --- | --- |
| Base | Pasó | Pasó |
| Control neutro (`int(seconds)` en el retorno) | Pasó | Pasó |
| Retirar solo la llamada a `postpone` | Falló porque esperaba una llamada y recibió cero | Pasó |

### Verificación local del hallazgo 5

- `ruff check .` y `ruff format --check .` pasaron. 625 archivos con el formato esperado.
- `mypy --strict src infra simulators tests` pasó en 530 archivos.
- `python -m pytest -m "not integration" -q` pasó con 773 pruebas y 26 deseleccionadas.
- `fab guard --target origin/dev` y el escaneo de secretos del diff staged pasaron.

La aceptación de #59 queda pendiente de la verificación en dev. Se requieren tres facturas con los workers calientes, un replay y la correlación de `visibilityDelayS` con la segunda recepción de los mensajes cuya publicación siga pendiente en el primer consumo.

**Hallazgo 6.** Las factorías cacheadas `_dispatch`, `_poller` y `_delivery` construyen el adaptador de visibilidad junto al worker. Cada handler reutiliza ese adaptador y su cliente SQS en las invocaciones siguientes.
