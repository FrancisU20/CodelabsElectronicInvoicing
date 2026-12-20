# #259 · Carga simultánea de cuatro empresas en dev local

## Resumen

El punto 10 combina admisión, importación, adjudicación, firma, recepción, consulta y cierre para 20 lotes simultáneos. Cada una de las cuatro empresas envía cinco lotes de 500 facturas y 400 ventas individuales. La carga por escenario suma 10.000 filas masivas y 1.600 ventas de caja.

Se usó origin/dev `beaed3d` con la [corrección de recepción de caja del punto 9](issue-259-checkout-dispatch.md). El ensayo se limita al equipo local. Cada ejecución parte de almacenes nuevos, certificados sintéticos y SOAP controlado en ambiente fiscal 1. No hay despliegue, llamadas al SRI, correo ni uso de recursos de AWS.

El caso con 12 códigos 70 reveló una espera de 8.076 segundos virtuales. La prioridad por vencimiento dentro del emisor la redujo a 118 segundos en las dos repeticiones con la espera calibrada. La saturación masiva aún genera reintentos internos y una ráfaga de caja puede tardar hasta 840 segundos en salir en estos ensayos.

## Archivos

| Referencia | Uso |
|---|---|
| [Carga multiempresa](../../tests/acceptance/multi_issuer_load.py) | Cuatro emisores, grupos de recuperación, dos importadores y p95 inclusivo |
| [Firma](../../tests/acceptance/test_sign_invoice.py) y [autorización](../../tests/fakes/authorized_document.py) | Clave, XSD, certificado, firma, respuestas SOAP y consultas |
| [Limitador](../../src/invoicing/application/dispatch/soap_limiter.py) y [esperas](../../src/invoicing/application/dispatch/soap_fairness.py) | Tasas de certificación con aislamiento activo y plazos del punto 9 |
| [Permiso](../../src/invoicing/application/dispatch/dispatch_permit.py) y [consulta](../../src/invoicing/application/authorization/authorization_poller.py) | Vencimiento original, espera local y alertas por incertidumbre |
| [Pruebas del limitador](../../tests/unit/test_soap_limiter.py) y [consulta](../../tests/acceptance/test_authorization_poller.py) | Intercalación de escrituras, desempate, caducidad, estado y alertas |
| [ADR 014](../architecture/decisions/multi_issuer_capacity.md) y [trazabilidad](../architecture/TRACEABILITY.md) | Decisión de prioridad, compatibilidad y cobertura |
| [Turnos](../../src/invoicing/application/series/series_turns.py) y [coordinación masiva](../../docs/architecture/decisions/bulk_turns.md) | Diferencia entre la espera del siguiente número y la espera de cupo SOAP |
| [Criterios de presión](../../tests/acceptance/bulk_ladder.py) | Referencia para las métricas locales de carga y su comparación |

El controlador temporal del punto 9 se amplió fuera del código de producto. Las mediciones siguientes describen los insumos y comprobaciones para repetir el ejercicio. Los resultados de referencia preceden al cambio de prioridad de consulta. Los controles posteriores se presentan por separado.

## Invariantes de AGENTS.md tocados

| # | Comprobación |
|---|---|
| 1, 2 y 13 | Solapamiento de las 20 solicitudes, 202 por lote, repetición con el mismo identificador, una solicitud adicional rechazada por emisor y saldo sin cambios |
| 3, 4 y 6 | Secuenciales por serie, intentos y evidencias, contenido firmado, una recepción por clave y cursores finales |
| 5 y 7 | Sin reemisión para resolver una clave en procesamiento. Contexto fijado a certificación |
| 9 y 10 | Feed consecutivo, una autorización por documento y pertenencia al emisor y cliente. Reporte agregado sin datos de contribuyentes |

## Pruebas

Cobertura parcial de P-09, P-14 y P-15. Cada empresa usa el mismo rango numérico y las mismas referencias externas que las otras. El punto de emisión 001 contiene lotes y el 002 corresponde a caja. Las dos series parten del secuencial 1.042. El saldo máximo por emisor es 2.500 filas y cinco lotes abiertos. El tope por operación es de dos inicios por segundo, uno como máximo para masivo. Recepción y consulta tienen presupuestos independientes. Los resultados no describen caja y carga masiva sobre una única serie.

