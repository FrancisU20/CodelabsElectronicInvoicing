# #259 · Escala local de cuatro empresas

## Resumen

**Punto 12 cerrado en local.** En dev `f5daf19` se completaron primero 50.000 y después 100.000 facturas masivas. Con las ventas de caja se verificaron 174.000 documentos entre las dos ejecuciones completas, sin pérdidas, duplicados ni cruces de datos. Cada empresa dispone de cinco lotes de 500 en curso. En cada tanda entran 10.000 filas entre las cuatro y se añaden 1.600 ventas de caja durante el despacho. El siguiente grupo de lotes espera al cierre completo del anterior.

La prueba usa identidades y certificados sintéticos, un servicio SOAP local con respuesta favorable y almacenamiento en memoria. El proceso bloquea conexiones de red y resolución DNS. Se excluyen Celcer, producción, servicios AWS y entrega de correo.

## Archivos

| Referencia | Uso |
|---|---|
| [Punto 10](issue-259-extreme-load.md) y [carga multiempresa](../../tests/acceptance/multi_issuer_load.py) | Reutilización del escenario de caja distribuida y dos importadores |
| [Criterios de presión](../../tests/acceptance/bulk_ladder.py) y [recuperación](../../tests/acceptance/test_bulk_redrive.py) | Umbrales y separación de espera programada y publicación sin consumir |
| [Capacidad multiempresa](../architecture/decisions/multi_issuer_capacity.md) y [procedimiento de dev](../runbooks/dev_celcer.md) | Cuotas por operación y aislamiento del ensayo |

Las mediciones iniciales usaron instrumentación temporal local. La mitigación posterior cambia únicamente el paso a consulta pendiente y agrega pruebas de regresión.

## Invariantes de AGENTS.md tocados

| # | Comprobación | Evidencia exigida en cada tanda |
|---|---|---|
| 1, 2 y 13 | Mismas referencias externas en cuatro empresas. Repetición de la petición original | 20 admisiones simultáneas con 202 y 20 repeticiones con el identificador original e indicador de idempotencia |
| 3, 4 y 6 | Numeración y despacho | Dos series por empresa en orden, una firma y una recepción por clave, par de solicitud y resultado con el mismo intento y bytes firmados iguales a los recibidos |
| 7, 9 y 10 | Contexto, aislamiento y eventos | Ambiente de pruebas, cliente y emisor correctos, evento terminal único y secuencia continua por empresa |
| 13 | Capacidad y cierre | Sexto lote rechazado por emisor sin cambiar el saldo, caja disponible, conteos finales, cupo liberado y mensajes de emisión y consulta consumidos |

## Pruebas

Cobertura local parcial de P-09, P-14 y P-15. El ensayo amplía el volumen acumulado del punto 10. El escenario con código 70 y los fallos controlados conservan su evidencia previa. Aquí se mide la carga ordinaria sostenida dentro de cada tanda.

### Método y criterios de corte

1. Ejecutar controles de 100, 500 y dos tandas de 1.000 filas. La referencia de 100 registró 595 mensajes masivos y 1.131 mensajes totales al incluir 80 ventas. Para el volumen mayor, cada empresa envía una venta cada 25 segundos virtuales a partir del segundo 20.
2. Iniciar cinco tandas para 50.000 y diez para 100.000 en ejecuciones separadas. Los secuenciales iniciales por serie son 1.042 y 51.042 respectivamente. Se conserva entre tandas el reloj, el material de firma, los controles de serie, capacidad y límite SOAP, las cabeceras del feed y el registro de identificadores y claves ya vistos. Se liberan documentos y eventos de la tanda cerrada. Así se comprueba la continuidad con memoria acotada, sin medir una base con todo el histórico residente.
3. Exigir cero pérdidas, duplicados y cruces, al menos 20 ventas por emisor y p95 de admisión inferior a 1.000 ms por emisor y tanda. El p95 inclusivo usa el reloj monotónico del manejador hasta el 202. Las esperas de despacho usan un reloj virtual. Los dos tiempos miden etapas distintas.
4. Verificar como máximo dos inicios por segundo por operación y uno masivo, al menos 80 % del cupo masivo utilizado, hasta 300 conflictos por mil eventos y mensajes por documento hasta 1,25 veces la referencia de 100. Observar por separado la separación máxima entre recepciones y entre autorizaciones masivas consecutivas de cada empresa dentro de la tanda.
5. Comparar publicaciones de intenciones ya publicadas con los cambios de estado registrados. Separar la espera programada por el consumidor de la recuperación por falta de consumo. Las dos cuentan en el tráfico. El límite de recuperación es 5 % desde 1.000 filas. El controlador procesa los mensajes en memoria y no ejecuta un barrido continuo de la infraestructura. La recuperación por pérdida se comprueba aparte en las pruebas de regresión.
6. Verificar en cada tanda la primera y última fila de cada lote y la primera y última venta de cada empresa. En esas 48 muestras se valida la firma con el certificado correspondiente, la huella del XML autorizado, el comprobante incorporado, la huella del PDF y la clave extraída del RIDE.

