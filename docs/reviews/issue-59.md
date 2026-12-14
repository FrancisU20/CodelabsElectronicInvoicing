# Revisión #59 · Registro de despacho y entrega temprana (PR #60)

**Dictamen:** Cambios menores
**Commit revisado:** `108284e`

## Verificación ejecutada

- La revisión se hizo en un árbol aislado con `git archive`, sobre un entorno sincronizado con `uv.lock`.
  - Ruff: OK. Formato: 621 archivos.
  - mypy estricto: OK, 528 fuentes.
  - pytest sin integración: 770 aprobadas y 26 deseleccionadas.
- La base del PR es `ff97a63`, la cabeza actual de `dev`, así que no hay conflictos.
- Mutaciones en el árbol copiado (`PYTHONPATH` a la copia y sin `__pycache__`). El control neutro pasó.

| Mutación | Resultado |
|---|---|
| Restaurar la lectura del reloj anterior a `_register` | Falla `test_signed_document_is_sent_in_the_same_pass_that_registers_the_attempt` |
| Quitar el reprocesamiento | Falla `[confirmed]` |
| `apply_effect` devuelve `RETRY` en lugar de `PUBLICATION_PENDING` | Fallan las dos pruebas de `test_outbox_reconciliation.py` adaptadas |
| Quitar la guarda `confirmed.revision != intent.revision` | Sobrevive |
| Quitar la guarda `confirmed.publishing` | Sobrevive |

## Lo que queda resuelto

- **Hallazgo 3:** `now_ms` se lee después de `_register`, y el cambio es solo ese. Un documento en `SIGNED` se registra y se envía en la misma ejecución, con `publishCount=1`. `MemoryClock` se extendió con un avance opcional por lectura y su valor por defecto es 0, así que las pruebas existentes no cambian. Cerrado.
- **Hallazgo 4:**
  - `apply_effect` separa la publicación en curso (`CLAIMED` o lease abierto) del reintento de negocio (`PENDING`). No llama a `prepare`, así que el primer intento no produce efectos.
  - El consumidor reprocesa una sola vez, solo si la relectura muestra `PUBLISHED`. Si sigue en curso, no confirma el mensaje: SQS lo reentrega y el reconciliador queda como respaldo, igual que antes con `CLAIMED`.
  - Hay un solo log `intent_processed` por mensaje, y la métrica `IntentPublicationPending` se incrementa.
  - La segunda aserción adaptada en `test_local_effect_can_complete_after_failed_republication_lease_expires` es mecánica (solo cambia el enum) y se declaró.
  - Cerrado en lo funcional.
- **Pregunta del segundo control de #58:** la clave y la unidad de `openUntil` eran las que consulta `acquire`, y `acquire` leyó el reloj 288 ms después del vencimiento. No hay indicio de que R1 falle. Cerrada.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 1 | Menor | `src/invoicing/composition/intent_batch.py:69-106` | `_apply` pasa de 30 líneas (unas 32 de cuerpo) y el PR no lo justifica. | Extraer la relectura y sus condiciones a `_confirmed_publication(runtime: Runtime, key: StateKey, intent: OutboxIntent) -> OutboxIntent | None`. Debe devolver el intento releído solo si está `PUBLISHED` y su emisor coincide con `intent.message.issuer_id`; si no, `None`. En `_apply`: si `_confirmed_publication` devuelve `None`, retornar `(outcome, False)`; si no, `intent = confirmed` y procesar de nuevo. | Las pruebas existentes de `test_intent_batch.py` sin cambios. |
| 2 | Menor | `src/invoicing/composition/intent_batch.py:93,95` | Las guardas `confirmed.publishing` y `confirmed.revision != intent.revision` no cambian ningún resultado: al quitarlas, todas las pruebas siguen pasando. Con un lease abierto, `apply_effect` ya devuelve `PUBLICATION_PENDING` y el mensaje no se confirma. Una revisión nueva se procesaría igual que en cualquier entrega normal, porque el mensaje no lleva revisión. | Eliminar ambas condiciones al hacer la extracción del hallazgo 1. | Las mismas pruebas, sin cambios. |