- En ráfaga, cada empresa admitió 200 ventas mientras los importadores materializaban las filas. Se verificó que las 800 admisiones ocurrieran entre la primera y la última fila importada. El reloj de despacho arrancó con esas ventas juntas. Después entraron cuatro ventas cada 50 segundos desde el segundo 20.
- En distribución uniforme, cada empresa emitió una venta cada 25 segundos desde el segundo 20 durante el despacho. Se conservó el mismo total de facturas.
- En los dos escenarios se sincronizaron las solicitudes de lote después de crear sus anclas. Se repitió cada solicitud con la misma identidad de transporte. Se intentó una fila adicional en un sexto lote por cada empresa con el saldo completo. Las cuatro respuestas fueron 429 con `Retry-After` de 60 segundos. La caja siguió disponible. La comprobación del saldo final exigió cero filas y cero lotes abiertos.

### Referencia por empresa antes de corregir la consulta

La admisión mide el tiempo monotónico local del manejador HTTP hasta el 202. El envío mide segundos virtuales desde la venta hasta el inicio de recepción. El controlador respeta los retrasos del publicador y las respuestas SOAP son inmediatas. Los tiempos locales varían con la carga del equipo. El reloj virtual excluye el tiempo de importación y el procesamiento posterior de los RIDE.

| Empresa | p95 de admisión en ráfaga al importar / despachar, ms | p95 de admisión distribuida, ms | Espera p95 / máxima en ráfaga, s | Espera p95 / máxima distribuida, s |
|---|---:|---:|---:|---:|
| A | 0,459 / 1,587 | 2,175 | 747,2 / 820 | 0 / 5 |
| B | 0,429 / 1,332 | 1,871 | 748,2 / 821 | 2 / 4 |
| C | 0,412 / 1,230 | 2,084 | 749,2 / 822 | 3 / 5 |
| D | 0,407 / 1,272 | 1,837 | 746,2 / 819 | 4 / 5 |

Los dos escenarios alcanzaron 11.600 autorizaciones sintéticas cada uno. El intervalo máximo entre turnos masivos consecutivos de la misma empresa fue de cuatro segundos tanto en recepción como en autorización. Con ráfaga los primeros envíos masivos ocurrieron en los segundos 1 a 4 y los últimos en 9.997 a 10.000. Con caja distribuida, en 0 a 3 y 9.996 a 9.999. La última autorización se registró en los segundos 10.005 y 10.004, respectivamente. Cada empresa recibió 23.016 eventos consecutivos con ráfaga y 22.799 con distribución uniforme.

En la ráfaga salieron dos ventas en el segundo cero. Con el cupo compartido, las otras 798 necesitaban como mínimo 798 segundos en ese escenario. El último envío ocurrió en el segundo 822. Hubo 24 ventanas vacías con ventas pendientes. Con la mitad del volumen en el punto 9 hubo 15 ventanas vacías y el último envío fue en el segundo 413. El mayor intervalo entre ventas de una empresa durante la ráfaga fue de seis segundos.

### Trabajo interno

| Indicador | Punto 9 con ráfaga | Punto 10 con ráfaga | Punto 9 distribuido | Punto 10 distribuido |
|---|---:|---:|---:|---:|
| Mensajes de emisión y consulta por 1.000 documentos | 7.305,52 | 7.606,98 | 6.831,72 | 6.879,31 |
| Mensajes de emisión por fila masiva | 6,081 | 6,134 | 6,080 | 6,134 |
| Mensajes de emisión por venta de caja | 7,711 | 9,561 | 4,281 | 4,289 |
| Esperas de caja por cupo por 1.000 ventas | 2.060 | 2.048,75 | 1.281,25 | 1.288,75 |
| Reintentos de caja en ORDER_HOLD por 1.000 ventas | 2.111,25 | 3.970 | 0 | 0 |

Con ráfaga se consumieron 88.241 mensajes de emisión y consulta, frente a 79.800 con distribución uniforme. Quedan fuera importación, entrega y conciliación. El crecimiento normalizado del tráfico masivo respecto al punto 9 fue inferior al 1 %. Para caja en ráfaga fue del 24 %. La espera por cupo de recepción apenas cambió por venta. El crecimiento se concentró en el tiempo de espera por secuencial.

En la ráfaga de 800 ventas hubo 9.630 reintentos internos de caja durante el ensayo. De ellos, 6.352 correspondieron a `ORDER_HOLD` y 3.278 a espera de cupo. El turno de cada serie se conserva hasta tener un resultado de recepción. `SeriesTurns._wait` vuelve a comprobar el orden al vencer 60 segundos. `guarded_hold` limita la delegación a filas contiguas del mismo lote. En caja, las ventas que esperan detrás de muchos números anteriores repiten la comprobación aun cuando `ReleaseSeriesTurn` también despierta al sucesor al avanzar. El volumen de reintentos internos no equivale a retransmisiones fiscales.

