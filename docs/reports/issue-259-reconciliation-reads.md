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

## Resultado real en dev Celcer

El 20 de diciembre de 2026 se aplicó el código de [2b78f19](https://github.com/FrancisU20/CodelabsElectronicInvoicing/commit/2b78f192274d727214eb499ffd7665612a867e38) tras aprobar [Quality](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/50658053906). La primera actualización de Stage 2 finalizó a las 17:44:42 UTC. La evaluación IAM permitió la consulta en la partición autorizada y denegó una partición de control ajena. La segunda actualización finalizó a las 17:46:37 UTC. Los eventos registraron un cambio de política y 15 actualizaciones de funciones. Se verificaron los paquetes, las seis fuentes habilitadas, los cinco destinos programados y las dos integraciones de API. Se mantuvieron los grupos y límites existentes.

### Primeros cinco minutos completos

Las sumas de CloudWatch incluyen un sondeo automático de autorización en cada ventana, 25 invocaciones del conciliador y 320 visitas de posición. Ninguna posición falló o se aplazó. El intervalo posterior incluye el arranque de la nueva versión. Se observaron cuatro registros de inicialización en los cinco informes de ejecución de su primer minuto.

| Ventana UTC | Lecturas tabla | Lecturas índice | Escrituras tabla | Duración acumulada Lambda, ms | Páginas |
|---|---:|---:|---:|---:|---:|
| 16:32–16:37 | 341 | 160 | 56 | 6.283,41 | 8 |
| 17:47–17:52 | 45 | 160 | 62 | 8.188,21 | 9 |

Las lecturas de tabla bajaron un 86,8 %. La duración acumulada aumentó un 30,3 % al incluir los arranques en frío. No hubo errores ni limitaciones de Lambda.

### Comparación sin el primer minuto

Se retiró el primer minuto de ambas ventanas. Se observaron las mismas 48 unidades de escritura de tabla, 20 invocaciones, un sondeo automático, seis páginas, 16 ejecuciones de grupo y 256 visitas en cada intervalo. Los cuatro grupos completaron 16 posiciones por ejecución. No hubo posiciones fallidas ni diferidas.

| Métrica | 16:33–16:37 UTC | 17:48–17:52 UTC | Reducción |
|---|---:|---:|---:|
| Unidades de lectura de tabla | 275 | 35 | 87,3 % |
| Unidades de lectura de GSI_DUE | 128 | 128 | 0 % |
| Unidades de lectura combinadas | 403 | 163 | 59,6 % |
| Duración acumulada del conciliador, ms | 5.075,38 | 3.354,86 | 33,9 % |

La diferencia de 240 unidades en cuatro minutos coincide con las 60 unidades por minuto previstas. La medición de baja actividad no certifica el comportamiento a volumen máximo. El costo facturado también depende de la actividad futura, descuentos y franquicias. A las 17:54 UTC las 33 alarmas seguían en OK y no se observaron mensajes en colas de fallos. No se emitieron comprobantes ni se cambiaron los sondeos del SRI.
