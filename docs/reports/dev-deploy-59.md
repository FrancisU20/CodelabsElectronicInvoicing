# Verificación de #59 en dev

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

## Revisión y alcance

- Base `origin/dev@64464ed9b19fb873ecfd32262c561b4e30d978f3`, con #58 y #60 fusionados. El ensamblado se generó desde un worktree limpio.
- `aws sts get-caller-identity` confirmó `codelabs-invoicing-dev` (cuenta terminada en `8156`), con `us-east-1` como región de operación.
- `cdk diff --no-lookups --method template` registró cero cambios en `invoicing-dev-foundation` e `invoicing-dev-simulators`. En `invoicing-dev-stage2` solo cambió el código de 17 Lambdas y, para el adaptador, se creó una versión, avanzó el alias `active` y se eliminó la versión anterior conforme al alcance aprobado.
- La comparación de las plantillas desplegada y sintetizada confirmó que `M2mJwt` conserva las dos audiencias de O3 y que `M2mEvents` y `M2mBasicEvents` permanecen iguales. Los permisos, variables, alarmas, colas y recursos persistentes conservaron su configuración.
- `GetItem` con lectura fuerte confirmó dos perfiles `CERTIFICATION` con `creditNoteEnabled` y `correctionEnabled` ausentes y `activationGeneration=1`.

## Despliegue

`cdk deploy --app <ensamblado revisado> --exclusively --no-lookups` desplegó solo `DevStage/invoicing-dev-stage2`. `describe-stacks` confirmó `UPDATE_COMPLETE` el 14 de diciembre de 2026 a las 08:04:36, hora de Ecuador.

| Alias `active` | Versión | `CodeSha256` |
| --- | ---: | --- |
| Antes | 5 | `Q+kB4AQHdvMEBGSSEIJ4/h0inW2YwtuSOmlAWR+fkD8=` |
| Después | 6 | `EAIIGR9ILs1jFcaHAAc9gLXsSKnOmeVe7uJJ2c3yG8E=` |

La versión y el hash de cada revisión se obtuvieron con `GetAlias` y `GetFunction` con calificador de versión.

## Humo

El intervalo de dos minutos sin tráfico de la prueba fue de **08:04:36 a 08:06:36**, hora de Ecuador. Las dos facturas sintéticas se emitieron con más de 30 segundos de separación y con el simulador fiscal. Se usó el limitador en su configuración normal.

| Factura | Huella | HTTP 202 | `AUTHORIZED` | Tiempo | `publishCount` de despacho | Recepciones del simulador | Resultado |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| 1 | `67d0962df4a9` | 08:06:43.001 | 08:07:06.313 | 23.313 s | 1 | 1 | Conforme |
| 2 | `805be525bbcf` | 08:07:15.806 | 08:13:35.913 | 380.107 s | 1 | 1 | Fuera del criterio de latencia |

La primera lectura fuerte que mostró `AUTHORIZED` en la factura 1 fue a las 08:07:06.577. Para la factura 2, el capturador local recibió HTTP 202 y falló al serializar un `Decimal` de la evidencia previa. Se recuperó la segunda admisión mediante lectura fuerte y se tomó la hora del único HTTP 202 correlacionado en el log de API Gateway. El estado de esa factura se recopiló con lecturas de DynamoDB, CloudWatch Logs y el simulador. Cuando se constató que excedió un minuto y seguía en `SIGNED`, se detuvo el humo. La tercera factura y el replay quedan pendientes.

### Mensajes procesados

Cada fila proviene de `intent_processed` en CloudWatch Logs. Las dos huellas tienen 12 caracteres. `Recepciones SQS` corresponde a `ApproximateReceiveCount`. No se observó `dispatch_deferred` correlacionado con las facturas.