Las llamadas al almacén se contaron después de importar y hasta la última autorización, incluidas las lecturas del diagnóstico. Se observaron 1.125.633 lecturas fuertes y 382.118 transacciones solicitadas en ráfaga, frente a 1.082.573 y 357.893 con distribución uniforme. Son llamadas en memoria. El costo por 1.000 comprobantes requiere tamaño de registros, unidades consumidas, solicitudes y duración observadas en AWS.

### Controles de caja y artefactos

En otro control se repartieron las 800 ventas iniciales en dos grupos de 400, al inicio y en el segundo 5.000. Se mantuvieron las otras 800 ventas y las 10.000 filas masivas. La espera máxima bajó de 822 a 411 segundos virtuales. Los reintentos por orden bajaron de 6.352 a 3.344 y los mensajes totales de 88.241 a 85.229. Las 3.278 esperas por cupo se mantuvieron. Se observaron 2.480 intervalos de 60 segundos entre comprobaciones de orden. Repartir las llegadas sirve cuando el ERP tiene flexibilidad para hacerlo. La API sigue aceptando la ráfaga completa.

En los dos controles originales sin fallos se comprobaron 11.600 documentos por escenario. Se validaron el XML de factura contra XSD, el certificado del emisor y la firma XAdES. Se cotejaron los bytes enviados y el XML incluido en la autorización por su forma canónica, la firma del XML incluido, la huella del archivo, el RIDE y la clave leída del PDF. Cada clave tuvo un par de evidencias de recepción. Se verificaron los eventos de cada empresa, los dos cursores de serie y el cierre de los saldos. Los controles adicionales con código 70 repitieron la comprobación detallada de XML y RIDE para las 12 claves afectadas. La firma, las recepciones únicas y el estado terminal se contaron para toda la carga.

### Código 70 y causa de la espera

En la ráfaga se devolvió código 70 con clave coincidente en las filas masivas 500 y 501 y en la segunda venta de cada empresa. El adaptador de recepción leyó la respuesta SOAP controlada para las 12 claves. Se entregaron dos consultas sin coincidencia y se autorizó la tercera con la clave original. El reloj usa primera consulta a los cinco segundos e intervalos base de 30 y 60 segundos, sin dispersión de la respuesta simulada. El mínimo teórico de este caso es de 95 segundos desde recepción. La aleatoriedad de las esperas de cupo se mantuvo activa.

En los 12 casos se envió el número siguiente de la misma serie antes de resolver la clave pendiente. Se usaron ocho series distintas. Una fila masiva en posición 500 tardó 8.076 segundos desde recepción hasta autorización. El turno del emisor avanzaba, pero una consulta recién llegada del mismo emisor podía tomar el cupo de la que ya había vencido. La demora se reprodujo sin indisponibilidad externa.

En un control del limitador con 500 documentos y cuatro emisores alternados, se programó una consulta inicial por segundo y dos consultas adicionales para cada una de las ocho posiciones con índice 40 a 47. La mayor demora desde el vencimiento de una consulta bajó de 440 a 19 segundos. Los reintentos locales aumentaron de 2.370 a 2.690. Esta medición tiene un origen temporal diferente al de la espera de recepción a autorización.

### Corrección y calibración

La prioridad se registra dentro del turno de empresa, por operación y carril, usando el vencimiento de la consulta y la huella de documento y revisión. Se reutiliza la fila `FAIRNESS` con escritura condicional. Si otra consulta actualiza su versión al inscribir una prioridad, se relee y se recalcula una vez. La prioridad del primero que llega decide los empates y caduca tras seis segundos sin renovación. El candidato anterior puede leer los pares de emisor y vencimiento sin conocer los nuevos atributos. La prueba de compatibilidad incluyó el adaptador de serialización y la invalidación de una prioridad al cambiar la caducidad.

La espera por cupo conserva el estado fiscal. Una factura recibida sigue pendiente de consulta sin alertas por falta de cupo. Una factura con incertidumbre previa conserva las alertas al cumplirse una y 24 horas. Un circuito abierto conserva su propio plazo. Los rechazos del limitador no incrementan el contador de consultas fiscales.

