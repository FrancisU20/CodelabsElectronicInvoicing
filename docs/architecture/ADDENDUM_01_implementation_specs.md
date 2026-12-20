# Anexo 01 · Especificaciones de implementación

Este anexo precisa [la arquitectura v3.4](ARCHITECTURE_v3_4.md) y prevalece en los puntos que define.

## A1 · `payloadHash`

El hash se calcula sobre el modelo validado y normalizado. Los bytes HTTP, la cabecera `Idempotency-Key` y las demás cabeceras quedan fuera.

```text
{"v":1,"operation":…,"fiscalEnvironment":…,"issuerId":…,"body":<normalizedBody>}
```

- Los decimales entran como cadenas JSON. Se convierten a `Decimal` y se cuantizan a la escala del campo en el perfil XSD. Si exceden la escala se devuelve `400`. La salida es una cadena con la escala exacta, por ejemplo `"12.5"` se representa como `"12.50"`.
- Los números JSON son enteros. Un número no entero devuelve `400`.
- Las fechas se representan como `YYYY-MM-DD`.
- Las cadenas se normalizan a Unicode NFC sin recortar. Los espacios al inicio o al final devuelven `400`.
- Los campos opcionales ausentes y los que tengan valor `null` se omiten.
- Los arreglos conservan el orden y las claves de objeto se limitan a ASCII.

La serialización `c14n-v1` usa el siguiente formato.

```text
json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
```

Se almacena `"c14n-v1:" + sha256(bytes).hexdigest()` con el digest en minúsculas. Las pruebas verifican equivalencia entre escalas válidas, campos opcionales ausentes y nulos, claves reordenadas y Unicode NFC y NFD. Reordenar elementos de un arreglo cambia el hash. Hypothesis comprueba la estabilidad ante reordenamiento de claves.

## A2 · `admissionKey`

Se calcula el digest hexadecimal de SHA-256 sobre la serialización `c14n-v1` del arreglo JSON `[fiscalEnvironment, issuerId, clientId, operation, idempotencyKey]`. La clave de idempotencia es opaca. Debe contener de 1 a 255 caracteres ASCII imprimibles. Los valores fuera de ese contrato devuelven `400`.

## A3 · Identificadores

`documentId` individual, `batchId`, `attemptId`, `deliveryAttemptId`, `eventId` e `intentId` usan ULID canónico de 26 caracteres Crockford en mayúsculas.

Las filas de lote usan UUIDv5 en minúsculas con guiones. El namespace es fijo. El ULID canónico del lote y la posición intervienen en el nombre. La posición es un entero base 1 en decimal sin ceros a la izquierda.

```text
BATCH_ROW_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:codelabs:invoicing:batch-row:v1")
row_document_id = uuid.uuid5(BATCH_ROW_NAMESPACE, f"{batch_id}:{position}")
```

Las pruebas fijan vectores de referencia para tres pares de ULID y posición. El `deliveryRequestId` inicial usa el formato `initial-rev<n>`. La API acepta ambos formatos de `documentId` como cadenas opacas.

## A4 · Máquinas de estado

Ante una transición ausente de las tablas se emite la métrica `InvalidTransitionRejected`, se lanza `InvalidTransition` y se conserva el estado. Si un evento tardío implicaría retroceder, se registra y se conserva el estado.

### Estado fiscal

| Origen | Destinos permitidos |
|---|---|
| `ADMISSION_PENDING` | `ACCEPTED` por activación. `ABANDONED` es interno y corresponde a una decisión `ABANDONED` o `SUPERSEDED`. |
| `ACCEPTED` | `ORDER_HOLD`, `NUMBER_CLAIMED`, `CONFLICT`. |
| `ORDER_HOLD` | `NUMBER_CLAIMED`, `GAP_DECISION_REQUIRED`, `CONFLICT`. |
| `GAP_DECISION_REQUIRED` | `ORDER_HOLD` por `WAIT` o porque el secuencial anterior tomó el turno, `NUMBER_CLAIMED` por `SKIP_AND_CONTINUE` con turno, `CONFLICT`. |
| `NUMBER_CLAIMED` | `SIGNED`, `CONFLICT`. Si la firma falla, se registra `errorCode`, se emite `SigningBlocked` y se reintenta conservando el estado y el turno de la serie. `CONFLICT` desde este estado queda reservado para una causa que la arquitectura defina con su liberación del turno. |
| `SIGNED` | `SUBMITTING`. |
| `SUBMITTING` | `SUBMITTING` por R1 con `attemptId` nuevo, `SRI_RECEIVED`, `RETURNED`, `RECONCILING`. |
| `RECONCILING` | `SUBMITTING` solo por R1 o R3, `SRI_RECEIVED`, `RETURNED`, `AUTH_PENDING`, `AUTHORIZED`, `NOT_AUTHORIZED`. |
| `SRI_RECEIVED` | `AUTH_PENDING`, `AUTHORIZED`, `NOT_AUTHORIZED`, `RECONCILING`. |
| `AUTH_PENDING` | `AUTHORIZED`, `NOT_AUTHORIZED`, `RECONCILING`. |
| `RETURNED`, `NOT_AUTHORIZED` | `SIGNED` en la revisión n+1, únicamente mediante la operación de corrección con causal corregible. La corrección admite y activa la revisión mediante §4.1. Solo el dueño del turno concedido por un permiso vigente puede firmarla. Son terminales mientras no exista esa corrección. |
| `AUTHORIZED`, `CONFLICT`, `ABANDONED` | Terminales. |

