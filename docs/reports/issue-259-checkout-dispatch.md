# #259 · Espera de caja durante una ráfaga

## Resumen

Caja calculaba una demora aleatoria de 1.000 a 1.999 ms al esperar cupo. El publicador redondea hacia arriba para respetar el vencimiento. Con reloj virtual detenido durante la publicación, 999 de los 1.000 valores posibles producían dos segundos de espera. En caja sola, 1.082 de 1.082 esperas se publicaron a dos segundos y quedaron sin usar 100 de las primeras 200 ventanas. La serie conserva el turno mientras espera. Los documentos posteriores acumulan tiempo en `ORDER_HOLD`.

El limitador ahora programa la espera en segundos enteros para recepción de caja con aislamiento activo y posición conocida. Se conserva la variación aleatoria de §8. La posición y la tasa disponible orientan la espera según [ADR 014](../architecture/decisions/multi_issuer_capacity.md). La medición del punto 9 conservó la espera anterior de consulta. El [punto 10](issue-259-extreme-load.md) documenta el cambio posterior para esa operación. El circuito abierto sigue teniendo prioridad. El cambio se limita al candidato local de dev.

## Archivos

| Archivo | Cambio |
|---|---|
| `dispatch/soap_limiter.py` | Prioriza el circuito y pasa los límites de la operación al calcular la espera |
| `dispatch/soap_fairness.py` | Aplica la espera de caja sin cambiar la espera masiva |
| `tests/unit/test_soap_limiter.py` | Fija el sorteo para comprobar ambos plazos de recepción, la exclusión de consulta y el efecto de la demanda masiva |
| `docs/architecture/decisions/multi_issuer_capacity.md` y `TRACEABILITY.md` | Alcance de la política y vínculo a la prueba |

## Invariantes de AGENTS.md tocados

| # | Cómo se garantiza | Prueba |
|---|---|---|
| 4, 5 y 6 | La espera ocurre antes de llamar. Se mantienen intento, turno y permisos transaccionales. El circuito abierto prevalece | `test_p14_waiting_for_a_slot_keeps_the_following_number_out`, `test_repeated_outage_backs_off_to_five_minutes` |
| 7 y 13 | Se conserva la selección de ambiente y el publicador reprograma la misma intención | `test_slot_deferral_is_redriven_after_its_retry_delay_without_the_reconciler`, `test_checkout_retry_uses_whole_windows_and_respects_bulk_demand` |

## Pruebas

P-14 y P-15 parciales en local sobre origin/dev beaed3d. Cuatro empresas sintéticas con un punto de emisión de caja y otro de lotes por empresa. Doce solicitudes concurrentes de 500, 500 y 250 filas por empresa con repetición idempotente. Dos importadores y 100 ventas por empresa mientras se materializan las filas. Arranque del despacho con 400 ventas juntas y otras 100 por empresa cada 50 s desde el segundo 20. El control distribuido separa las 200 ventas de cada empresa por 25 s desde el segundo 20. El control de caja sola reproduce las 800 ventas de la ráfaga. El reloj es virtual, con respuestas SOAP sintéticas inmediatas y los límites de certificación vigentes.

El ensayo reutilizó los componentes de aceptación y un controlador local temporal. Midió desde la admisión de la venta hasta la recepción SOAP, por separado del tiempo monotónico hasta el 202. Los controles de espera usaron el mismo flujo hasta la autorización. En la carga mixta con ráfaga se verificaron los 5.800 documentos contra XSD, la firma XAdES y el certificado de cada emisor, un par de evidencias por intento, el XML autorizado y la integridad y clave del RIDE. No hubo pérdidas, retransmisiones fiscales ni cruces entre emisores.

### Calibración

La espera uniforme entre uno y dos segundos dejó la última venta de la ráfaga sin lotes en el segundo 318. Al reducir la probabilidad de dos segundos a 1/8 y 1/16 se observaron 249 y 224 s, respectivamente. Con lotes, aplicar la misma ponderación de 1/16 a toda la fila dio 419 s y 4.047 reintentos internos de caja. Favorecer dos segundos para las posiciones más lejanas dio 407 s y 3.296 reintentos. Se eligió esta última opción para reducir la contención. Cada dato es una ejecución exploratoria y el azar introduce variación.

### Comparación con el punto 9

| Indicador | Original | Corrección de recepción |
|---|---:|---:|
| Mayor espera de caja en ráfaga con lotes | 604 s | 413 s |
| Mayor p95 de espera por empresa en ráfaga con lotes | 550,3 s | 375,2 s |
| Mayor espera de caja en ráfaga sin lotes | 398 s | 227 s |
| Mayor espera de caja distribuida con lotes | 6 s | 4 s |
| Intervalo máximo entre turnos masivos de un mismo emisor | 4 s | 4 s |
| Última autorización local de la carga en ráfaga | 5.005 s | 5.005 s |
| Reintentos internos de emisión de caja en la carga en ráfaga | 4.454 | 3.337 |
| Mensajes de emisión de caja en la carga en ráfaga | 7.306 | 6.169 |
| Mensajes de emisión masiva en la carga en ráfaga | 30.403 | 30.403 |
| Mensajes totales de emisión y autorización en la carga en ráfaga | 43.509 | 42.372 |

