# Investigación de la demora de despacho en dev · #38

**Conclusión.** El mensaje D1 corresponde a un fallo de configuración anterior al incidente de #38. Durante la ventana del incidente el reconciliador ejecutó sin errores registrados. En D2, la espera se concentra entre el registro de la solicitud y el inicio de la única recepción en el simulador. Los logs no permiten identificar si el mismo mensaje SQS se entregó dos veces.

Se verificó por STS la cuenta dev terminada en **8156**, en `us-east-1`. Las horas se expresan en Ecuador. Las referencias de documento, intento e invocación se presentan como huellas SHA-256 truncadas.

## D1 · DLQ del reconciliador

| Campo | Resultado |
|---|---|
| `SentTimestamp` | 12/12/2026 16:39:23.229 |
| `ApproximateReceiveCount` | 1 en la lectura inicial, 2 en la lectura del sobre. Ambas lecturas usaron visibilidad 0. |
| `RequestID`, `ErrorCode` y `ErrorMessage` como atributos SQS | Ausentes. El destino asíncrono los representa en el sobre del cuerpo. |
| Solicitud y resultado en el sobre | Huella `7840a9537d0c`, condición `RetriesExhausted`, 3 invocaciones, `ValueError`, mensaje `Suppression requires a 256-bit matching key`. |
| Revisión | CloudWatch Logs y `responseContext.executedVersion` indican `$LATEST`. El código exacto de esa versión mutable no se recuperó de los registros consultados. |
| Frontera | `reconcile.py:53` → `_runtime` → `mail.py:59 recipient_cipher` → `recipient_cipher.py:12`. El error de configuración de la clave de coincidencia ocurre al construir el runtime, antes de consultar intenciones. No se leyó el valor de la clave. |

Logs Insights encontró tres ejecuciones de la misma solicitud, a las **16:36:33.041**, **16:37:35.071** y **16:39:22.316**. Los REPORT registraron 864, 1084 y 695 ms de ejecución, respectivamente. La primera tuvo 1164 ms de inicialización. La cola no se borró, redirigió ni purgó.

En la ventana de #38 (12/12/2026), las muestras de CloudWatch por minuto fueron las siguientes. Los conteos visibles de la DLQ son aproximados.

| Minuto | Invocations | Errors | DLQ visibles, máximo | DLQ enviados |
|---|---:|---:|---:|---:|
| 23:40 | 33 | 0 | 1 | 0 |
| 23:41 | 33 | 0 | 1 | 0 |
| 23:42 | 33 | 0 | 1 | 0 |
| 23:43 | 33 | 0 | 1 | 0 |
| 23:44 | 33 | 0 | 1 | 0 |
| 23:45 | 33 | 0 | 1 | 0 |
| 23:46 | 33 | 0 | 1 | 0 |
| 23:47 | 33 | 0 | 1 | 0 |
| 23:48 | 33 | 0 | 1 | 0 |
| 23:49 | 33 | 0 | 1 | 0 |
| 23:50 | 33 | 0 | 1 | 0 |

No se observan minutos sin invocaciones ni errores en esa ventana. Las métricas agregadas no prueban que el reconciliador viera o publicara la intención específica. No se atribuye el incidente histórico a D1.

## D2 · Factura sintética `a3229ad8dea5`

El par inmutable de recepción, intento `440ba8a0be2d`, contiene una solicitud y un resultado `RECIBIDA`. El registro del simulador confirma una sola recepción y una consulta de autorización posterior.

| Hora del 14/12/2026 | Origen | Evidencia |
|---|---|---|
| 00:06:42.911 | `issue-interactive`, `6d2b29b8361c` | END y REPORT a las 42.912. Duración 4695.13 ms, facturación 4696 ms. START fuera de la ventana consultada. |
| 00:06:43.150–43.327 | `outbox-publisher`, `1eb8293b20f7` | START, END y REPORT. Duración 176.31 ms, facturación 177 ms. |
| 00:06:43.327–43.486 | `issue-interactive`, `a1232e1044ae` | START, END y REPORT. Duración 159.28 ms, facturación 160 ms. |
| 00:06:43.369 | Evidencia S3 | `createdAt` de la solicitud antes de SOAP. |
| 00:06:43.401–43.420 y 00:06:43.651–43.666 | `outbox-publisher` | START, END y REPORT. Duraciones 16.89 y 15.17 ms, facturación 17 y 16 ms. |
| 00:07:32.360–36.394 | `issue-interactive`, `77231c4be842` | START, END y REPORT. Duración 4033.19 ms, facturación 4034 ms. |
| 00:07:32.672–32.695 | `outbox-publisher` | Dos ejecuciones breves. Duraciones 1.54 y 11.94 ms, facturación 2 y 12 ms. |
| 00:07:33.413 | Simulador SRI, `c40379a248d4` | START de la invocación que coincide con la recepción registrada. Es la primera marca observable de ingreso. |
| 00:07:36.190–36.291 | Simulador SRI | Registro `validarComprobante / RECIBIDA` a las 36.190, END y REPORT a las 36.291. Duración 2877.01 ms, facturación 3133 ms e inicialización 255.05 ms. |
| 00:07:37 | Evidencia S3 | Escritura del resultado `RECIBIDA` para la misma solicitud. |
| 00:07:45.271 | Simulador SRI | Registro de `autorizacionComprobante / AUTORIZADO`. |

