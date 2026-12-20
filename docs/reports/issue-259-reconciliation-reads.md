# #259 · Consumo del conciliador de dev Celcer

## Resumen

El conciliador comprueba 16 segmentos por carril en dos modos. Cada minuto se producían 64 lecturas fuertes individuales de control incluso con todos los segmentos vacíos. Los cuatro grupos pueden hacer una consulta fuerte cada uno y mantener la lectura individual como respaldo. Se conservan las 64 consultas al índice por minuto en reposo para distinguir las fechas de trabajo y las de vigilancia.

## Archivos

El [lector por grupo](../../src/invoicing/application/reconciliation_window.py) se crea en la [composición del conciliador](../../src/invoicing/composition/reconcile.py) solo en dev Celcer. La [política de acceso](../../infra/state_access.py) extiende Query del conciliador a una sola partición en la tabla de dev. Las dos síntesis mantienen los mismos 173 recursos. La primera solo incorpora el permiso y la segunda cambia el paquete común de 15 funciones y sus metadatos. Véase la [decisión de ventanas](../architecture/decisions/reconciliation_window.md).

## Invariantes de AGENTS.md tocados

Se mantienen el aislamiento de ambientes, la barrera de supresión y la idempotencia de efectos. La lectura de grupo no habilita escrituras incondicionales. El arrendamiento y el avance siguen condicionados por versión. No se alteran cuotas, circuitos, plazos de sondeo, alarmas ni series fiscales.

## Mediciones de referencia

CloudWatch en dev, 20 de diciembre de 2026. Las métricas de tabla e índice comprenden todos los consumidores del recurso. Duración acumulada de Lambda en milisegundos. Los dos intervalos incluyeron consultas automáticas de autorización.

| Ventana UTC | Lecturas de tabla | Lecturas del índice | Invocaciones | Duración | Errores y limitaciones |
|---|---:|---:|---:|---:|---:|
| 16:21–16:51 | 2.060 | 960 | 150 | 36.731,86 | 0 |
| 16:51–17:21 | 2.060 | 960 | 150 | 37.425,74 | 0 |

La consulta de las 27 posiciones existentes consumió una unidad de lectura fuerte. Con ese tamaño, cuatro consultas por minuto en lugar de 64 lecturas ahorrarían 2.592.000 unidades en 30 días sin relecturas. A [USD 0,125 por millón de lecturas en DynamoDB Standard bajo demanda en Virginia](https://aws.amazon.com/dynamodb/pricing/), representan USD 0,324 brutos al mes. El tamaño de la página y los conflictos pueden cambiar el ahorro. Esta estimación excluye Lambda y no equivale a la factura de la cuenta.

## Pruebas

`tests/acceptance/test_reconciliation_round.py` verifica una consulta por grupo y los dos horizontes de consulta al índice, incluso si la página de controles llega truncada o falla. `tests/acceptance/test_reconciliation_window.py` comprueba el cruce de minuto, dos intercalaciones de propietarios y los permisos. La revisión independiente reprodujo dos omisiones de turno y verificó su corrección y el límite de cuatro consultas con 251 claves.

| Control local | Resultado |
|---|---|
| Ruff y formato | All checks passed! · 983 files already formatted |
| mypy y revisión estricta | Success · 491 y 768 archivos |
| pytest sin integración | 1.730 aprobadas, 37 excluidas |
| Guard y QA de fábrica | Sin hallazgos y 1.730 pruebas aprobadas |
| Construcción | Distribución y wheel generados |

## Desviaciones de la arquitectura

Sin migración. Los eventos individuales y el resto de destinos conservan las lecturas existentes. El cambio se limita a la conciliación periódica de dev.

## Preguntas para el arquitecto

Ninguna pendiente para esta intervención. La respuesta del SRI y el ensayo de volumen entre emisores se siguen por separado.
