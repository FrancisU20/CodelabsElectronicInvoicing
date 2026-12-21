# Despliegue y verificación de #38 y #54 en dev

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

Se desplegó `origin/dev@ff97a638ecf96b6c5ae881568a7da6620c56623d`, un worktree limpio que contiene las fusiones de #55, #56 y #57. SSO y STS confirmaron la cuenta de dev terminada en **8156**, en `us-east-1`.

## Fase A · alcance verificado

Se usó el inventario privado vigente. La plantilla sintetizada de Stage 2 conservó las dos audiencias de O3 e igualó la configuración ya desplegada de `M2mJwt`. La regla `M2mEvents` quedó idéntica, sin reemplazo.

| Stack o control | Resultado |
|---|---|
| `invoicing-dev-foundation` | Diff vacío. |
| `invoicing-dev-simulators` | Diff vacío. |
| `invoicing-dev-stage2` | Regla nueva `M2mBasicEvents`. Se constató un solo permiso `sqs:SendMessage` adicional en cada uno de `issue-interactive`, `issue-bulk` y `authorization-poller`, dirigido a su propia cola. En `issue-bulk`, `BULK_QUEUE` fue la única variable añadida. |
| Código del runtime | Actualización del paquete de las Lambdas y avance del alias `active`. El diff marcó únicamente la destrucción de la versión anterior de ese adaptador, previamente aprobada. |
| Recursos protegidos | Sin reemplazos ni eliminaciones de tablas, buckets, colas, claves KMS ni user pool. |
| Perfiles de certificación | Las dos lecturas fuertes confirmaron `creditNoteEnabled` y `correctionEnabled` ausentes y `activationGeneration=1`. |

La comparación usó `cdk diff --no-lookups --method template` en las tres stacks y una revisión de las propiedades e IAM de la plantilla.

## Fase B · despliegue

Se desplegó exclusivamente `DevStage/invoicing-dev-stage2` desde el ensamblado revisado. CDK devolvió 0 y CloudFormation confirmó `UPDATE_COMPLETE` a las **00:55:26**, hora de Ecuador, el 14/12/2026.

| Alias del adaptador | Versión | `CodeSha256` |
|---|---:|---|
| Antes del despliegue | 4 | `Wu6dioqVV2yuGycxCpLBLzRzB9G6lx3gBIXOzwSt4i8=` |
| Después del despliegue | 5 | `Q+kB4AQHdvMEBGSSEIJ4/h0inW2YwtuSOmlAWR+fkD8=` |

## Reversión documentada

Usar un worktree limpio en **`3d85463`**, el SHA anterior desplegado. Verificar por STS la misma cuenta de dev, cargar el mismo inventario privado y comparar primero las tres stacks con `--no-lookups --method template`. Revisar la retirada de `M2mBasicEvents`, los permisos de redrive y la variable del carril bulk. Con autorización, desplegar solo Stage 2. El paquete anterior publicaría una nueva versión del adaptador y movería el alias `active`. Comparar su `CodeSha256` con la evidencia previa al cambio. Este procedimiento no se ejecutó.

## #54 · Métrica M2M en dev

Se observaron dos emisiones del mismo cliente sintético en minutos separados. Se cotejó el contador de `M2mTokensIssued` de la misma dimensión `ClientId` y el evento recibido en CloudWatch Logs. El identificador no se incluye en este reporte.

| Autenticación de la solicitud | Hora de Ecuador | HTTP | Eventos de la dimensión | Incremento en el minuto |
|---|---|---:|---:|---:|
| HTTP Basic, sin `client_id` en el formulario | 00:58:02 | 200 | 1 | 1 |
| Con `client_id` en el formulario | 00:59:03 | 200 | 1 | 1 |

El contador inicial de cada minuto era 0 y la última lectura de cada punto devolvió 1. `M2mClient1` siguió en **OK**.

## #38 · Despacho y redrive en dev

La primera factura sintética, huella `f3cd2b215892`, recibió HTTP 202 a las **00:55:39**. El log del consumidor fiscal registró el primer `RETRY` del intento de despacho a las **00:55:53.954** con `ApproximateReceiveCount=1`. En las lecturas intermedias, el encabezado seguía en `SIGNED`, el intento seguía en `PUBLISHED` con `publishCount=1` y el vencimiento de respaldo era **01:01:53.932**. Se amplió la observación después de cuatro minutos sin emitir otra factura de control ni reprocesar la intención. La traza de ese primer `RETRY` no acredita un diferimiento por slot.

