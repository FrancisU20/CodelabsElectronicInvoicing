# #202 · Autopublicación y reintentos tempranos del despacho

## Resumen

Sobre dev `82c4a06`, el PR #204 corrige los hallazgos 1 y 2 del [dictamen sobre ceef1b4](../reviews/issue-202.md). Se conserva la lista de seis funciones de H-R11. El [turno 96 de L3](../reviews/stage-4-dev-recovery.md#l3--turno-96) motivó ampliar la visibilidad breve de H-R12 al RETRY sin acuse de la segunda recepción.

## Archivos

| Archivo | Cambio |
|---|---|
| src/invoicing/composition/intent_batch.py | SHORT_RETRY_RECEIVES y _may_shorten según el resultado y la recepción |
| tests/unit/composition/test_intent_batch.py | Límite de RETRY en 2 y control de visibilidad normal en 3 |
| tests/acceptance/test_soap_dispatch.py | Observador de la serie y secuencia de tres entregas |
| [ADR](../architecture/decisions/consumer_self_publication.md) y [trazabilidad](../architecture/TRACEABILITY.md) | Límites por resultado y recuperación del intento archivado |

## Invariantes de AGENTS.md tocados

| Regla | Garantía | Prueba |
|---|---|---|
| 13, §8 | RETRY sin persistencia acorta la visibilidad en 1 y 2. En 3 se mantiene la espera normal. Un cambio de versión permite confirmar | test_consume_shortens_visibility_of_early_unpersisted_retries, test_consume_retries_if_progress_was_not_persisted |
| 13, §8 | PUBLICATION_PENDING solo acorta en 1 | test_consume_shortens_visibility_of_a_first_pending_delivery, sin cambios |
| 4, 5, §7.3 y §8 | Resultado archivado aplicado una vez y espacios liberados por propietario | test_feed_conflict_after_pending_publication_resumes_without_resending, test_feed_conflict_after_reception_resumes_without_resending |

## Pruebas

La nueva prueba falló sobre `ceef1b4` al registrar un solo postpone. Con la corrección verifica la secuencia siguiente con reloj sintético.

| Recepción | Hecho comprobado |
|---|---|
| 1 | CLAIMED, publicación pendiente, visibilidad de 1–2 s y cero llamadas SOAP |
| 2, +2 s | PUBLISHED, conflicto armado dentro de receive, resultado archivado, SUBMITTING y SENDING, ambos espacios retenidos y segundo postpone de 1–2 s |
| 3, +2 s | SRI_RECEIVED y DONE, una sola llamada SOAP en total y ambos espacios libres |

El consumidor compartido aplica los mismos límites a despacho, autorización, importación y correo. Se conservan las condiciones de versión, los plazos de envío y la gestión de excepciones. Sin contador se conserva la visibilidad original, comprobado directamente para todos los resultados. La entrega posterior a una espera breve puede demorarse. Sin nueva acreditación P-xx. Ninguna prueba local demuestra capacidad en AWS.

```text
uv run ruff check .
All checks passed!
uv run ruff format --check .
859 files already formatted
uv run mypy src
Success: no issues found in 456 source files
uv run mypy --strict src infra simulators tests
Success: no issues found in 687 source files
uv run pytest -m "not integration"
1309 passed, 37 deselected in 39.76s
```

### Mutaciones de H-R12

Cada fila usó una extracción limpia de git archive del árbol preparado, PYTHONPATH de la copia, bytecode deshabilitado y origen del módulo verificado. Los diez casos pasaron antes de cada mutación. Una excepción deliberada hizo fallar los diez en cada copia. Cada mutante partió del contenido original sin la excepción.

| Mutación | Casos que fallaron de 10 |
|---|---:|
| Exigir solo PUBLICATION_PENDING en la primera recepción | 4 |
| Eliminar el límite de recepción | 3 |
| Posponer también con acuse | 1 |
| SHORT_RETRY_RECEIVES = 1 | 2 |
| SHORT_RETRY_RECEIVES = 3 | 2 |
| Aplicar el límite de dos también a PUBLICATION_PENDING | 1 |

Las cuatro mutaciones de infraestructura de H-R11 constan en el [primer dictamen](../reviews/issue-202.md#verificación-ejecutada). La corrección actual no modifica infraestructura.

### Síntesis

CDK 2.1149.0 con destinos sintéticos y sin consultas de contexto. La base sintetizada tiene el mismo árbol Git que dev `82c4a06`. Siete plantillas idénticas de diez. En cada Stage 2 cambian Code y su ruta de activo en 17 funciones. Solo issue-interactive, issue-bulk y authorization-poller agregan RecursiveLoop Allow. Al normalizar esas diferencias las plantillas coinciden íntegramente. Sin altas, bajas ni IAM.

## Desviaciones de la arquitectura

Ninguna. Se conservan las reservas, la política de DLQ y el resultado inmutable previo a la finalización.

## Preguntas para el arquitecto

¿Quedan resueltos los hallazgos 1 y 2 y sus efectos en los consumidores compartidos?

## Pendiente para Francisco

El PR permanece abierto para segunda revisión. El segundo despliegue requiere dictamen favorable y autorización explícita. La recuperación del lote sigue abierta.