| Factura | Hora | Consumidor | Operación | Huella de intención | Huella de mensaje | Recepciones SQS | Resultado |
| --- | --- | --- | --- | --- | --- | ---: | --- |
| 1 | 08:06:48.768 | `issue-interactive` | `INVOICE` | `4fee06199005` | `09c6a9b7f191` | 1 | `APPLIED` |
| 1 | 08:06:52.926 | `issue-interactive` | `INVOICE` | `46978f462ca7` | `821af140c9b8` | 1 | `APPLIED` |
| 1 | 08:06:57.846 | `issue-interactive` | `INVOICE` | `4a07ad4ea83d` | `6237d81259d7` | 1 | `APPLIED` |
| 1 | 08:07:03.724 | `delivery-worker` | `DELIVERY_INITIAL` | `646fb9c346b8` | `4ab4d2f5477c` | 1 | `APPLIED` |
| 1 | 08:07:06.468 | `authorization-poller` | `AUTHORIZATION` | `82513abd8a13` | `4d386ccb6f0f` | 1 | `APPLIED` |
| 1 | 08:07:08.625 | `delivery-worker` | `DELIVERY_AUTHORIZED` | `1fe0366e98ec` | `db3abe529c34` | 1 | `APPLIED` |
| 2 | 08:07:16.906 | `issue-interactive` | `INVOICE` | `3849f56888df` | `a35c519a8b84` | 1 | `APPLIED` |
| 2 | 08:07:17.603 | `issue-interactive` | `INVOICE` | `f0317a0961dd` | `7b154e7db50e` | 1 | `APPLIED` |
| 2 | 08:07:18.200 | `issue-interactive` | `INVOICE` | `68d1e7244ac3` | `ab0fd570aecd` | 1 | `PUBLICATION_PENDING` |
| 2 | 08:07:20.176 | `delivery-worker` | `DELIVERY_INITIAL` | `8cce0567decb` | `c8d9144fb04f` | 1 | `APPLIED` |
| 2 | 08:13:26.163 | `issue-interactive` | `INVOICE` | `68d1e7244ac3` | `ab0fd570aecd` | 2 | `APPLIED` |
| 2 | 08:13:36.064 | `authorization-poller` | `AUTHORIZATION` | `7f79b2b795f3` | `7be7c49cfcf2` | 1 | `APPLIED` |
| 2 | 08:13:46.196 | `delivery-worker` | `DELIVERY_AUTHORIZED` | `586740fa1f08` | `ab48be7add2b` | 1 | `APPLIED` |

### `IntentPublicationPending`

CloudWatch registró un punto de un minuto con suma 2 a las **08:07**. Las dos emisiones EMF se correlacionaron con dos mensajes de la factura 2.

- `ab0fd570aecd`, intención fiscal `68d1e7244ac3`, registró `PUBLICATION_PENDING` a las **08:07:18.200**. El contrato de `intent_batch._apply` devuelve `acknowledged=False` cuando termina con ese resultado. El mensaje quedó pendiente de una nueva entrega de SQS. `GetQueueAttributes` confirmó `VisibilityTimeout=360 s` en `issue-interactive`. La intención figuró en `PUBLISHED`, con `publishCount=1` y vencimiento a las **08:13:18.166**, en la lectura fuerte de las **08:09:43.822**.
- `c8d9144fb04f`, intención `DELIVERY_INITIAL` `8cce0567decb`, registró `APPLIED` a las **08:07:20.176** en la misma invocación que emitió la métrica. El reprocesamiento inmediato sí completó esa entrega.

En la observación posterior, el despacho registró `APPLIED` a las **08:13:26.163** con mensaje `ab0fd570aecd` y `ApproximateReceiveCount=2`. La huella confirma que SQS reentregó el mensaje original.


## Controles finales

- Cero alarmas nuevas en `ALARM` frente a la línea de base. `M2mClient1` en `OK`.
- Las DLQ de outbox y del reconciliador reportaron cero mensajes visibles, no visibles y retrasados.
- CloudWatch no presentó muestras de `StaleGenerationWork` ni de `IntentConsumerFailure` en la ventana revisada.
- La lectura fuerte final confirmó que los dos perfiles conservan `activationGeneration=1` y ambos flags ausentes.

## Reversión documentada

Usar un worktree limpio en `ff97a63` y el mismo inventario privado. Verificar por STS la cuenta de dev y repetir `cdk diff --no-lookups --method template` para las tres stacks. Revisar los cambios de Stage 2 y desplegar solo esa stack desde el ensamblado comparado. Confirmar `UPDATE_COMPLETE`, el alias `active` y los controles de alarmas, colas y perfiles. La reversión quedó documentada y pendiente de decisión.

## Verificación local

- `ruff check .` y `ruff format --check .` pasaron. 622 archivos con el formato esperado.
- `mypy --strict src infra simulators tests` pasó en 528 archivos.
- `pytest -m "not integration" -q` pasó con 770 pruebas y 26 excluidas.
- `fab guard --target origin/dev` y el escaneo de secretos del diff staged pasaron.