Las esperas son segundos virtuales. El último envío de las 400 ventas iniciales ocurrió en el segundo 413. En esta ejecución dos ventas salieron en el segundo cero, antes de registrarse la demanda masiva. A partir de ahí quedó un inicio por segundo para caja. En esas condiciones el mínimo para la última venta es el segundo 398. Se perdieron 15 ventanas por la espera y el orden de retorno. Con caja sola las ventanas sin ningún envío entre las primeras 200 bajaron de 100 a 16. El tiempo de vaciado de una ráfaga depende del cupo compartido aunque el ERP ya tenga el 202.

| Empresa | p95 hasta 202 al importar / despachar, ms locales | p95 / máximo hasta envío, s virtuales | Primer y último turno masivo |
|---|---:|---:|---:|
| A | 0,775 / 1,661 | 373,2 / 411 | 1 y 4.997 |
| B | 0,780 / 1,410 | 375,2 / 413 | 2 y 4.998 |
| C | 0,896 / 1,332 | 374,2 / 412 | 3 y 4.999 |
| D | 0,784 / 1,246 | 372,2 / 410 | 4 y 5.000 |

Los tiempos del manejador están sujetos a la carga del equipo. El mayor p95 por empresa en el control distribuido fue 4,067 ms. Las doce solicitudes del escenario con ráfaga cerraron sus conteos y liberaron la capacidad. Se cotejaron 11.507 eventos consecutivos por empresa y un evento de autorización por documento. En ambos escenarios de 5.800 documentos y en el de 800 se comprobó la cardinalidad de firmas, recepciones y autorizaciones, con un máximo de dos inicios por segundo por operación. La tasa masiva se mantuvo en un inicio por segundo como máximo.

### Tráfico y costo

Una medición adicional del control con la misma lógica de despacho que origin/dev dio 655 s de espera máxima. Otra ejecución previa dio 617 s. La variación explica por qué se conserva como referencia la medición original de 604 s. La instrumentación de llamadas al almacén se activó después de la importación y hasta la última autorización. Se contabilizaron también las lecturas de diagnóstico del ensayo.

| Llamadas locales al almacén | Control instrumentado | Corrección de recepción |
|---|---:|---:|
| Lecturas fuertes de FAIRNESS | 34.163 | 35.229 |
| Lecturas fuertes totales | 562.302 | 553.172 |
| Transacciones solicitadas | 190.890 | 185.777 |
| Transacciones confirmadas | 190.352 | 185.442 |

La planificación agrega una lectura fuerte de FAIRNESS por rechazo interactivo de recepción con aislamiento y circuito disponible. Se redujeron las llamadas totales en estas ejecuciones. El tamaño de los registros, las escrituras condicionales, la concurrencia, la duración de Lambda y la facturación real requieren medición en dev.

### Admisión y recuperación

Una venta confirmada quedó pendiente durante la importación. El controlador llamó al activador antes de iniciar el reloj de despacho, igual que en la referencia. La causa exacta de esa carrera no quedó registrada. Para verificar el comportamiento ante conflicto se inyectó una colisión de escritura inmediatamente después de COMMITTED. Hubo 202 y cero intenciones antes de la activación. En tres ejecuciones independientes se recuperó la misma venta por las siguientes vías.

- La consulta GET activó la venta de inmediato. Dos lecturas dejaron una intención y un evento.
- El monitor de vencimientos invocó el manejador del activador al tercer minuto virtual, tras el umbral de dos minutos. El transporte de Lambda se sustituyó en memoria. Se verificó una sola invocación.
- Sin lectura ni monitor, el conciliador recuperó la venta al vencer la reserva de 15 minutos. Dos recorridos dejaron una intención y un evento.

La revisión independiente detectó que aplicar el nuevo plazo a consulta podía emitir una alerta de conciliación por falta de cupo local. Se restringió la mejora a recepción. Con la corrección, en las horas 1 y 24 se conservó AUTH_PENDING con cero consultas, alertas y escalaciones, igual que en la revisión base.

También se intercalaron dos ventas distintas del mismo emisor antes de completar la transacción de activación de la primera. Solo fallaron las dos condiciones del feed. Se reprodujo el 202 pendiente y dos lecturas GET dejaron exactamente un evento y una intención por venta. Esta reproducción demuestra una causa posible. No permite atribuir todas las admisiones pendientes a esa causa.

En otra repetición de la carga de 5.800 documentos se sustituyó la activación directa del controlador por una consulta GET por venta. Se completaron las 5.800 autorizaciones locales con una espera máxima de 408 s y 3.311 reintentos de caja. En esa repetición no se detectaron ventas pendientes antes de la consulta. Los casos de conflicto se verificaron por separado.

### Validación local

- `uv run ruff check .` aprobó sin hallazgos. `uv run ruff format --check .` confirmó 984 archivos con formato correcto.
- `uv run mypy src` aprobó 491 archivos.
- `uv run pytest -m "not integration"` aprobó 1.727 pruebas y excluyó 37 de integración.
- `fab guard --target origin/dev` aprobó sin hallazgos. `fab qa --unit-only` con el mismo filtro confirmó las 1.727 pruebas.

## Desviaciones de la arquitectura

Ninguna. Se mantienen los topes, la evidencia antes de SOAP, la reserva del carril masivo, el turno de serie, el plazo del circuito y el redondeo del publicador.

## Preguntas para el arquitecto

Ninguna para este ajuste.

## Estado en dev

El cambio quedó desplegado en dev junto con los puntos 10 y 11. Se comprobó el flujo individual en Celcer. El reparto entre cuatro empresas se verificó localmente. La [medición de dev](issue-259-volume-cost.md) distingue los resultados funcionales de la capacidad y el costo por volumen.