La primera factura se recuperó sin intervención. El simulador registró su única recepción a las **01:02:42** y el consumidor registró la autorización después, a las **01:02:51.916**. El intento de despacho acabó en `DONE` con tres publicaciones. La espera inicial de aproximadamente siete minutos se conserva como diferencia de la corrida normal. Es compatible con una entrega inicial que obtuvo `RETRY` y esperó el plazo de respaldo, pero los registros consultados no prueban la condición exacta de ese `RETRY`.

En el primer control, sobre la factura `d796308a5e1e`, se abrió el circuito por 1650 ms alrededor de las 01:02:58 y venció por sí solo alrededor de las 01:03:00. El despacho pasó después de ese vencimiento. El log `dispatch_deferred` se emitió a las **01:03:03.297** con `reason=not_before` y `delayMs=0`. Dos mensajes distintos, ambos con `ApproximateReceiveCount=1`, compartieron la huella del intento de despacho. El resultado fue `RETRY` y luego `APPLIED`, con `publishCount=2`. La factura quedó `AUTHORIZED` con una sola recepción. El replay devolvió el mismo documento y conservó el secuencial, la admisión y la evidencia fiscal. Esta corrida verificó la republicación por `not_before`.

En ambas facturas se consultó `intent_processed` por huella del intento. Los 8 mensajes correlacionados de la factura normal y los 7 del primer control incluían `messageId`, `intentIdHash`, `operation`, `ApproximateReceiveCount` y `result`. No se incluyen IDs de mensajes ni datos del comprobante en el reporte.

### Segundo control, al observar `SIGNED`

Para la factura `a9cdded4f879`, se comprobó que no había otro turno activo y se abrió el circuito de recepción de dev mediante una escritura condicional que respeta cualquier apertura vigente. No se cambió ningún perfil. La apertura fue de **1650 ms**, desde **01:05:02.399** hasta **01:05:04.049**. Se dejó vencer por sí sola.

| Evidencia | Resultado |
|---|---|
| Diferimiento correlacionado | 01:05:02.995, `reason=not_before`, `delayMs=0`. |
| Republicación | `publishCount=2`. Los dos logs correlacionados corresponden a mensajes distintos de la misma intención. Ambos tienen `ApproximateReceiveCount=1`. El resultado pasó de `RETRY` a `APPLIED`. |
| Inicio de la siguiente ejecución del worker | 114 ms después del log de diferimiento, según START en el stream de la invocación que registró `APPLIED`. |
| Ingreso de la única recepción | **01:05:08.099**, 5.104 s después del diferimiento, según el registro del simulador. |
| Autorización y replay | `AUTHORIZED`, una sola recepción. El replay devolvió el mismo ID con `Idempotent-Replay: true`. La admisión, el secuencial y la evidencia fiscal coincidieron. |
| Logs y métrica | Siete logs `intent_processed` correlacionados con campos completos. `SoapLimiterSaturated` no tuvo muestras en el minuto del control ni en la verificación final. |

El código desplegado puede producir un `not_before` inmediatamente después de registrar la solicitud. `DispatchInvoice.prepare` lee el reloj antes de `_register`, que hace su propia lectura y guarda el plazo del intento. El reloj leído después, para el log, puede estar ya en ese plazo y dar `delayMs=0`. Referencia: `ff97a63:src/invoicing/application/dispatch/dispatch_invoice.py:67,94,100`. Los logs son compatibles con ese camino. No se registró `reason=slot` ni el retraso de 1000–2000 ms del criterio de #38. El redrive de `not_before` quedó demostrado en dev. **La verificación por slot queda pendiente**.

## Controles finales

- CloudWatch no registró alarmas nuevas en `ALARM` frente a la línea de base. `M2mClient1` siguió en `OK`.
- Las DLQ de outbox y reconciliador quedaron en 0 mensajes visibles, no visibles y retrasados.
- `StaleGenerationWork` e `IntentConsumerFailure` no tuvieron muestras en la ventana de la verificación.
- Las lecturas fuertes posteriores confirmaron que los dos perfiles conservan `creditNoteEnabled` y `correctionEnabled` ausentes y `activationGeneration=1`.
- La rama de evidencia pasó Ruff, formato de 620 archivos, mypy sobre 528 fuentes, 767 pruebas sin integración con 26 deseleccionadas y `fab guard --target origin/dev`.

No se hizo merge, cierre de issues, purga de colas ni operación en producción o celcer durante esta verificación.