### Hallazgo en el primer intento de 50.000

La quinta tanda terminó con 11.599 documentos en `AUTHORIZED` y uno en `AUTH_PENDING`. Hubo 11.600 respuestas SOAP y un `RETRY` de autorización. El lote seguía abierto. Se descartó ese intento para la aceptación y se detuvo el paso a 100.000.

El controlador temporal llamaba directamente al procesador. Si la actualización final fallaba, consumía el mensaje aunque el reintento no hubiera quedado guardado. El [consumidor de la API](../../src/invoicing/composition/intent_batch.py) comprueba la versión persistida. Cuando falta el acuse devuelve el mensaje como fallo parcial y puede acortar su visibilidad a uno o dos segundos en las primeras dos entregas.

Se reprodujo el síntoma inyectando un conflicto de escritura tras la primera respuesta en un ensayo de 100 masivas y 80 ventas. Con el controlador inicial cerraron 179 de 180. Con la decisión de acuse del consumidor y la reentrega local a los dos segundos cerraron 180 de 180. Se reutilizó la autorización archivada, con una consulta SOAP por documento. El primer intento no conservó el detalle de la precondición fallida, por lo que no se atribuye el incidente original a un conflicto concreto.

La repetición parte de cero. Usa la evaluación de acuse, el límite de reintentos cortos y el cambio de visibilidad del consumidor con una cola en memoria. Cualquier mensaje que exceda los reintentos cortos detiene la prueba. También se excluyen de la copia entre tandas los contadores SOAP por segundo que ya caducaron. Su vigencia es de 120 segundos y se avanza el reloj 300 segundos para el cierre. Se conservan los controles de equidad y de concurrencia. No se alteran los límites ni los umbrales.

### Separación de consultas y presión adicional

La primera tanda con el acuse corregido registró 11.600 estados autorizados, un conflicto de feed y 8.984 reintentos internos de autorización. Cada documento tuvo una sola recepción y una sola consulta SOAP. Los intervalos máximos de recepción masiva fueron de cuatro segundos por empresa. Los de consulta fueron de 5, 5, 5 y 7 segundos. El tiempo máximo de recepción a consulta de una misma factura fue de ocho segundos.