| Variante exploratoria con 12 códigos 70 | Máximo masivo desde recepción, s | Máximo caja desde recepción, s | Reintentos internos de autorización |
|---|---:|---:|---:|
| Prioridad con espera anterior de caja | 118 | 309 | 116.874 |
| Prioridad y espera de dos segundos en 1 de 16 resultados de caja | 118 | 103 | 77.625 |
| Prioridad y espera de dos segundos en 1 de 64 resultados de caja | 118 | 100 | 65.505 |

La última variante favorece la siguiente ventana de consulta de caja cuando hay saturación. Se mantiene la espera de recepción del punto 9. Se eligió la ponderación por el menor trabajo interno observado en estas ejecuciones. No es un óptimo demostrado. El orden de retorno y la dispersión aleatoria afectan el resultado.

### Sensibilidad al ritmo de llegada

Se aisló la operación de consulta masiva para distinguir el efecto de la tasa de llegada del orden entre empresas. Con cuatro emisores alternados se generaron 10.000 primeras consultas, una por segundo, y se agregaron dos consultas para cada uno de los ocho índices 1.996 a 2.003. Los 16 trabajos adicionales llegan a un carril que ya utiliza todo su cupo.

| Control del limitador masivo | Consultas atendidas | Reintentos de cupo | Mayor demora desde vencimiento | Último segundo |
|---|---:|---:|---:|---:|
| Llegadas sin pausa | 10.016 | 53.612 | 19 s | 10.022 |
| 16 ventanas sin nuevas llegadas, una cada 50 desde el índice 2.050 | 10.016 | 9.818 | 21 s | 10.021 |

Las ventanas libres permitieron absorber la demanda adicional con menos reintentos y dos segundos más de demora máxima por vencimiento. Es un diagnóstico aislado. No se introdujeron pausas en recepción ni se cambió el ritmo de las series. Conviene medir el costo de reprogramar intenciones durante la saturación antes de decidir otro cambio.

### Repetición sin fallos externos

| Indicador | Ráfaga de 800 y ventas posteriores | Ventas distribuidas |
|---|---:|---:|
| Autorizaciones sintéticas | 11.600 | 11.600 |
| Mayor p95 de admisión de caja por empresa, ms locales | 14,829 | 6,649 |
| Máximo de caja hasta envío, s virtuales | 827 | 5 |
| Máximo de envío a autorización, s virtuales | 5 | 5 |
| Mayor intervalo entre envíos masivos de la misma empresa, s | 4 | 4 |
| Mayor intervalo entre autorizaciones masivas de la misma empresa, s | 4 | 4 |
| Reintentos internos de consulta | 0 | 0 |
| Mensajes de emisión y consulta por 1.000 documentos | 7.612,67 | 6.879,14 |
| Reintentos por orden de caja | 6.389 | 0 |

Las dos ejecuciones terminaron con cuatro saldos a cero y 20 lotes cerrados cada una. El p95 por empresa se calculó sobre las 400 ventas de cada una. El mayor p95 durante la importación en ráfaga fue 26,28 ms. Las pruebas compartieron el equipo con otras verificaciones. El tiempo hasta el 202 cumple el objetivo local de un segundo. La diferencia de cinco segundos entre el máximo de envío original y la repetición de la ráfaga coincide con cinco ventanas vacías adicionales. El control distribuido mantuvo su máximo. Las dos repeticiones sin fallo terminaron sin entrar en conciliación. La última corrección para las alertas de facturas ya en conciliación se validó por separado y en la nueva ejecución con 70.

### Repetición con 12 códigos 70

| Medida | Referencia | Prioridad y espera calibrada | Con alertas revisadas |
|---|---:|---:|---:|
| Autorizaciones sintéticas | 11.600 | 11.600 | 11.600 |
| Claves con 70 resueltas al tercer intento de consulta | 12 | 12 | 12 |
| Intervalo hasta enviar el siguiente secuencial, s | 4–5 | 4 | 4 |
| Mayor espera de las 12 desde recepción hasta autorización, s | 8.076 | 118 | 118 |
| Mayor intervalo entre autorizaciones masivas por emisor, s | 64 | 12 | 12 |
| Última autorización, segundo virtual | 10.073 | 10.022 | 10.022 |
| Inicios de recepción / consulta SOAP controlados | 11.600 / 11.624 | 11.600 / 11.624 | 11.600 / 11.624 |
| Reintentos internos de autorización masiva | 65.604 | 63.593 | 63.593 |
| Reintentos internos de autorización de caja | 6.968 | 1.321 | 337 |
| Reintentos internos de autorización totales | 72.572 | 64.914 | 63.930 |
| Mensajes de emisión y consulta por 1.000 documentos | 13.860,69 | 13.200,52 | 13.135 |
| Lecturas fuertes locales | 1.701.716 | 1.643.709 | 1.637.966 |
| Transacciones solicitadas | 620.103 | 609.185 | 606.536 |
| Espera máxima de caja hasta envío, s | 821 | 819 | 840 |

