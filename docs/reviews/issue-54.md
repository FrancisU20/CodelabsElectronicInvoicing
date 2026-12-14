# Revisión issue #54 · Conteo de tokens M2M con HTTP Basic

**Dictamen:** Aprobado
**Commit revisado:** `9492548` (PR #56)

## Verificación ejecutada

Árbol aislado con `git archive` y entorno sincronizado con `uv.lock`:
- Ruff OK, mypy OK sobre 527 archivos y 764 pruebas aprobadas (26 deseleccionadas).
- Quality pasó en GitHub sobre `9492548`.
- Mutación repetida: con `client_id` igual a la lista de clientes en la regla Basic (sin `exists: false`), fallan los casos `[basic]` y `[both]`.

## Hallazgos

Ninguno.

- El ID lógico `M2mEvents` se conserva, así que la regla desplegada se actualiza y no se reemplaza.
- `M2mBasicEvents` exige `requestParameters.client_id` ausente. Un evento con las dos formas solo entra por `M2mEvents`, así que no hay doble conteo.
- Las dos reglas escriben en el mismo grupo de logs con el mismo `input_template`, por lo que la métrica, el filtro y las alarmas no cambian.
- `_event_log_policy` autoriza a `events.amazonaws.com` sobre el grupo sin condición de regla de origen. La regla nueva puede escribir sin cambiar la política.
- El cambio del matcher local (`exists: false` cuando falta el campo) es el mínimo necesario, y `aws events test-event-pattern` confirmó los seis casos contra EventBridge real.

## Para Francisco

- Puedes fusionar #56. El cierre de #54 requiere la verificación en dev descrita en `docs/reports/issue-54.md`: un token con Basic y otro con formulario para el mismo cliente, cada uno con un incremento de `M2mTokensIssued` en la misma dimensión. Se hace en el próximo despliegue autorizado de dev, junto con la corrección de #38.

## Verificación en dev (PR #58)

- Commit desplegado: `ff97a63`.
- El token Basic y el de formulario, para el mismo cliente, sumaron 1 cada uno a `M2mTokensIssued` en minutos separados. No hubo doble conteo, y `M2mClient1` siguió en `OK`.
- Se cumple el criterio de cierre: **#54 puede cerrarse.**