Una aserción adicional del ensayo exigía exactamente el reparto ideal de cuatro segundos como máximo para ambas operaciones. Detuvo esa ejecución antes de verificar los RIDE. Esa tanda se informa aparte y se excluye de los resultados de aceptación. El [criterio de #77](issue-77-dev-celcer.md) deja pendiente acordar el límite sin progreso por emisor. Los cuatro segundos se conservan como comparación explícita. Aún no existe una garantía contractual de espera máxima.

Se repite la medición completa con registro del instante y tipo de conflicto. Se mantienen los umbrales de presión y las verificaciones fiscales. Se incluyen las reentregas sin acuse en el límite del 5 % junto a las recuperaciones del publicador y se exige además que el total procesado con reentregas respete el límite de amplificación. Los reintentos ya programados se incluyen en el tráfico y se muestran por separado. La [revisión de recuperación](../reviews/block-4d.md) distingue la espera por cuota del mensaje perdido.

### Resultado de 50.000 filas

Las cinco tandas pasaron los controles. Se aceptaron 100 lotes y sus 100 repeticiones devolvieron el mismo identificador. Los 20 intentos de sobrecupo recibieron 429 con 60 segundos de espera. Las 8.000 ventas se admitieron durante el despacho global. En 7.998 casos la recepción de caja ocurrió dentro del intervalo de despacho masivo de su propia empresa.

| Empresa | Masivas | Caja | p95 global de admisión de caja, ms | Peor p95 por tanda, ms | Máxima espera de caja, s | Máximo intervalo masivo de recepción / consulta, s |
|---|---:|---:|---:|---:|---:|---:|
| A | 12.500 | 2.000 | 2,578 | 4,908 | 4 | 4 / 4 |
| B | 12.500 | 2.000 | 2,042 | 3,656 | 5 | 4 / 4 |
| C | 12.500 | 2.000 | 1,931 | 2,951 | 4 | 4 / 4 |
| D | 12.500 | 2.000 | 1,825 | 2,274 | 5 | 4 / 4 |

Los 58.000 documentos alcanzaron el estado autorizado local con una recepción y una consulta cada uno. Los tres conflictos del historial coincidieron con activaciones de venta. El controlador ejecutó tres lecturas GET de estado para completar esas admisiones y verificó el identificador devuelto. En esos casos no se midió la recuperación desatendida por el conciliador. La espera máxima desde recepción hasta consulta fue de cinco segundos virtuales. Se validaron 240 muestras de firma, XML y RIDE.

La ejecución duró aproximadamente 17 minutos de reloj real. Utilizó 50.000 segundos virtuales de recepción masiva. La admisión, la conciliación de cierre y la validación de adjuntos se miden fuera de ese intervalo. Se pasó a 100.000 al comprobar el cierre y la presión de las cinco tandas.

### Resultado de 100.000 filas

Las diez tandas cerraron con 116.000 documentos autorizados en el entorno local. Los 200 lotes y sus 200 repeticiones conservaron la identidad de cada lote. Los 40 intentos de sobrecupo devolvieron 429 con 60 segundos de espera. Las 16.000 ventas llegaron a recepción dentro del intervalo masivo de su empresa. Ninguna requirió GET de recuperación. Las 480 muestras de firma, XML y RIDE pasaron las comprobaciones.

| Empresa | Masivas | Caja | p95 global de admisión de caja, ms | Peor p95 por tanda, ms | Máxima espera de caja, s | Máximo intervalo masivo de recepción / consulta, s |
|---|---:|---:|---:|---:|---:|---:|
| A | 25.000 | 4.000 | 1,477 | 1,899 | 4 | 4 / 4 |
| B | 25.000 | 4.000 | 1,218 | 1,492 | 5 | 4 / 4 |
| C | 25.000 | 4.000 | 1,122 | 1,502 | 4 | 4 / 4 |
| D | 25.000 | 4.000 | 1,096 | 1,385 | 5 | 4 / 4 |

La ejecución duró aproximadamente 21 minutos en el equipo local. Las recepciones masivas ocuparon 100.000 segundos virtuales, equivalentes a 27 h 46 min 40 s de despacho al cupo actual de dev, sin contar el cierre entre tandas. El máximo de recepción a consulta fue de cinco segundos virtuales.

### Comparación de las ejecuciones completas

| Medición | 50.000 masivas | 100.000 masivas |
|---|---:|---:|
| Firmas, recepciones y consultas únicas por separado, incluida caja | 58.000 | 116.000 |
| Pendientes al cierre, pérdidas, duplicados y cruces | 0 | 0 |
| Rechazos dentro del cupo y errores terminales | 0 % | 0 % |
| Rechazo deliberado por exceso de cupo | 20/20 | 40/40 |
| Eventos consecutivos | 455.980 | 911.960 |
| Conflictos de feed por mil eventos | 0,0066 | 0 |
| Mensajes masivos de emisión | 306.690 | 613.380 |
| Mensajes de emisión y consulta, incluida caja | 398.994 | 797.946 |
| Reintentos programados de emisión masiva / caja | 106.710 / 10.304 | 213.420 / 20.566 |
| Reintentos internos de autorización | 0 | 0 |
| Reentregas por falta de acuse o consumo observadas | 0 | 0 |
| Mensajes por terminal respecto de la referencia, masivo / total | 1,031× / 1,095× | 1,031× / 1,095× |
| Recepciones masivas por segundo virtual de despacho | 1 | 1 |
| Saldo final de filas y lotes abiertos | 0 | 0 |

El punto 12 queda cerrado para volumen acumulado local. Las quince tandas cumplieron los controles de pérdida, aislamiento, presión y latencia. La cuota de dev limita la velocidad de salida incluso con admisión rápida. Los reintentos programados siguen generando trabajo. En la ejecución de mayor volumen hubo 233.986 republicaciones programadas de emisión, todas incluidas en los 797.946 mensajes. Ninguna generó una segunda recepción. El episodio previo de 8.984 reintentos de consulta merece seguimiento al calibrar costo y contención. No volvió a ocurrir en las quince tandas finales.

### Mitigación del conflicto previo a la consulta

El 20 de diciembre de 2026 se reprodujo la desviación con la base `f5daf19` y un único rechazo condicional de la transacción que pasa de `SRI_RECEIVED` a `AUTH_PENDING`. Al aplazar la intención se pierde una ventana masiva de consulta. Con una llegada y un cupo masivo por segundo, la consulta desplazada compite con las siguientes hasta que termina la entrada. Esta es una causa reproducible del patrón observado. La ejecución original no registró la transacción exacta que falló.

El [consultor](../../src/invoicing/application/authorization/authorization_poller.py) vuelve a preparar una sola vez la transacción local si falla una condición o hay un conflicto de escritura. Reconstruye el evento con la cabecera actual del historial y recalcula los contadores de la fila. Conserva los controles de versión de la intención, estado, revisión y clave del documento. Solo después del éxito se puede solicitar el permiso SOAP. Si vuelve a fallar, se difiere la intención sin ejecutar la consulta. La mitigación no reintenta el envío fiscal.

| Caso con un conflicto inducido | 1.000 masivas y 160 ventas | 10.000 masivas y 1.600 ventas |
|---|---:|---:|
| Segundo virtual del rechazo antes y después | 120 | 1.020 |
| Reintentos internos de autorización antes → después | 884 → 0 | 8.984 → 0 |
| Mensajes de autorización antes → después | 2.044 → 1.160 | 20.584 → 11.600 |
| Consultas SOAP locales antes → después | 1.160 → 1.160 | 11.600 → 11.600 |
| Máximo intervalo de consulta masiva por emisor en segundos | 7 → 4 | 7 → 4 |
| Eventos consecutivos antes y después | 9.116 | 91.196 |
| Estados autorizados locales en cada ejecución | 1.160 | 11.600 |
| Muestras verificadas en cada ejecución | 16 | 48 |

En el caso grande corregido, el peor p95 de admisión por empresa fue de 2,018 ms. Hubo 23.402 aplazamientos internos de emisión, incluidos los de espera por cupo. Son independientes de los reintentos de autorización. No hubo pérdidas ni duplicados. Las pruebas de 50.000 y 100.000 anteriores corresponden a la base. La mitigación se validó en las dos cargas con conflicto inducido, sin cálculo de ahorro facturado. Después se desplegó la corrección en dev y se [verificaron seis familias en Celcer](stage-3-acceptance.md). Las cifras de contención corresponden exclusivamente al ensayo local.

Las [pruebas del consultor](../../tests/acceptance/test_authorization_poller.py) intercalan una venta real del entorno de prueba antes de confirmar el evento y simulan uno o dos conflictos de escritura. La venta concurrente y el conflicto único fallaron antes del ajuste. Después pasaron los tres casos, las 47 pruebas locales del consultor y 1.746 pruebas locales en total. Guard, Ruff, formato, mypy y construcción de paquete pasaron sobre el cambio. Véase la [trazabilidad](../architecture/TRACEABILITY.md).

### Control de calidad de la medición inicial

| Validación local | Resultado |
|---|---|
| `fab guard --target origin/dev` | Sin hallazgos |
| `uv run --locked ruff check .` | All checks passed! |
| `uv run --locked ruff format --check .` | 988 files already formatted |
| `uv run --locked mypy src infra tests simulators` | Success: no issues found in 768 source files |
| `uv build --offline` | Paquete fuente y wheel generados |
| `fab qa --unit-only` con selección `-m "not integration"` | 1.743 aprobadas |
| Subconjuntos de regresión | 20 aprobadas de presión y recuperación. 59 aprobadas de consumo y autorización con una integración excluida |

## Desviaciones de la arquitectura

La mitigación respeta los presupuestos SOAP, las transacciones y el contrato existente. Sin cambios de infraestructura. La instrumentación en memoria cubre las colas de emisión y autorización. Los datos no acreditan 100.000 solicitudes simultáneas, rendimiento de AWS, DLQ, limitaciones del conciliador en la nube, tiempos del SRI, costo facturado ni certificación de producción. Los controles operativos H6 y H7 mantienen sus criterios independientes.

## Preguntas para el arquitecto

Para fijar un compromiso de servicio queda por acordar la espera máxima por emisor cuando hay contención. El peor intervalo de consulta de siete segundos de la ejecución diagnóstica debe conservarse en esa evaluación. Se reprodujo el conflicto y se mitigó en local sin cambiar los límites.

## Pendiente para Francisco

Ninguna acción para el cierre local del punto 12. El punto 13 trata la evidencia funcional de las seis familias fiscales. Celcer permanece excluido de los ensayos de volumen.
