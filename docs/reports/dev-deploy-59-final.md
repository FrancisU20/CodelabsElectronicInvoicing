# Issue #59 · Verificación final de Stage 2 en dev

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

Pasaron las tres facturas medidas, el replay y los controles operativos.

## Revisión, alcance y despliegue

- `git merge-base --is-ancestor 4b1c4d0 origin/dev` pasó. Worktree limpio en `9c116c7a29f885dc30dfb23f4ea3fd403b232ce0`.
- STS confirmó la cuenta de dev terminada en `8156`. Región `us-east-1`.
- `cdk diff --no-lookups --method template` sobre las tres stacks, con el inventario privado vigente, registró Foundation y Simulators sin cambios. En Stage 2 se actualiza el código de 17 Lambdas y se crea una versión del adaptador, se avanza `active` y se elimina la versión anterior según lo aprobado. La comparación de plantillas confirmó que O3 conserva ambas audiencias y que `M2mEvents` y `M2mBasicEvents` coinciden. Los recursos IAM, colas, reglas, alarmas y variables conservan su configuración.
- `GetItem` con lectura fuerte confirmó que los dos perfiles de certificación tenían `creditNoteEnabled` y `correctionEnabled` ausentes y `activationGeneration=1`.
- Se desplegó solo `DevStage/invoicing-dev-stage2` desde el ensamblado revisado con `cdk deploy --app <ensamblado> --exclusively --no-lookups`. CloudFormation confirmó `UPDATE_COMPLETE` a las **08:58:45.573**, hora de Ecuador.

| Alias `active` | Versión | `CodeSha256` |
| --- | ---: | --- |
| Antes | 6 | `EAIIGR9ILs1jFcaHAAc9gLXsSKnOmeVe7uJJ2c3yG8E=` |
| Después | 7 | `N1tgllRHMbBbliz7NqLEtzldSZXxDGi4bO1M+xYnme0=` |

Las versiones y hashes se obtuvieron con `GetAlias` y `GetFunction` con el calificador correspondiente.

## Humo

La factura sintética de calentamiento llegó a `AUTHORIZED` antes de las facturas medidas. El calentamiento queda fuera del cálculo de latencia.

Las horas corresponden a Ecuador. Los resultados se obtuvieron del HTTP 202, de la lectura fuerte del encabezado y de las intenciones, de CloudWatch Logs y de las llamadas registradas por el simulador fiscal. Los POST medidos se separaron al menos 30 s. El limitador operó en su configuración normal.

| Factura | Huella | HTTP 202 | `AUTHORIZED` | Tiempo (s) | `publishCount` | `dispatch_deferred` | Recepciones fiscales |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | `9d52b01ecb66` | 08:59:40.025 | 08:59:48.480 | 8.455 | 1 | 0 | 1 |
| 2 | `4a5f9ff80e42` | 09:00:11.119 | 09:00:20.502 | 9.382 | 1 | 0 | 1 |
| 3 | `60813ba4ef4b` | 09:00:42.248 | 09:00:51.940 | 9.692 | 1 | 0 | 1 |

Intervalos entre inicios de POST medidos: 31.129 s, 31.095 s.

### Resultados por mensaje