## Para Francisco

- Después de la corrección menor solo verifico estos dos puntos. Luego el PR puede fusionarse en `dev` y desplegarse.
- En dev hay que comprobar que una factura normal pase de `SIGNED` a `AUTHORIZED` en segundos, con `publishCount=1` y sin `dispatch_deferred`. También hay que vigilar `IntentPublicationPending`: alguna muestra aislada es normal; muchas indicarían que la confirmación tarda más que la entrega.

## Segunda revisión · `0a3157e`

**Dictamen:** Aprobado

- Solo cambian `intent_batch.py` y una línea del reporte. Las pruebas no cambiaron.
- **Hallazgo 1:** `_confirmed_publication` hace la relectura fuerte y devuelve el intento solo si está `PUBLISHED` y es del mismo emisor. El cuerpo de `_apply` quedó en 25 líneas. Cerrado.
- **Hallazgo 2:** las dos guardas redundantes ya no están. Cerrado.
- Verificación en un árbol aislado: Ruff OK, formato de 621 archivos, mypy estricto OK sobre 528 fuentes y 770 pruebas aprobadas.
- La mutación que quita el reprocesamiento sigue haciendo fallar `[confirmed]`.

### Para Francisco

- Fusiona #58 (evidencia) y #60 en `dev`.
- Después despliega en dev para verificar #59. #59 se cierra con esa verificación.

## Tercera revisión · despliegue en dev (PR #61)

**Dictamen sobre #61:** Aprobado como evidencia (`12ae19e`, solo `docs/reports/dev-deploy-59.md`).

**Dictamen sobre #59:** Cambios requeridos. #59 sigue abierto.

### Qué muestra la evidencia

- **Factura 1 (23 s):** la primera después del despliegue. Las etapas están separadas entre 4 y 6 s, el patrón de un arranque en frío de cada Lambda con código nuevo. Hubo una publicación, ningún diferimiento y una recepción. El hallazgo 3 queda confirmado en dev.
- **Factura 2 (380 s):** con los workers calientes, las etapas se separan entre 0,6 y 0,7 s.
  - El mensaje de despacho llegó y registró `PUBLICATION_PENDING` a las 08:07:18.200.
  - El publicador había leído el reloj para confirmar a las 08:07:18.166. Su plazo de respaldo, 08:13:18.166, es exactamente 360 s después.
  - El consumidor hizo sus lecturas, la primera y la relectura, antes de que esa confirmación se guardara. El reprocesamiento no ocurrió, y el mensaje volvió a la cola con la visibilidad por defecto de la cola, 360 s.
  - La entrega de correo de la misma factura sí se recuperó con el reprocesamiento: hay dos muestras de `IntentPublicationPending` y una terminó en `APPLIED`.
- **Conclusión:** el reprocesamiento inmediato depende de que la confirmación llegue antes que la relectura, y con workers calientes eso no está garantizado. El hallazgo 4 quedó corregido solo en parte. Yo había aceptado ese caso como residual raro, y la evidencia muestra que no lo es.

### Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 5 | Mayor | `src/invoicing/composition/intent_batch.py` (`_record` y `_apply`) | Un mensaje que sigue en `PUBLICATION_PENDING` después de la relectura vuelve con la visibilidad por defecto de la cola (360 s en `issue-interactive`). La factura queda detenida 6 minutos. §540 dice que la espera debe ser de 1 a 2 s. | (1) Puerto `MessageVisibility` en `src/invoicing/ports/messaging/message_visibility.py`, con `postpone(source: str, receipt_handle: str, seconds: int) -> None`. (2) Adaptador `SqsMessageVisibility` en `src/invoicing/adapters/sqs/`. Extiende el protocolo `SqsClient` con `change_message_visibility(*, QueueUrl: str, ReceiptHandle: str, VisibilityTimeout: int)`. Convierte `eventSourceARN` (`arn:aws:sqs:<región>:<cuenta>:<nombre>`) a `https://sqs.<región>.amazonaws.com/<cuenta>/<nombre>`. (3) `consume` recibe el puerto como parámetro con nombre `visibility`. Los dos llamadores (`composition/soap.py:150` y `composition/mail.py:193`) le pasan el adaptador construido con el cliente SQS del runtime, y sus pruebas se adaptan de forma mecánica. (4) En `_record`: si el resultado final es `PUBLICATION_PENDING` y `ApproximateReceiveCount == 1`, llamar `visibility.postpone(eventSourceARN, receiptHandle, 1 + randbelow(2))` antes de devolver el fallo del ítem. Con más recepciones no se cambia la visibilidad: un publicador caído se recupera por el reconciliador (claim de 30 s), sin acercarse a `MAX_RECEIVES=5`. Si `postpone` lanza una excepción, la maneja el `except` actual: queda registrada como `IntentConsumerFailure` y el mensaje conserva la visibilidad por defecto. (5) Agregar `"visibilityDelayS"` al log `intent_processed` cuando se pospone. (6) No hace falta cambiar IAM: `SqsEventSource` ya concede `sqs:ChangeMessageVisibility` sobre la propia cola (`grantConsumeMessages` de aws-cdk-lib 2.278.0). El `cdk diff` no debe mostrar cambios de permisos. | En `tests/unit/composition/test_intent_batch.py`: `test_consume_shortens_visibility_of_a_first_pending_delivery`, parametrizada por `ApproximateReceiveCount`. **[first]** con 1: un solo `postpone`, con el ARN y el handle del registro y 1 o 2 s; el mensaje queda en `batchItemFailures`. **[repeated]** con 2: ningún `postpone`, y el mensaje sigue en `batchItemFailures`. Si se quita la llamada, [first] debe fallar. En `tests/unit/adapters/`: una prueba de `SqsMessageVisibility` con un cliente falso, que verifique la URL derivada del ARN y los argumentos. |

### Alternativa descartada

Otra opción era quitar la ventana de carrera del publicador: guardar `PUBLISHED` antes de enviar a SQS y dejar `CLAIMED` como estado transitorio. Eso cambia el protocolo de outbox de H-07 y las transiciones del Anexo 01, y obliga a reescribir las pruebas de reclamo. La corrección del hallazgo 5 no toca el protocolo, cumple §540 y usa un permiso que ya existe.

### Pendientes de la verificación de #59 (en el próximo despliegue)

- Tres facturas con los workers calientes. La primera después del despliegue cuenta como calentamiento y no se mide.
- El replay de una de ellas.
- Correlacionar cada `IntentPublicationPending` con su `visibilityDelayS` y con el `APPLIED` de la segunda recepción, unos 1 a 2 s después.

### Para Francisco

- Fusiona #61 como evidencia.
- La corrección va en el mismo issue #59, con un PR nuevo.
- No hace falta revertir: el código desplegado no empeora nada respecto de `ff97a63`.

## Cuarta revisión · PR #62 (hallazgo 5)

**Dictamen:** Cambios menores
**Commit revisado:** `f56b4ce`. Francisco ya lo fusionó en `dev` como `e31bd0e`, antes de esta revisión.

### Verificación ejecutada

- Árbol aislado de `e31bd0e`: Ruff OK, formato de 625 archivos, mypy estricto OK sobre 530 fuentes y 773 pruebas aprobadas (26 deseleccionadas).
- Mutaciones en el árbol copiado:
  - quitar `visibility.postpone` hace fallar `[first]`;
  - posponer en cada recepción, y no solo en la primera, hace fallar `[repeated]`.
- El permiso viene de la librería: en aws-cdk-lib 2.278.0, `grantConsumeMessages` incluye `sqs:ChangeMessageVisibility` y `SqsEventSource` lo concede sobre su cola. Codex lo confirmó con `cdk synth`.

### Lo que queda resuelto

- **Hallazgo 5:**
  - El puerto, el adaptador y la conversión de ARN a URL siguen lo pedido.
  - Solo se pospone en la primera recepción, y el mensaje igual vuelve como fallo del ítem.
  - Un error de `postpone` cae en el `except` existente.
  - `visibilityDelayS` se registra solo cuando se pospone.
  - Los llamadores y las pruebas se adaptaron de forma mecánica.
  - Cerrado en código. Falta la verificación en dev.

### Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 6 | Menor | `src/invoicing/composition/soap.py:151-153` y `src/invoicing/composition/mail.py:194-196` | `SqsMessageVisibility(runtime.session.client("sqs"))` crea un cliente boto3 nuevo en cada invocación, es decir, por mensaje (lote de 1), aunque casi nunca se use. Es trabajo y latencia en cada paso del documento, y cada `postpone` abre una conexión nueva. | Construir el adaptador una sola vez en las funciones cacheadas `_dispatch()`, `_poller()` y `_delivery()`, y devolverlo junto al runtime y al worker. Alternativa: un `@cache` con el `Runtime` como argumento, en el mismo módulo. Los handlers usan esa instancia. | Las pruebas existentes, sin cambios. |

### Para Francisco

- La corrección 6 es de una línea por handler. Conviene incluirla antes del próximo despliegue, para desplegar una sola vez.
- Después se repite la verificación en dev:
  - tres facturas con los workers calientes, sin contar la primera después del despliegue;
  - el replay;
  - cada `IntentPublicationPending` con `visibilityDelayS` y su `APPLIED` en la segunda recepción, unos 1 a 2 s después.

## Quinta revisión · PR #63 (hallazgo 6)

**Dictamen:** Aprobado
**Commit revisado:** `4b1c4d0`

- `_dispatch()`, `_poller()` y `_delivery()` crean `SqsMessageVisibility` una sola vez y lo devuelven con el runtime y el worker. Los tres handlers pasan esa instancia a `consume`. No quedan otros llamadores que desempaqueten esas tuplas. Las pruebas no cambiaron.
- Verificación en un árbol aislado: Ruff OK, formato de 625 archivos, mypy estricto OK sobre 530 fuentes y 773 pruebas aprobadas.
- Quality de GitHub seguía en curso cuando revisé.
- Hallazgo 6 cerrado. #59 queda pendiente de la verificación en dev.

## Verificación final en dev (PR #64)

**Dictamen sobre #64:** Aprobado como evidencia (`e5ad601`, solo `docs/reports/dev-deploy-59-final.md`).

**Dictamen sobre #59:** se cumple el criterio. **#59 puede cerrarse.**

- Se desplegó `9c116c7`, que contiene #60, #62 y #63. El diff tuvo el alcance esperado: solo código de Lambdas y el alias del adaptador.
- **Latencia:** las tres facturas medidas llegaron a `AUTHORIZED` en 8,5 s, 9,4 s y 9,7 s, con `publishCount=1`, sin `dispatch_deferred` y con una sola recepción fiscal. En la factura 2, el despacho termina hacia los 3 s y la autorización llega unos 6 s después: es la espera de la consulta de autorización, que funciona como está diseñada.
- **Entrega temprana:**
  - Hubo 6 señales de `IntentPublicationPending`.
  - Cinco se resolvieron con el reprocesamiento dentro de la misma invocación.
  - Una, de correo, volvió con `visibilityDelayS=2` en 3,9 s y terminó en `APPLIED` con la segunda recepción.
  - No hubo ninguna espera de 360 s.
- **Replay:** mismo ID, `Idempotent-Replay: true`, y la misma admisión, el mismo secuencial y la misma evidencia fiscal.
- **Controles:** sin alarmas nuevas, las dos DLQ en 0, sin muestras de `StaleGenerationWork` ni de `IntentConsumerFailure`, y los perfiles sin cambios.

### Observación (no bloquea)

6 de 25 mensajes llegaron antes de que el publicador confirmara la publicación. La carrera no es rara. Con la corrección cuesta como máximo una lectura extra o unos 2 a 4 s, y no 6 minutos. Hay dos consecuencias:
- `IntentPublicationPending` no sirve como alarma de defecto. Si se le pone una alarma, debe ser por proporción o por persistencia, no por presencia.
- Si en la etapa 4 (lotes) esta proporción afecta el costo o el rendimiento, conviene revisar la alternativa descartada: confirmar `PUBLISHED` antes de enviar. Eso es una decisión de arquitectura sobre H-07.