En la última ejecución, las cuatro ventas con 70 se resolvieron en 98 a 100 segundos virtuales. Las cuatro filas 500 tardaron 110 segundos y las cuatro filas 501 tardaron 118. El máximo cayó un 98,5 % respecto de la referencia. Se comprobaron 11.600 firmas generadas y una única recepción por clave. Los 12 casos avanzaron con la clave original y su XML y RIDE verificados. Se mantuvieron los topes de cada operación, el máximo de cuatro segundos entre envíos masivos por empresa y un único evento de autorización por documento. Los 20 lotes cerraron. Ningún documento quedó en otra empresa.

La carga final registró 42 ventanas vacías durante la ráfaga y 6.516 reintentos por secuencial de caja. El mayor p95 de admisión por empresa fue 12,497 ms. La variación entre ejecuciones impide atribuir la diferencia de tráfico al ajuste de alertas. Los 63.930 reintentos internos incluyen la reprogramación tras una consulta sin coincidencia y las esperas de cupo. Solo hubo 24 consultas SOAP adicionales.

La repetición en ráfaga sin fallos recuperó una admisión mediante GET al inicio. En el último escenario con código 70 se recuperaron dos por GET, en los segundos 0 y 1.620. El controlador consulta las ventas que siguen en `ADMISSION_PENDING` tras el 202. El número que acompaña al registro de recuperación indica el segundo virtual. No se repitió la admisión. Se reprodujo por separado la colisión del feed del punto 9 y se comprobaron dos lecturas con una intención por venta. Sin GET se volvió a verificar la recuperación por monitor en el minuto 3 y por conciliación en el minuto 15 en controles independientes. La causa concreta de las tres admisiones pendientes en las ejecuciones grandes queda sin traza y su recuperación sin GET solo se acreditó en los controles.

La fila de prioridad requiere más espacio. Con cuatro emisores en ambos carriles, las huellas por sí solas pueden ocupar 1.536 bytes. Los cambios parciales de una escritura no miden el tamaño total de la fila. Se deben comparar unidades y duración facturadas antes de concluir que hay ahorro.

### Validación local

- `uv run ruff check .` y `uv run ruff format --check .` sin hallazgos, 985 archivos formateados correctamente.
- `uv run mypy src` sin errores en 491 archivos y `uv run --locked mypy src infra simulators tests` sin errores en 768.
- `uv run pytest -m "not integration"` aprobó 1.734 pruebas y excluyó 37 de integración. Las 75 pruebas dirigidas del limitador y de autorización pasaron.
- `fab guard --target origin/dev` sin hallazgos y `fab qa --unit-only` con el mismo filtro confirmó 1.734 pruebas.
- `uv build --offline` generó el paquete y la distribución fuente. Se cotejaron los cuatro módulos modificados dentro del paquete. La síntesis local de CDK con los destinos de ejemplo y `--no-lookups` fue satisfactoria.
- Revisión independiente de la colisión de versión, conservación de alertas y recuperación de cupo. En ambos carriles, al recuperar el cupo se completó una sola consulta sin reenvío. Se verificaron alertas a una y 24 horas en conciliación y ninguna por saturación de una factura recibida.

## Desviaciones de la arquitectura

Ninguna respecto de ADR 014 para este cambio. El controlador temporal combina admisiones concurrentes con consumo de mensajes por vencimiento en memoria. No reproduce latencia de red, concurrencia real de Lambda, entrega de SQS ni las colisiones de DynamoDB a escala. Se inyectó una carrera de versión en una prueba específica. Los controles de carga cubren el comportamiento local y dejan sin medir DLQ, redrives, throttling y unidades reales de AWS.

## Preguntas para el arquitecto

Ninguna abierta para la corrección de prioridad. El diagnóstico de ritmo de llegada queda como evidencia para evaluar costos.

## Pendiente para Francisco

El cambio permanece local en la rama `fix/issue-259-checkout-dispatch`. La comparación de costo por 1.000 terminales corresponde al punto 11. El contraste fiscal requiere una ventana autorizada en dev con los emisores y series habilitados. No se ejecutó una carga contra Celcer ni se modificó producción.