| Factura | Hora | Worker | Operación | Huella de intención | Huella de mensaje | `ApproximateReceiveCount` | Resultado | `visibilityDelayS` |
| --- | --- | --- | --- | --- | --- | ---: | --- | ---: |
| calentamiento | 08:59:11.379 | `issue-interactive` | `INVOICE` | `36a7f6246221` | `dd22dd6dacd4` | 1 | `APPLIED` | — |
| calentamiento | 08:59:16.134 | `issue-interactive` | `INVOICE` | `b8e3a70274db` | `90adbbbf09b0` | 1 | `APPLIED` | — |
| calentamiento | 08:59:21.262 | `issue-interactive` | `INVOICE` | `28eaa29e0d46` | `d36bb7c6163f` | 1 | `APPLIED` | — |
| calentamiento | 08:59:27.504 | `delivery-worker` | `DELIVERY_INITIAL` | `1f54f2f65f4d` | `7c432e8d3787` | 1 | `APPLIED` | — |
| calentamiento | 08:59:29.926 | `authorization-poller` | `AUTHORIZATION` | `4318a9c40656` | `c51062bc8e93` | 1 | `APPLIED` | — |
| calentamiento | 08:59:31.962 | `delivery-worker` | `DELIVERY_AUTHORIZED` | `8fa53d31e5c8` | `80948392c1d0` | 1 | `APPLIED` | — |
| 1 | 08:59:40.482 | `issue-interactive` | `INVOICE` | `ec021ee91f6a` | `bcd9b33ac403` | 1 | `APPLIED` | — |
| 1 | 08:59:41.174 | `issue-interactive` | `INVOICE` | `030acbd16cca` | `8a044b5ef081` | 1 | `APPLIED` | — |
| 1 | 08:59:41.437 | `delivery-worker` | `DELIVERY_INITIAL` | `b0dc1e74c533` | `bc40375141a7` | 1 | `PUBLICATION_PENDING` | 2 |
| 1 | 08:59:42.455 | `issue-interactive` | `INVOICE` | `780695ca65a7` | `408c768b68cf` | 1 | `APPLIED` | — |
| 1 | 08:59:45.365 | `delivery-worker` | `DELIVERY_INITIAL` | `b0dc1e74c533` | `bc40375141a7` | 2 | `APPLIED` | — |
| 1 | 08:59:48.636 | `authorization-poller` | `AUTHORIZATION` | `dcd635b33c3a` | `3d9965619135` | 1 | `APPLIED` | — |
| 1 | 08:59:50.939 | `delivery-worker` | `DELIVERY_AUTHORIZED` | `3bbb65a9d0f2` | `18327ebd34dd` | 1 | `APPLIED` | — |
| 2 | 09:00:11.586 | `issue-interactive` | `INVOICE` | `85aa157fc2d6` | `a0fac710f86c` | 1 | `APPLIED` | — |
| 2 | 09:00:12.244 | `issue-interactive` | `INVOICE` | `51cf49e5d3d9` | `b14ba6eaa3b2` | 1 | `APPLIED` | — |
| 2 | 09:00:14.053 | `issue-interactive` | `INVOICE` | `1b2122c4322a` | `0643f071e156` | 1 | `APPLIED` | — |
| 2 | 09:00:14.795 | `delivery-worker` | `DELIVERY_INITIAL` | `729966af1651` | `f132300f4f96` | 1 | `APPLIED` | — |
| 2 | 09:00:20.718 | `authorization-poller` | `AUTHORIZATION` | `dc44006d68be` | `ca24237ec5a7` | 1 | `APPLIED` | — |
| 2 | 09:00:22.827 | `delivery-worker` | `DELIVERY_AUTHORIZED` | `5e19d3d4d9a5` | `fd90043d47f4` | 1 | `APPLIED` | — |
| 3 | 09:00:42.588 | `issue-interactive` | `INVOICE` | `e6ac218ae8a8` | `d31780912935` | 1 | `APPLIED` | — |
| 3 | 09:00:43.272 | `issue-interactive` | `INVOICE` | `18382d81a898` | `630311dfd46e` | 1 | `APPLIED` | — |
| 3 | 09:00:45.601 | `issue-interactive` | `INVOICE` | `c39df3d57d24` | `2ea48418d3cf` | 1 | `APPLIED` | — |
| 3 | 09:00:45.713 | `delivery-worker` | `DELIVERY_INITIAL` | `335b611e56a8` | `74f49127c345` | 1 | `APPLIED` | — |
| 3 | 09:00:52.073 | `authorization-poller` | `AUTHORIZATION` | `f376cec6cee3` | `f4f2d45a1c9a` | 1 | `APPLIED` | — |
| 3 | 09:00:54.464 | `delivery-worker` | `DELIVERY_AUTHORIZED` | `24bdbb12dbd6` | `63cc55422ead` | 1 | `APPLIED` | — |

### Publicación pendiente y reentrega

CloudWatch registró **2 puntos de un minuto** de `IntentPublicationPending`, con suma **6**.

| Factura | Huella del mensaje | Inicio `PUBLICATION_PENDING` | `visibilityDelayS` | Reentrega | `ApproximateReceiveCount` | Resultado | Intervalo (s) |
| --- | --- | --- | ---: | --- | ---: | --- | ---: |
| 1 | `bc40375141a7` | 08:59:41.437 | 2 | 08:59:45.365 | 2 | `APPLIED` | 3.928 |

La reentrega con visibilidad corta se observó en correo. Los mensajes fiscales que emitieron la métrica se resolvieron en la primera recepción.

- El mensaje `80948392c1d0` de calentamiento emitió la métrica y terminó en `APPLIED` dentro de la misma invocación, con `ApproximateReceiveCount=1` a las 08:59:31.962.
- El mensaje `408c768b68cf` de 1 emitió la métrica y terminó en `APPLIED` dentro de la misma invocación, con `ApproximateReceiveCount=1` a las 08:59:42.455.
- El mensaje `b14ba6eaa3b2` de 2 emitió la métrica y terminó en `APPLIED` dentro de la misma invocación, con `ApproximateReceiveCount=1` a las 09:00:12.244.
- El mensaje `fd90043d47f4` de 2 emitió la métrica y terminó en `APPLIED` dentro de la misma invocación, con `ApproximateReceiveCount=1` a las 09:00:22.827.
- El mensaje `d31780912935` de 3 emitió la métrica y terminó en `APPLIED` dentro de la misma invocación, con `ApproximateReceiveCount=1` a las 09:00:42.588.

### Replay

La factura medida 1 devolvió HTTP 202, el mismo ID e `Idempotent-Replay: true`. La lectura fuerte del encabezado verificó la misma admisión, secuencial y referencia de evidencia fiscal archivada, incluidos el hash y la versión del objeto. El simulador seguía con una recepción.

## Controles finales

- Alarmas nuevas en `ALARM`: 0. `M2mClient1`: `OK`.
- DLQ de outbox: 0 visibles, 0 no visibles y 0 retrasados.
- DLQ de reconciler: 0 visibles, 0 no visibles y 0 retrasados.
- `StaleGenerationWork` registró 0 muestras en la ventana.
- `IntentConsumerFailure` registró 0 muestras en la ventana.
- La lectura fuerte final confirmó los dos perfiles con ambos flags ausentes y `activationGeneration=1`.

## Reversión documentada

Desde un worktree limpio en `64464ed`, verificar por STS que se opera en dev y cargar el mismo inventario privado. Sintetizar y comparar las tres stacks mediante `cdk diff --no-lookups --method template`. Revisar el ensamblado resultante y desplegar solo Stage 2. Comprobar `UPDATE_COMPLETE`, el alias `active`, los perfiles y los controles de colas y alarmas.

## Verificación local

Ruff, formato, mypy estricto, `fab guard` y escaneo de secretos del diff staged pasaron. Pytest aprobó 773 pruebas y deseleccionó 26 de integración.
