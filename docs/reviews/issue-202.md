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
