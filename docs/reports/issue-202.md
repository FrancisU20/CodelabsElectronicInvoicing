# #202 · Autopublicación y visibilidad de la primera recepción

## Resumen

Sobre dev `81a51e0`, el cambio `87b5dbe` aplica H-R11 y H-R12 de la [quinta revisión](../reviews/stage-4-dev-recovery.md#6-correcciones-antes-de-otra-ventana).
Solo seis funciones permiten el ciclo. Un mensaje sin acuse recibe visibilidad de 1–2 s únicamente en su primera recepción.
La regla compartida también alcanza importación y correo. Las excepciones conservan su manejo anterior.

## Archivos

| Archivo | Cambio |
|---|---|
| infra/stage2_functions.py | SELF_REDRIVING y selección de RecursiveLoop |
| src/invoicing/composition/intent_batch.py | Decisión por acuse y número de recepción |
| test_stage2.py, test_intent_batch.py, test_soap_dispatch.py | Siete casos en tres pruebas |
| [ADR](../architecture/decisions/consumer_self_publication.md) y [trazabilidad](../architecture/TRACEABILITY.md) | Límites y garantías |

## Invariantes de AGENTS.md tocados

| Regla | Garantía | Prueba |
|---|---|---|
| §8 | Lista exacta en dev, certificación y producción | test_only_self_redriving_functions_allow_recursive_loops |
| 13 y §8 | RETRY con versión modificada se confirma. Sin cambio solo se acorta la primera recepción | test_consume_shortens_visibility_of_a_first_unpersisted_retry |
| 4, 5 y §8 | Conflicto inyectado dentro de receive. SUBMITTING y SENDING con resultado, espacios retenidos y visibilidad breve. Dos segundos después SRI_RECEIVED, DONE, una llamada y ambos espacios libres | test_feed_conflict_after_reception_resumes_without_resending |

## Pruebas

Sin nueva acreditación P-xx. Datos sintéticos. Ninguna prueba local demuestra capacidad en AWS.

```text
uv run ruff check .
All checks passed!
uv run ruff format --check .
856 files already formatted
uv run mypy src
Success: no issues found in 456 source files
uv run mypy --strict src infra simulators tests
Success: no issues found in 687 source files
uv run pytest -m "not integration"
1307 passed, 37 deselected in 37.10s
```

Guard sin hallazgos. El perfil detectado de fab qa --unit-only seleccionó también integración. Sin configuración de aceptación, 27 casos fallaron en la precondición y 10 se omitieron. Al fijar PYTEST_ADDOPTS con el mismo filtro de pytest, fab confirmó 1.307 pruebas. No se habilitó integración en AWS.

### Mutaciones

Cada fila usó una extracción limpia de git archive del árbol preparado, PYTHONPATH de la copia, bytecode deshabilitado y rutas de importación verificadas. Antes de cada mutación pasó la base y una excepción deliberada interrumpió todos los casos correspondientes. Se restauró el contenido original para aplicar únicamente el cambio indicado.

| Mutación | Base verde | Control forzado | Fallos del mutante |
|---|---:|---:|---:|
| Retirar issue-interactive | 3 | 3 | 3 |
| Retirar issue-bulk | 3 | 3 | 3 |
| Retirar authorization-poller | 3 | 3 | 3 |
| Añadir delivery-worker | 3 | 3 | 3 |
| Exigir PUBLICATION_PENDING | 4 | 4 | 2 |
| Quitar el límite de primera recepción | 4 | 4 | 1 |
| Posponer también con acuse | 4 | 4 | 1 |

### Síntesis

CDK 2.1149.0 con targets de ejemplo y sin consultas externas. La base sintetizada tiene el mismo árbol Git que dev `81a51e0`. De diez plantillas, siete idénticas. En cada Stage 2 cambian Code y su ruta de activo en 17 funciones. Solo issue-interactive, issue-bulk y authorization-poller agregan RecursiveLoop Allow. Tras excluir esas diferencias, igualdad completa de las plantillas. Sin cambios de IAM, altas ni bajas.

## Desviaciones de la arquitectura

Ninguna. El control de concurrencia limita el ritmo. No garantiza que una cadena termine.

## Preguntas para el arquitecto

Las [lecturas L1–L6 del PR #203](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/203) sitúan el conflicto del turno 96 en la misma invocación que el RETRY de recepción 2. La primera ya tuvo PUBLICATION_PENDING. H-R12 deja intacta la espera de la segunda. ¿Es aceptable este límite para el segundo despliegue o se requiere ajustar el criterio? Se solicita dictamen sobre el PR y validación de las lecturas por separado.

## Pendiente para Francisco

Mantener el bloqueo del segundo despliegue hasta contar con ambos dictámenes y autorización explícita. Sin ventana, cambios de IAM ni intervención sobre los mensajes. El lote sigue abierto.
