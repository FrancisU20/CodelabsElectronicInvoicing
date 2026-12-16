# Issue #54 · Conteo de tokens M2M con HTTP Basic

El monitor de dev incorpora `M2mBasicEvents`. Ambas reglas seleccionan emisiones de `client_credentials` exitosas del user pool y los clientes configurados. `M2mEvents` conserva el patrón de formulario. La regla Basic requiere `additionalEventData.clientId` permitido y la ausencia de `additionalEventData.requestParameters.client_id`. Su transformador toma la dimensión desde el campo Basic. Si el evento presenta ambos campos, la regla de formulario es la única que puede coincidir.

La comparación local de plantillas agregó únicamente `M2mBasicEvents`. La regla original, el log group, el filtro, la métrica `M2mTokensIssued` y las alarmas existentes quedaron idénticos. El destino de las dos reglas comparte grupo de logs, formato y dimensión `ClientId`.

## Verificación

La prueba parametrizada ejerce los patrones de las reglas sintetizadas. Cubre formulario, Basic, ambas formas, cliente ajeno y rechazos por pool, grant y estado. También se comprueba que el destino, la plantilla de transformación y las alarmas se conservan.

Tras comprobar por STS la cuenta dev terminada en 8156, `aws events test-event-pattern` comparó ambos patrones con eventos sintéticos sin identificadores reales.

| Evento | M2mEvents | M2mBasicEvents |
|---|---|---|
| Formulario permitido | Sí | No |
| Basic permitido | No | Sí |
| Ambas formas para cliente permitido | Sí | No |
| Formulario de cliente ajeno | No | No |
| Basic de cliente ajeno | No | No |
| Formulario de cliente ajeno con campo Basic permitido | No | No |

Las mutaciones se ejecutaron por separado con `PYTHONPATH=<árbol mutado>/src:<árbol mutado>` y `PYTHONDONTWRITEBYTECODE=1`. Se verificó que `infra.m2m_events` se importó desde la copia aislada y que no se creó `__pycache__`. El control positivo pasó 9 casos.

| Mutación | Caso que falló | Diferencia |
|---|---|---|
| Retirar `exists: false` | `test_cloudtrail_event_pattern_counts_only_successful_dev_client_credentials[both]` | Las dos reglas coincidieron. |
| Retirar `M2mBasicEvents` | `test_cloudtrail_event_pattern_counts_only_successful_dev_client_credentials[basic]` | Ninguna regla coincidió. |

Pasaron Ruff, formato (615 archivos), mypy (527 fuentes), pytest sin integración (764 aprobadas y 26 deseleccionadas), `cdk synth` con `infra/targets.example.json` y `fab guard --target origin/dev`. La síntesis usó CDK CLI 2.1149.0 y `--no-lookups`.

## Pendiente de verificación en dev

Después de un despliegue autorizado, emitir un token usando HTTP Basic y otro usando formulario para el mismo cliente. Correlacionar cada emisión y comprobar un incremento por evento con la misma dimensión. `test-event-pattern` evaluó la selección de eventos. El flujo integrado desde Cognito hasta la métrica y las alarmas queda pendiente del despliegue.
