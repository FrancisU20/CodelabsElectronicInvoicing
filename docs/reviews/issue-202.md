# Revisión #202 · Autopublicación del despacho y reintento sin persistencia (H-R11 y H-R12)

**Dictamen:** Cambios requeridos
**Commit revisado:** `ceef1b4` (PR #204), sobre dev `81a51e0`

H-R11 queda aprobado. H-R12 está implementado tal como lo especifiqué, pero **mi especificación era insuficiente**: no cubre la secuencia real del turno 96. La corrección es pequeña y va en este mismo PR, antes del segundo despliegue.

## Verificación ejecutada

| Control | Resultado |
|---|---|
| `ruff check` y `ruff format --check` | Sin hallazgos. 858 archivos conformes |
| `mypy --strict src infra simulators tests` | Sin errores en 687 archivos |
| `pytest -m "not integration"` | 1.307 aprobadas, 37 excluidas. Coincide con el reporte |
| Síntesis frente a `81a51e0` | Siete plantillas idénticas. En cada Stage 2, código en 17 funciones y `RecursiveLoop` en `issue-interactive`, `issue-bulk` y `authorization-poller`. Sin altas, bajas ni IAM |

El reporte indica 856 archivos en el control de formato y yo obtengo 858. No afecta al resultado.

**Mutaciones reproducidas** sobre copias limpias de `git archive`, con origen de importación verificado y control positivo:

| Mutación | Resultado |
|---|---|
| Quitar `issue-interactive` | Detectada |
| Quitar `issue-bulk` | Detectada |
| Quitar `authorization-poller` | Detectada |
| Añadir `delivery-worker` | Detectada |
| Volver a exigir PUBLICATION_PENDING | Detectada |
| Quitar el límite de recepción | Detectada |
| Posponer también con acuse | Detectada |

Ninguna prueba local demuestra capacidad en AWS.

## H-R11 · Aprobado

- La constante contiene exactamente las seis funciones y la prueba fija el conjunto en dev, certificación y producción.
- Las lecturas L1 y L2 confirman la causa ([validación](stage-4-dev-recovery.md#validación-de-las-lecturas-l1-a-l6)).
- El ADR explica el motivo, los límites y la regla para consumidores nuevos. También advierte con acierto que acotar el ritmo no garantiza que una cadena termine.

## H-R12 · ¿Es suficiente? No

**Secuencia real del turno 96 (L3):**

| Recepción | Resultado | Visibilidad con el PR |
|---:|---|---|
| 1 | PUBLICATION_PENDING | 1–2 s |
| 2 | SOAP correcto, resultado archivado y choque al persistir | **360 s** |

Reproduje esa secuencia completa en local. En la segunda recepción, `ceef1b4` no acorta la espera. El documento termina bien en la tercera, sin repetir el SOAP, pero 360 s después y con el espacio del emisor retenido hasta que vence el lease.

**No es un caso raro.** El publicador envía el mensaje a SQS antes de confirmar la publicación en DynamoDB, así que una primera recepción en PUBLICATION_PENDING es parte del diseño. Cada vez que ocurre, H-R12 queda sin efecto para ese mensaje.

**Qué riesgo queda y cuál no:**
- **No hay riesgo fiscal.** El resultado archivado impide repetir el SOAP en todos los casos.
- **No hay bloqueo permanente.** Con H-R11, las demás series siguen esperando cupo hasta que vence el lease.
- **Sí hay pérdida de ritmo:** hasta 90 s para todo el emisor y 360 s para la serie en cada choque. En la ventana se registraron 3 conflictos para 59 eventos de feed. Con 9.520 documentos pendientes, la pérdida puede sumar horas.

**Por qué lo exijo antes del despliegue:** es el único caso observado en AWS, la corrección es de pocas líneas y evita un tercer despliegue.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 1 | Mayor (de mi especificación) | [intent_batch.py:57](../../src/invoicing/composition/intent_batch.py) | Un RETRY sin persistir en la segunda recepción espera 360 s si la primera fue PUBLICATION_PENDING. | Constante `SHORT_RETRY_RECEIVES = 2`. Un RETRY sin acuse acorta la visibilidad en las recepciones 1 y 2. PUBLICATION_PENDING la acorta solo en la 1, como hoy. Con `receive_count` nulo no se acorta. | `test_feed_conflict_after_pending_publication_resumes_without_resending` |
| 2 | Menor | [consumer_self_publication.md](../architecture/decisions/consumer_self_publication.md), «Reentrega del mismo mensaje», y `TRACEABILITY.md` | Describen el límite que se corrige. | Actualizar ambas descripciones y retirar la frase final sobre PUBLICATION_PENDING. | — |

**Forma probada** en una copia temporal, con `mypy --strict src` y `ruff` sin hallazgos:

```python
def _may_shorten(outcome: OutboxEffectOutcome, receive_count: int | None) -> bool:
    limit = SHORT_RETRY_RECEIVES if outcome == OutboxEffectOutcome.RETRY else 1
    return receive_count is not None and receive_count <= limit
```

La condición de `_record` queda en `if not acknowledged and _may_shorten(outcome, receive_count):`.

**Prueba nueva en `test_soap_dispatch.py`:**
1. Intención en CLAIMED y primera entrega: PUBLICATION_PENDING, un `postpone` y cero llamadas SOAP.
2. Intención en PUBLISHED, reloj +2 s y segunda entrega con el conflicto armado dentro de `receive`: estado archivado con ambos espacios retenidos y **segundo** `postpone` de 1 o 2 s.
3. Reloj +2 s y tercera entrega: SRI_RECEIVED, intención DONE, una sola llamada SOAP y ambos espacios libres.

`_deliver_bulk` necesita además el observador de la serie en el `Runtime` simulado.

**Pruebas que cambian, y solo estas:**
- `test_consume_shortens_visibility_of_a_first_unpersisted_retry`, de este PR: el caso `(2, False, False)` pasa a `(2, False, True)` y se añade `(3, False, False)`. Conviene renombrarla a `test_consume_shortens_visibility_of_early_unpersisted_retries`.
- `test_consume_retries_if_progress_was_not_persisted`, existente: usa la recepción 2 como caso sin acortamiento. Pasa a la recepción 3, en la llamada y en el campo esperado. Es una adaptación por el cambio de comportamiento, no un debilitamiento.
- `test_consume_shortens_visibility_of_a_first_pending_delivery` **no cambia**.

**Mutaciones:** repetir las tres de H-R12 y añadir estas, todas detectadas y con control positivo:
- `SHORT_RETRY_RECEIVES = 1`;
- `SHORT_RETRY_RECEIVES = 3`;
- aplicar el límite de 2 también a PUBLICATION_PENDING.

## Alternativas descartadas

- **Reintentar dentro de la misma invocación:** independiente de las recepciones, pero añade otro mecanismo para todos los consumidores.
- **Acortar tres o más recepciones:** dejaría menos margen antes de la DLQ ante un fallo prolongado. Con dos, un fallo permanente conserva tres esperas de 360 s, unos 18 minutos.
- **Liberar el espacio antes de confirmar:** resuelve el cupo, pero no la espera de la serie.

## Efecto sobre los demás consumidores

Mi revisión anterior no analizó que `consume` es compartido. El reporte lo señaló y lo comprobé:
- **Correo:** seguro. El reenvío y la incertidumbre se deciden con plazos absolutos desde el intento archivado (90 s y `retryAt`), no con el número de recepciones. Entregar antes no adelanta un segundo envío.
- **Importación y autorización:** seguras. Releen el estado y escriben con condición de versión.
- **Excepciones:** no cambian. Siguen esperando la visibilidad completa.

## Respuestas a las preguntas del reporte

**¿Es aceptable el límite para el segundo despliegue?** No. Hay que aplicar el hallazgo 1.

## Propuestas de cambio de arquitectura

Ninguna.

## Para Francisco

- **No fusionar #204 todavía.** Al recibir la corrección reviso solo los hallazgos 1 y 2 y sus efectos.
- El segundo despliegue sigue bloqueado hasta ese dictamen y tu frase de la quinta revisión.

# Segunda revisión · Hallazgos 1 y 2

**Dictamen:** Aprobado
**Commit revisado:** `bce0469` (PR #204), sobre dev `82c4a06`

**El PR #204 se puede fusionar a dev.** Con esto se cumple el requisito técnico del segundo despliegue. Desplegar sigue necesitando la autorización explícita de Francisco.

## Verificación ejecutada

| Control | Resultado |
|---|---|
| `ruff check` y `ruff format --check` | Sin hallazgos. 859 archivos conformes |
| `mypy --strict src infra simulators tests` | Sin errores en 687 archivos |
| `pytest -m "not integration"` | 1.309 aprobadas, 37 excluidas. Coincide con el reporte |
| Síntesis frente a `82c4a06` | Siete plantillas idénticas. En cada Stage 2, código en 17 funciones y `RecursiveLoop` en los tres consumidores. Sin altas, bajas ni IAM |
| Historial | `ceef1b4` es ancestro: sin reescritura |

Sin acceso a AWS. Ninguna prueba local demuestra capacidad en AWS.

## Hallazgo 1 · Cerrado

**Límites de visibilidad sin acuse:**

| Resultado | Recepción 1 | Recepción 2 | Recepción 3 o más |
|---|---|---|---|
| RETRY | 1–2 s | 1–2 s | Visibilidad de la cola |
| PUBLICATION_PENDING | 1–2 s | Visibilidad de la cola | Visibilidad de la cola |
| Excepción o sin contador | Visibilidad de la cola | Visibilidad de la cola | Visibilidad de la cola |

**Turno 96.** `test_feed_conflict_after_pending_publication_resumes_without_resending` recorre las tres entregas: publicación pendiente sin SOAP, conflicto con el resultado archivado y ambos espacios retenidos, y finalización con una sola llamada SOAP, intención DONE y ambos espacios libres. Es la misma secuencia que reproduje en la primera revisión.

**Pruebas existentes.** Solo se adaptaron las dos que indiqué. `test_consume_shortens_visibility_of_a_first_pending_delivery` no cambió.

**Mutaciones**, sobre copias limpias, con origen verificado y 42 de 42 casos en el control:

| Mutación | Fallos |
|---|---:|
| Solo PUBLICATION_PENDING en la primera recepción | 4 |
| Sin límite de recepción | 3 |
| Posponer también con acuse | 1 |
| `SHORT_RETRY_RECEIVES = 1` | 2 |
| `SHORT_RETRY_RECEIVES = 3` | 2 |
| Límite de dos también para PUBLICATION_PENDING | 1 |

Los fallos coinciden con los del reporte.

## Hallazgo 2 · Cerrado

El ADR y `TRACEABILITY.md` describen los límites por resultado, el motivo del segundo y los casos que conservan la visibilidad de la cola. La frase anterior sobre PUBLICATION_PENDING se retiró. Las pruebas citadas existen con esos nombres.

## Efectos del cambio

- **Correo, importación y autorización:** sin cambios respecto a la primera revisión. Los plazos de reenvío son absolutos y las escrituras, condicionales.
- **Copias duplicadas de una intención:** ahora gastan antes sus dos primeras recepciones. No llegan a la DLQ por esperar, porque las esperas fijas del despacho duran como mucho 90 s y a la copia le quedan tres recepciones separadas 360 s.
- **Fallo permanente:** llega a la DLQ tras cinco recepciones, en unos 18 minutos en vez de unos 24.

## Observación, no bloquea

Ninguna prueba de la suite cubre la recepción sin contador: hacer que acorte la espera en ese caso no rompe nada. SQS siempre envía ese atributo, así que no hay riesgo real. Se puede añadir un caso cuando se vuelva a tocar el archivo, sin abrir otro PR para ello.

## Condiciones del segundo despliegue

1. Este dictamen registrado en dev antes de fusionar #204.
2. #204 fusionado con Quality en verde. El SHA a desplegar solo puede diferir de `bce0469` en documentación.
3. Frase de Francisco: «Autorizo el segundo despliegue de dev, solo Stage 2, antes del cierre del lote, según la quinta revisión de stage-4-dev-recovery.md».
4. `issue-bulk` y `ReconcileDue` deshabilitados antes, durante y después.

**Diff esperado desde `4f88466`, comprobado en la síntesis de dev:**

| Recursos | Cambio |
|---|---|
| AdmissionSweepErrors, AdmissionSweepFailure, BulkBacklog, ReconcilePositionDeferred y `reconcilerThrottled` | Nuevos |
| BulkPressure, FeedWriteConflict y ReconcilerAsyncEventAge | Modificados |
| `reconciler` | Código, reserva de 4 a 6 y `RECONCILE_FANOUT` |
| `issue-interactive`, `issue-bulk` y `authorization-poller` | Código y `RecursiveLoop` |
| Otras 13 funciones | Código |
| Foundation, OIDC y simuladores | Sin cambios |

Cualquier otra diferencia detiene el despliegue.

H-R11 y H-R12 se cierran con evidencia de dev: una ventana sin muestras de `RecursiveInvocationsDropped` y el turno 96 en AUTHORIZED con una sola recepción fiscal.

El cierre de la recuperación, la política IAM, la escalera y P-15 siguen pendientes y sin autorizar.