### Turno de serie

El estado se deriva de los campos de `COUNTER`. `IDLE` puede pasar a `GAP_OPEN` al detectar el hueco o a `HELD` al tomar el turno. `GAP_OPEN` pasa a `HELD` si llega el número faltante y obtiene turno, o a `IDLE` por `SKIP_AND_CONTINUE`. `HELD` pasa a `IDLE` al registrar un resultado de recepción habilitante del intento vigente. `WAIT` conserva `GAP_OPEN` y reinicia la ventana en el documento. La resolución de salto pasa de `PREPARING` a `RECORDED` al confirmar el avance y la nueva intención. La preparación reserva el hash del ID antes del claim inmutable.

El 70 exclusivo verificado de §7.3 habilita la liberación condicional y el sondeo en la misma transacción. El documento permanece en `RECONCILING` sin retener el turno. El permiso, si existe, queda en `DONE` sin desplazar el cursor. El sondeo conserva plazos y alertas. Una evidencia anterior sin la marca de cotejo mantiene el tratamiento de incertidumbre.

### Permiso de turno

| Origen | Destino | Condición |
|---|---|---|
| `PENDING` | `HELD` | Versión vigente del contador, turno libre, `HEADER` en la revisión del permiso y claim inmutable del mismo documento. |
| `HELD` | `DONE` | Resultado habilitante del intento vigente y aplicación del cerco por revisión, versión e intento. El cursor y la última fecha se conservan. |

R1 conserva el permiso en `HELD` y renueva el intento. La incertidumbre conserva el turno conforme a §7.2. El permiso comparte `COUNTER` y la exclusión mutua con el turno ordinario.

### Estado de entrega por intento

| Origen | Destinos permitidos |
|---|---|
| `PENDING` | `SENT`, `UNCERTAIN`, `REJECTED`, `DEFERRED_QUOTA`, `SUPPRESSED`, `PHYSICAL_DELIVERY`. |
| `UNCERTAIN` | `SENT`, `DELIVERED`, `BOUNCED`, `COMPLAINED`, `POSSIBLE_DUPLICATE`. |
| `SENT` | `DELIVERED`, `DEFERRED`, `BOUNCED`, `COMPLAINED`. |
| `DEFERRED` | `DELIVERED`, `BOUNCED`. |
| `DELIVERED` | `COMPLAINED`. |
| `DEFERRED_QUOTA` | `PENDING` por recarga, `PHYSICAL_DELIVERY`. |
| `BOUNCED`, `SUPPRESSED` | `PHYSICAL_DELIVERY`. |
| `COMPLAINED`, `POSSIBLE_DUPLICATE`, `PHYSICAL_DELIVERY` | Terminales. |

### Intenciones

| Origen | Destinos permitidos |
|---|---|
| `PENDING` | `CLAIMED`. |
| `CLAIMED` | `PENDING` cuando vence `claimTimeout`, `PUBLISHED`. |
| `PUBLISHED` | `PUBLISHED` al republicar, con incremento de `publishCount`. `DONE` en la transacción del efecto. |

## A5 · Trazabilidad sin comentarios

Cada prueba de un comportamiento de arquitectura usa `@pytest.mark.arch("<sección>")`. El marcador se registra en `pyproject.toml`. Cada tarea actualiza la matriz [TRACEABILITY.md](TRACEABILITY.md), con las columnas Sección, Módulo o función, Pruebas y Tarea.
