# #259 · Costo por volumen en dev Celcer

## Resumen

El punto 11 queda parcial. La diferencia estimada en operaciones de DynamoDB entre la ventana del lote de #77 y una referencia posterior de igual duración fue **USD 0,09787**. Las escrituras explican el 91,9 % de esa diferencia. El total facturado por 1.000 terminales sigue indeterminado. Los ajustes de los puntos 9 y 10 y el filtro del punto 11 se desplegaron en dev. Celcer autorizó la factura individual y el volumen se probó en local. En la muestra de 2.320 comprobantes el filtro descartó un 90,45 % de los cambios registrados. Su efecto económico queda por medir en dev.

## Archivos y fuentes

- [Campaña #77](issue-77-dev-celcer.md) para la identidad del lote, los cortes de recepción y autorización, los cambios de versión y las tarifas históricas usadas en la estimación.
- [Criterios H7](T4.27.md), [LoadCost](../../tests/integration/load_cost.py) e [IdleCost](../../tests/integration/idle_cost.py) para separar cantidades, tarifas, terminales y costos de fondo.
- [Configuración de Streams](../../infra/stage2_stack.py), [consumidor](../../src/invoicing/composition/outbox.py) y [generación de RIDE](../../src/invoicing/application/delivery/delivery_source.py) para interpretar el trabajo observado.

## Invariantes de AGENTS.md tocados

Se verificó por STS la cuenta de dev contra el inventario privado. En la medición inicial se consultaron solo inventario, métricas agregadas, contadores y facturación de dev. No se leyeron documentos fiscales ni contenidos de logs, ni se usó la API fiscal, Cognito, la cuenta pagadora o producción. Sin retransmisión, despliegue ni cambios de recursos. Se preservan la separación de ambientes, la identidad de cada intención y revisión, la proyección de eventos, las alertas y la recuperación.

## Pruebas y medición

### Ventanas del 20 de diciembre de 2026 en UTC

Se usó CloudWatch GetMetricStatistics con suma por minuto, inicio incluido y fin excluido. Se cotejaron dos extracciones de las mismas 69 series entre las 04:50 y las 19:00. Tras normalizar las marcas de tiempo de Ecuador a UTC coincidieron los 26.636 puntos. El inventario abarca 15 funciones del servicio, sus grupos de logs y cinco colas de trabajo. Se excluyeron las colas de fallos. En DynamoDB se comprobaron el modo bajo demanda, la tabla de Celcer y GSI_DUE. Para cada una de las cuatro series de capacidad se exigieron 35 muestras en cada ventana. En los demás servicios se sumaron las observaciones publicadas.

El intervalo activo cubre la solicitud del lote de 500 y su último envío. En el corte documentado de las 05:34:45 había 498 autorizadas y dos en conciliación. El lote atravesó actualizaciones del servicio a las 05:11 y 05:28. El intervalo de referencia fue el primero desde las 05:40 con las cuatro series de capacidad completas y sin invocaciones observadas fuera de conciliación, custodia, publicación y consulta. Hubo cuatro invocaciones de consulta durante esa referencia. Representa actividad de fondo con pendientes. No acredita reposo puro.

| Medida | Carga 05:00–05:35 | Referencia 06:38–07:13 |
|---|---:|---:|
| Unidades de lectura de tabla / índice | 64.647 / 576 | 1.276 / 560 |
| Unidades de escritura de tabla / índice | 122.978 / 21.417 | 448 / 36 |
| Operaciones de DynamoDB, USD estimados | 0,09839975 | 0,00053200 |
| Invocaciones Lambda | 18.509 | 268 |
| Duración Lambda acumulada, segundos | 2.096,178 | 38,427 |
| Mensajes SQS enviados / recibidos / eliminados | 3.569 / 3.977 / 3.567 | 4 / 4 / 4 |
| Recepciones SQS vacías | 2.338 | 1.467 |
| Bytes de entrada en los grupos de logs | 10.541.518 | 135.263 |

Se aplicaron exclusivamente los valores históricos del [reporte de #77](issue-77-dev-celcer.md#consumo-y-alarmas-de-la-campaña), USD 0,125 por millón de unidades de lectura y USD 0,625 por millón de escritura. La diferencia comprende 63.387 lecturas y 143.911 escrituras, equivalentes a USD 0,007923375 y USD 0,089944375 respectivamente. El corte anterior registró 572,5 lecturas de índice frente a 576 en ambas extracciones actuales. La diferencia de 3,5 unidades deja el subtotal redondeado a cinco decimales en USD 0,09840. Se desconoce la causa de esa diferencia.

Como control de sensibilidad se revisaron 57 ventanas solapadas de 35 minutos con el mismo criterio y comienzos entre 05:40 y 15:00. El subtotal de fondo osciló entre USD 0,000511 y USD 0,000562125. Las ventanas se solapan y no constituyen muestras independientes. En dos intervalos de cinco minutos posteriores a la actualización de las 05:29, de 05:30 a 05:35 y de 06:40 a 06:45, la diferencia de DynamoDB fue de USD 0,018291125. Esos cinco minutos cubren solo la cola final del lote.

### Facturación y estado del lote

Al corte de las 19:47 UTC del 20 de diciembre, la lectura fuerte de los contadores confirmó 500 filas importadas, 498 autorizadas y dos en conciliación. La cabecera seguía sin cierre. El saldo del emisor registraba dos filas pendientes y un lote abierto. La condición de carga completa de `LoadCost.per_thousand` sigue sin cumplirse.

La consulta diaria de Cost Explorer, filtrada a dev y agrupada por servicio, devolvió 13 grupos en una página. El costo sin combinar del 20 de diciembre era **USD 0,4109875159**, marcado como estimado y con el día en curso. Incluía USD 0,1456951828 en DynamoDB, 0,0893519715 en CloudWatch, 0,04725 en Cognito, 0,0411134016 en S3, 0,03599906 en KMS, 0,03 en Cost Explorer, 0,0215309 en SQS y 0,000047 en API Gateway. Los USD 0,03 ya figuraban en la respuesta diaria y no se atribuyen a las dos solicitudes de esta revisión.

La segunda consulta usó fechas sin hora UTC y AWS la rechazó por formato. Se agotó el límite de dos solicitudes sin obtener un desglose horario. El inventario de Data Exports y de informes de costo y uso de esta cuenta devolvió cero definiciones. La comprobación posterior del desglose horario se recoge al final del reporte. Los cargos diarios ya incluyen actividad ajena al lote. No se suman a la estimación de operaciones de DynamoDB.

### Dónde investigar primero

| Componente | Medición en los 35 minutos activos | Interpretación |
|---|---|---|
| Escrituras de DynamoDB | 144.395 unidades sumando tabla e índice | Medir unidades por transición en admisión, intención, consulta y entrega. El agregado incluye monitoreo y trabajo ajeno al despacho |
| Despacho masivo, entrega y consulta | 769,74, 459,34 y 329,66 segundos acumulados | Juntos representan 74,4 % de la duración Lambda. Para comparar dólares se necesitan memoria y duración facturable por función |
| Publicador del outbox | 12.838 invocaciones, 251,82 segundos | 69,4 % de invocaciones y cerca del 12 % de la duración. El mapeo activo admite diez registros y carece de filtros. Antes de descartar eventos hay que preservar intenciones, proyección del feed, métricas de transición y avance fiscal |
| Generación de RIDE | 998 invocaciones, 184,71 segundos | El código admite recuperación previa y generación posterior. La métrica agregada no identifica duplicados por documento |
| SQS | 408 recepciones más que envíos, 330 de diferencia en masivo | Separar reentregas internas de llamadas fiscales. Los mensajes observados no indican por sí solos bloques facturables |

El seguimiento fiscal incluyó 500 adquisiciones de recepción y 508 de autorización hasta las 05:34:25 según #77. Los contadores de Lambda y SQS incluyen trabajo interno. No se ha demostrado qué parte del consumo desaparece con los cambios locales.

### Filtro local del publicador

Antes del despliegue, la tabla publicaba imágenes anteriores y nuevas y la asociación del publicador estaba habilitada sin filtros. La [documentación de Lambda para DynamoDB](https://docs.aws.amazon.com/lambda/latest/dg/with-ddb-filtering.html) describe el filtrado bajo `dynamodb`. La [sintaxis de filtros](https://docs.aws.amazon.com/lambda/latest/dg/invocation-eventfiltering.html) admite prefijos y alternativas. El candidato modifica exclusivamente la asociación de Celcer mediante cuatro patrones alternativos.

1. Clave de orden con prefijo de intención e imagen nueva en estado `PENDING`. Incluye modificaciones al vencer una reserva.
2. Grupo de proyección identificado por la partición y la clave de orden. Se mantiene la comprobación de inserción del consumidor. El feed de Celcer sigue siendo síncrono.
3. Campo `fiscalStatus` con un estado que alimenta las métricas.
4. Campo `status` con el mismo conjunto de estados.

El consumidor comparte el conjunto de estados con la infraestructura y conserva la comparación de imágenes y la comprobación de lote. El reconciliador sigue recuperando reservas vencidas e intenciones publicadas. Se mantienen el origen, la posición de inicio, lote de diez, cinco reintentos, bisección, respuesta parcial y DLQ. La reversión retira los patrones del mapeo existente. Retirarlos no recupera por sí solo métricas omitidas durante su vigencia.

| Muestra local | Cambios observados | Con filtro | Intenciones pendientes conservadas | Reducción de registros |
|---|---:|---:|---:|---:|
| 4 × 125 masivas y 80 ventas | 60.180 | 5.760 | 4.020 de 4.020 | 90,43 % |
| 4 × 500 masivas y 320 ventas | 241.354 | 23.052 | 16.092 de 16.092 | 90,45 % |

Se reutilizó el controlador local del punto 10. Se contaron cambios de valor en el almacén en memoria durante admisión, importación, despacho y cierre. El control comparó los mismos cambios contra los patrones JSON sintetizados mediante un evaluador local de prefijos e igualdad. Al repetir la segunda carga aplicando el filtro al encolado de intenciones de emisión y consulta, se alcanzaron 2.320 autorizaciones sintéticas, 2.320 firmas y cierre de los cuatro lotes. La repetición produjo 241.348 cambios, con 23.051 seleccionados. Se comprobaron además los estados fiscales y de entrega, la respuesta de error por secuencia, el retorno a pendiente y los grupos del feed por separado.

La medición cuenta registros, sin emular la agrupación por shard de Lambda ni medir la entrega real de Streams. Las escrituras originales continúan. La reducción observada no predice el porcentaje de ahorro en dólares ni la reducción de invocaciones. Para comprobarlo, contrastar invocaciones, duración facturable, lecturas, atraso del stream, pendientes, conciliación, DLQ y métricas fiscales en ventanas de carga equivalente.

### Verificación

Las tres pruebas de `tests/unit/test_load_cost.py` pasaron. Se comprobaron el rechazo de carga incompleta, las ventanas de igual duración y el desglose de cargos. Las cantidades agregadas de la ventana activa coinciden con las 2.343 invocaciones de despacho masivo, las 576 de autorización y las escrituras del reporte previo. La validación del alcance incluyó los archivos locales ya existentes de los puntos 9 y 10 sin modificarlos.

La síntesis CDK de Celcer con cuentas de ejemplo conservó el conjunto de recursos. El cambio de infraestructura se limita a `FilterCriteria` en una asociación. La extracción de constantes en `composition/outbox.py` también cambia la referencia y los metadatos del paquete común de 15 funciones. Se comprobó que ese archivo es la única diferencia de contenido entre ambos paquetes. Una actualización futura debe revisar el alcance completo del ensamblado.

Pasaron el control de alcance, Ruff, formato de 986 archivos, mypy sobre 768 archivos, construcción del paquete, síntesis sin consultas externas, 78 pruebas dirigidas y revisión independiente. Tanto pytest como la QA local aprobaron las 1.736 pruebas sin integración. Se excluyeron 37. Las pruebas de [dev Celcer](../../tests/unit/infrastructure/test_dev_celcer_stack.py) y [otros destinos](../../tests/unit/infrastructure/test_stage2.py) están vinculadas en [trazabilidad](../architecture/TRACEABILITY.md).

### Despliegue y comprobación de dev

El 20 de diciembre de 2026 se preparó una copia de `fa8f296` del [PR #262](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/262) con los cinco archivos de infraestructura, aplicación y pruebas del [PR #261](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/261) en `bdeb12b` que faltaban en la base de integración. Así se conservó la consulta agrupada del conciliador ya desplegada. Las ramas siguen independientes. Para repetir el despliegue se necesitan ambos cambios. Desplegar únicamente la rama del #262 revertiría parte del #261.

Ruff, formato, mypy sobre 768 archivos y síntesis pasaron en la copia conjunta. Pytest aprobó 1.743 pruebas y excluyó las 37 integraciones. La comparación de 173 recursos mostró cambios directos en el paquete de 15 funciones y en el filtro de la asociación de Streams. Las otras 16 referencias del conjunto de cambios se resolvían mediante ARN estables, sin cambios de permisos.

CloudFormation terminó la actualización de la pila de aplicación de dev a las 20:05 UTC. Se comprobaron plantilla, huella del paquete en las 15 funciones, configuración de grupos, seis asociaciones habilitadas, cuatro patrones efectivos, cinco destinos programados y dos integraciones de API. Las 33 alarmas estaban en OK antes y después de la validación. Las 12 colas se revisaron sin encontrar mensajes en DLQ. Dos consultas del lote anterior permanecen pendientes. No se modificó producción.

### Resultado funcional en Celcer

Se verificaron la cadena del certificado activo, vigencia, huella y lista de revocaciones firmada actualizada. Se comprobó la ausencia de contador, filas y adjudicaciones previas en la serie 001-999. El titular confirmó corte cero para ambiente 1. A las 20:07 UTC se inicializó la serie y se admitió el secuencial 1 por REST con entrega física.

| Control | Resultado |
|---|---|
| Idempotencia | HTTP 202 en ambos POST, misma identidad y señal de repetición en el segundo |
| Recepción y autorización | Un par de evidencias de recepción, RECIBIDA una vez. Consulta REST 200 con AUTHORIZED antes de 28 segundos desde el inicio de la solicitud |
| Integridad | XML firmado validado contra el esquema y la firma del titular. Coincidieron el hash del archivo de autorización, el comprobante firmado y la clave autorizada |
| RIDE | PDF autorizado con resumen íntegro, serie y clave de acceso verificadas |
| Feed y serie | Siete eventos consecutivos desde ACCEPTED hasta AUTHORIZED. Turno libre para el 2, sin reserva del 2 ni referencia de lote nuevo |
| Lote 001-998 | 498 de 500 autorizadas y dos en conciliación a las 20:08 UTC. Sin reenvío ni sustitución |

La [ficha del SRI 2.34 de julio de 2026, §4, páginas 9 y 10](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/f8d9bb36-5632-4f96-b463-b9265b55338c/FICHA%20TE%CC%81CNICA%20COMPROBANTES%20ELECTRO%CC%81NICOS%20ESQUEMA%20OFFLINE%20Versio%CC%81n%202.34.pdf#page=9) excluye las pruebas de estrés y masividad en el ambiente de certificación. Se corrigió el [procedimiento](../runbooks/dev_celcer.md#pruebas-de-volumen). No se enviaron las 500 filas a Celcer.

### Volumen aislado con el paquete conjunto

Se repitió el ensayo local con el código conjunto y los patrones de la plantilla comprobada en dev. Cada emisor obtuvo 202 y conservó el identificador al repetir su lote. Se verificaron firmas, cierre, eventos, capacidad liberada, límites por segundo y separación entre emisores. Las autorizaciones de esta tabla son sintéticas. Los intervalos son de reloj virtual.

| Cuatro empresas | Autorizadas y firmadas | Intenciones pendientes conservadas | Registros seleccionados | Mayor espera de caja para envío |
|---|---:|---:|---:|---:|
| 125 filas y 20 ventas por empresa | 580/580 | 4.020/4.020 | 5.760 de 60.183 | 39 s |
| 500 filas y 80 ventas por empresa | 2.320/2.320 | 16.092/16.092 | 23.052 de 241.363 | 163 s |

El intervalo máximo entre recepciones masivas consecutivas de la misma empresa fue de cuatro segundos en ambos casos. También se observaron cuatro segundos como máximo entre autorizaciones masivas de la misma empresa. En la segunda ejecución hubo 4.962 reintentos internos de emisión y se aplicaron las 2.320 consultas de autorización sin reintento interno. La demora de caja bajo saturación sigue siendo un riesgo.

### Consumo tras el despliegue

Entre las 20:07 y 20:08 UTC CloudWatch registró 25 invocaciones Lambda, incluidas siete del publicador, una del firmante y una del consultor. SQS registró seis mensajes enviados, seis recibidos y seis eliminados. DynamoDB registró 144 unidades de lectura y 228 de escritura entre la tabla y el índice. A las tarifas históricas indicadas arriba equivalen a **USD 0,0001605** de operaciones de DynamoDB para ese minuto completo. Incluye inicialización, consultas, repetición de la petición y trabajo de fondo.

Como indicio de actividad de fondo, se observaron tres invocaciones del publicador entre las 19:58 y las 20:00 UTC y ninguna registrada entre las 20:08 y las 20:10. En cada intervalo hubo diez invocaciones del conciliador. El volumen de escrituras varió y faltan muestras de escritura del índice en el segundo intervalo. Estos datos no permiten atribuir una reducción de costo al filtro.

Se agotaron las dos consultas adicionales autorizadas a Cost Explorer en dev. La consulta por hora con fechas UTC completas confirmó que la granularidad horaria está desactivada. La diaria devolvió en una sola página 13 grupos y el mismo estimado de **USD 0,4109875159** para toda la cuenta. No se accedió a la cuenta pagadora ni se activaron opciones de facturación. El total diario no permite separar el consumo de la factura.

## Desviaciones de la arquitectura

Ninguna. P-15 y H7 siguen parciales. Se evita extrapolar el subtotal a mil o sumar costos diarios de otra carga. Las métricas no incluyen todos los cargos de almacenamiento, copias, objetos, réplica, cifrado, identidad, transferencia, API y observabilidad ni las tarifas efectivas. La duración de Lambda es la publicada en la métrica de ejecución.

## Preguntas para el arquitecto

Ninguna abierta para la corrección local.

## Pendiente para el cierre

Para H7 se necesita una carga representativa completa, una referencia comparable con la misma revisión y costos atribuibles conciliados. Usar evidencia de actividad permitida o un ensayo aislado del SRI con medición de recursos. La prueba local acredita el comportamiento del código. La validación de Celcer acredita la interoperabilidad de una factura. Ninguna de las dos mide el costo total de 1.000 terminales.