En la ventana **00:06:40–00:07:50** no hubo líneas `Task timed out` en los tres grupos consultados. Los REPORT de `issue-interactive` y `outbox-publisher` no consignaron `Init Duration` en esa ventana. La configuración consultada del worker indica **60 s** de timeout Lambda y **360 s** de visibilidad SQS. Los logs no incluyen `messageId`, `intentId` ni el documento que permita atribuir estas invocaciones al mismo mensaje.

Entre `createdAt` y el START del simulador transcurrieron **50.044 s**. La recepción simulada se registró **2.777 s** después de ese START. El retardo principal corresponde al tramo **entre preparar la solicitud y ejecutar la recepción**, con una ejecución corta al inicio y otra alrededor de 49 s después. El par de evidencia y el único resultado `RECIBIDA` no acreditan dos envíos SOAP. En `3d85463:src/invoicing/application/dispatch/dispatch_invoice.py:125`, `_recover_sending` difiere un lease vigente o registra `UNCERTAIN` con lease expirado. No se observó esa clasificación en el único resultado de este intento. La ejecución posterior es compatible con retomar un intento aún en espera y ejecutar `_send`. Los logs no demuestran esa ruta ni el motivo exacto por el que se postergó el envío.

### Intercalación para revisión

La solicitud quedó archivada. `_register` puede pasar el encabezado a `SUBMITTING` y dejar el intento esperando un slot. Si la primera ejecución termina con un diferimiento antes de adquirir el lease, la intención queda pendiente de su próximo procesamiento. Una ejecución posterior puede tomar el slot y producir la primera recepción. La evidencia ubica los dos extremos de esta ventana, pero no distingue un slot no concedido, otro diferimiento del outbox ni cuál ejecución consumió el mensaje. La prueba determinista necesita fijar esa diferencia con evidencia de la decisión de adquisición y el ID de intención en cada transición.

#38 sigue abierto. Este reporte no modifica código, perfiles ni configuración.

## Lecturas adicionales del dictamen

| Evidencia de dev | Resultado |
|---|---|
| `SoapLimiterSaturated`, 14/12/2026 00:06:00–00:07:00 | Sin muestras con la dimensión `Environment=dev`. No se observó un incremento por falta de slot disponible o por el caso de cupo local que devuelve `None` antes de la transacción. |
| START de reconciliador, 00:06:00–00:07:40 | 66 invocaciones. Las 33 iniciales van de 00:06:33.063 a 00:06:38.786. Las 33 siguientes van de 00:07:31.386 a 00:07:34.212, con un START a las 00:07:32.346, inmediatamente antes del START del worker de despacho a las 00:07:32.360. |
| Intención fiscal de despacho | Huella `6c2fbb43e798`, `DONE`, `publishCount=2`. La segunda publicación coincide temporalmente con la pasada siguiente del reconciliador. |
| Slots de limitador `SOAP_LIMIT#CERTIFICATION#…/SLOT#…` | Lectura fuerte de seis ítems: dos de ambiente y cuatro de emisor. En los seis, `holder` y `leaseUntil` estaban ausentes al consultar. La lectura no reconstruye el estado de los slots en el minuto del incidente. |

El resultado confirma dos publicaciones y es consistente con la secuencia diferir, confirmar la versión del intento, esperar la pasada del reconciliador y recuperar el envío. No se puede identificar la condición exacta de la primera transacción. `SoapLimiter.acquire` convierte `PreconditionFailed` y `WriteConflict` en un retorno vacío sin registrar cuál condición falló. El límite por segundo, el breaker, el turno, el encabezado y la fase del intento son condiciones distintas de esa transacción. `DispatchInvoice.prepare` también puede diferir antes de invocar `acquire`. La ausencia de la métrica no permite escoger entre esos caminos con evidencia histórica. El defecto que sí se puede verificar en la revisión desplegada es que `OutboxPublisher._defer_effect` guarda `retry_at` y permite confirmar el mensaje consumido sin programar otro para ese plazo.

## Retiro autorizado del mensaje D1

La lectura con visibilidad de 30 segundos devolvió un solo mensaje. Su `SentTimestamp` era **12/12/2026 16:39:23.229**, con `RetriesExhausted` y `Suppression requires a 256-bit matching key` en el sobre. Se borró exclusivamente ese mensaje con el recibo de la misma lectura. `DeleteMessage` devolvió HTTP 200 el **14/12/2026 a las 00:31:48.577**, hora de Ecuador. Huella corta de `MessageId`: `6d18b6e2824e`. No se reprocesó ni se purgó la cola.

La verificación final de SQS devolvió **0 mensajes visibles y 0 no visibles**. La alarma `ReconcilerFailures` volvió a **OK**. CloudWatch registró `Errors=0` en cada minuto completo entre las 00:32 y las 00:37.
