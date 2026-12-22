# Etapa 3 · Evidencia por familia

## Punto 13 · Celcer real · 20 de diciembre de 2026

**Aprobado el flujo normal de las seis familias en AWS dev.** Operaciones verificó una recepción `RECIBIDA` y una autorización del SRI por familia en ambiente fiscal 1. Desarrollo cotejó firma, XML, RIDE, eventos y repetición idempotente. La certificación de los escenarios excepcionales de [#77](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/77) sigue abierta.

### Preparación y alcance

- [PR #263](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/263), revisión desplegada `f9f2bd5` con Quality aprobado. Se actualizó el paquete compartido de 15 funciones de Stage 2. Se verificaron configuración, rutas, asignaciones de colas y audiencias. Sin cambios de IAM ni límites SOAP. Para revertir el código se conserva la referencia al paquete anterior verificado en el punto 11. La reversión no debe restaurar contadores ni repetir admisiones.
- Custodia de Codelabs. Se cotejaron inventario, certificado, vigencia, cadena y lista de revocación. Serie exclusiva de pruebas `001-999` con corte confirmado por el titular. La [factura anterior](issue-259-volume-cost.md#resultado-funcional-en-celcer) era de consumidor final. Se usó el siguiente número de 01 con comprador identificado y corte cero para 03 a 07.
- Se habilitó cada familia opcional por separado. Al terminar se verificó el cierre de las cinco, certificado activo y acceso administrativo de custodia deshabilitado. Se aplicó el [procedimiento de dev](../runbooks/dev_celcer.md) sin carga masiva ni fallos inducidos.

### Resultados de la API y del SRI

Se esperaba una autorización en revisión 1 por cada documento. Horas de autorización en Ecuador continental (UTC−5). Las huellas corresponden a los primeros 12 caracteres de SHA-256 del XML autorizado descomprimido y del PDF, respectivamente.

| Tipo y precondición | Secuencial | Hora | Resultado | XML | RIDE |
|---|---:|---|---|---|---|
| 01 · Factura nueva con comprador identificado | 2 | 17:02:09 | Aprobado | `9fea41a0c419` | `c6ea1cb86f62` |
| 05 · Débito de USD 2,30 sobre 01 | 1 | 17:03:19 | Aprobado | `79dd2666ca81` | `ca169f2f88a3` |
| 04 · Crédito de USD 1,15 sobre la misma 01 | 1 | 17:03:39 | Aprobado | `c1f1701aa4d0` | `2fdca7703f59` |
| 06 · Guía con un destinatario y autorización de 01 | 1 | 17:03:59 | Aprobado | `fe26523d372a` | `109bbe2ac968` |
| 03 · Liquidación de compra de USD 115,00 | 1 | 17:04:20 | Aprobado | `f1a75a3d45a9` | `92efcb15ad57` |
| 07 · Retención ATS de USD 10,00 con sustento 03 autorizado | 1 | 17:04:41 | Aprobado | `56fbc7babf80` | `515bdde352d8` |

- Las seis decisiones `COMMITTED` correspondieron al documento y su marca de tiempo no superó la observación del 202. Repetir cada solicitud con su identidad original devolvió 202 y el mismo ID. Se comprobó un solo par de solicitud y resultado de recepción por documento, sin otro secuencial. El feed registró 42 eventos consecutivos y seis autorizaciones.
- Se validaron XSD y firma con el certificado cotejado. Se comparó el documento firmado con el contenido autorizado, su clave y la versión archivada. En los seis PDF se comprobaron integridad, clave, serie y coincidencia de RUC Proveedor con el XML. Las dos notas conservaron sus reservas separadas. La guía y la retención incluyeron las autorizaciones de sus respectivos sustentos.
- Sin plantillas personalizadas activas. Se verificaron las plantillas HTML y texto en local, incluido el inicio del traslado sin importe en 06 y el total retenido en 07. En dev se generó el RIDE base. Las seis entregas quedaron en `PHYSICAL_DELIVERY`. Este registro indica el canal previsto, sin acreditar entrega en mano ni recepción por correo. En 01 se corrigió la lectura del monitor para consultar el registro de entrega por separado de la cabecera, sin repetir la emisión.
- Los seis contadores quedaron libres, el siguiente de 01 en 3 y los otros cinco en 2. Las filas 43 y 337 de la serie 001-998 seguían en `RECONCILING`, sin reenvío. Las 12 colas se revisaron al cierre, con dos mensajes en el consultor de autorización y las DLQ vacías.
- Las 33 alarmas estaban en OK antes y después. Entre 22:00 y 22:06 UTC, CloudWatch registró 169 invocaciones, cero errores y cero limitaciones en las 34 muestras por métrica de las funciones revisadas. Ninguna transición de alarma del servicio. La ventana incluye actividad de fondo.

### Validación posterior de la plantilla de Codelabs

En una [factura nueva de tipo 01](issue-259-celcer-delivery.md) con la revisión `e3222ad` se acreditaron dos avisos reales con las plantillas de correo y RIDE. El siguiente turno de 01 quedó en 4. Se mantienen las evidencias anteriores de las seis familias y el alcance de las excepciones pendientes.

### Condiciones externas para el cierre de #77

Operaciones mantiene bloqueada la evidencia real de los [casos 1, 5 y 7](../reviews/T3.2-sri-criteria.md) y de la corrección de 05 exigida por la [matriz T3.12](../IMPLEMENTATION_PLAN.md). Las seis recepciones fueron normales y todas las autorizaciones correspondieron a la primera revisión. Desarrollo conserva la cobertura local. No se forzaron devoluciones ni reenvíos al SRI.

| Caso bloqueado en Celcer | Comprobación cuando exista el caso |
|---|---|
| 1 · Códigos 50 y 43 | Consultar la misma clave sin renumerar ni provocar un reenvío |
| 5 · NAT 52 | Corregir y autorizar la revisión 2 con la misma clave. Comprobar que la notificación, el registro de entrega y el RIDE correspondan a esa revisión |
| 7 · Corrección fuera de orden | Verificar la corrección de 1042 después de 1044 sin retroceder la serie |
| 05 · Devolución | Corregir el débito devuelto manteniendo la clave |

La campaña no habilita producción ni acredita el comportamiento de Celcer bajo carga.

## Verificación local del 20 de diciembre de 2026

Desarrollo verificó las seis familias en memoria sobre `f5daf19` con la [mitigación del consultor](issue-259-scale-validation.md#mitigación-del-conflicto-previo-a-la-consulta). Esta prueba usó exclusivamente datos y credenciales sintéticos.

| Tipo | Caso enlazado | Local | Huella XML autorizado local | Huella RIDE local |
|---|---|---|---|---|
| 01 | Factura con comprador identificado, base de 04 y 05 | Aprobado | `1299319eaae8` | `a5be6e04ea8b` |
| 03 | Liquidación de compra, base de 07 | Aprobado | `7ac79e5052fb` | `ef8a6d4b20d0` |
| 04 | Nota de crédito sobre 01 tras admitir 05 | Aprobado | `15e0ca8c2ac5` | `281eb95df748` |
| 05 | Nota de débito sobre la misma factura | Aprobado | `64f383075bee` | `a8c1ee09438c` |
| 06 | Guía de remisión con un destinatario | Aprobado | `546cf32a7f70` | `030324e5ba2a` |
| 07 | Retención ATS con número y autorización de 03 | Aprobado | `d6dd4465d346` | `f15d964a4fcb` |

### Ensayo enlazado

Se usó un emisor sintético, una serie por familia y una fecha de pruebas común. El reloj de la prueba se situó a las 06:00 UTC del 10 de diciembre, siguiendo las [pruebas de entrega](../../tests/acceptance/test_withholding_delivery.py). En la preparación, con el reloj a las 00:00 UTC aún era el día anterior en Guayaquil y se rechazó la nota de débito. Se ajustó el reloj de la prueba y se repitió toda la secuencia sin cambiar la política de fechas.

Se procesó primero la factura identificada. Las dos notas se vincularon a esa factura. Se emitió la guía y luego la liquidación. La retención utilizó al proveedor, número, fecha, importes y autorización de la liquidación del mismo ensayo. Se comprobó que el XML de 07 contuviera el tipo 03 y su número de autorización. La vinculación la preparó el ensayo, sin probar una consulta automática del sustento por parte de la API.

- Antes de activar cada una de las cinco familias opcionales se comprobó el 403 de su puerta cerrada. Tras la habilitación local se exigió el 202, decisión `COMMITTED` del mismo documento y repetición idempotente con la identidad original. La lectura posterior de la decisión se complementa con las pruebas de interrupción de admisión.
- Se verificaron seis firmas con certificado sintético, validación de XML firmado, una recepción y una consulta por documento, seis autorizaciones locales, 12 archivos de intento y 42 eventos contiguos con una sola autorización por documento. Se comparó el comprobante del XML autorizado con el original firmado. Se validó el resumen del RIDE y se extrajo la clave de cada PDF.
- Las huellas de la tabla son los primeros doce caracteres hexadecimales de SHA-256 del XML descomprimido y del PDF. Corresponden a esta ejecución sintética. La recepción de correo en un buzón externo permanece sin acreditar.

### Regresión dirigida

Pasaron 230 pruebas locales, sin fallos ni omisiones en la selección. La huella del JUnit de la ejecución es `1ea70d60bf38`. Están incluidas en la suite general, que terminó con 1.746 aprobadas y 37 integraciones excluidas.

| Selección en tests/acceptance | Aprobadas |
|---|---:|
| test_sign_invoice | 38 |
| test_purchase_settlement | 26 |
| test_credit_note | 26 |
| test_debit_note | 34 |
| test_remission_guide | 25 |
| test_withholding_schema y test_withholding_delivery | 34 |
| test_branded_ride y test_managed_signing | 12 |
| test_invoice_correction y test_document_actions | 35 |

Estas pruebas incluyen el caso de consulta tras el código 50, la corrección de 52 con la clave original y la corrección de 1042 después de 1044. El registro histórico del caso 3 corresponde al comportamiento previo. La [regresión vigente](../../tests/acceptance/test_authorization_poller.py) comprueba que un código 70 con clave cotejada libera el turno una vez y mantiene la consulta pendiente.

## T3.9 y T3.11 · Línea base del 18 de diciembre de 2026

El 18 de diciembre de 2026, Desarrollo ejecutó 186 casos sintéticos en local sobre `2a22e11` con resultado satisfactorio. [Quality de la rama de #98](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/50424451530) corresponde a `539f281`. El entorno local usa datos de prueba y excluye integración. Cada huella identifica la selección de casos del módulo mediante los primeros 12 caracteres de SHA-256 de los pares JUnit `classname.name` ordenados y unidos con salto de línea, sin salto final. No identifica un comprobante.

| Familia | Precondición y resultado esperado en dev | Evidencia local observada | Estado en dev al 18 de diciembre |
|---|---|---|---|
| 01 | Factura nueva con comprador identificado, firma, tarifas y contadores para ambas notas | [Firma](../../tests/acceptance/test_sign_invoice.py), 35 casos, `92b7cf5dfa63` | Pendiente |
| 03 | Proveedor y causal válidos, entrega, corrección y bloqueo de producción | [Liquidación](../../tests/acceptance/test_purchase_settlement.py), 26 casos, `f0f7dd0b708b` | Pendiente |
| 04 | Factura nueva, límite acumulado sin ampliar por débito, tarifa histórica y exclusión ante anulación | [Crédito](../../tests/acceptance/test_credit_note.py), 26 casos, `899bd822bbf9` | Pendiente |
| 05 | Factura nueva, motivos e impuestos, devolución corregida y liberación del saldo | [Débito](../../tests/acceptance/test_debit_note.py), 34 casos, `14c26dffd446` | Pendiente |
| 06 | Destinatario y traslado válidos, corrección y correo con fecha sin importe | [Guía](../../tests/acceptance/test_remission_guide.py), 25 casos, `5df680d49b56` | Pendiente |
| 07 | Sustento 03 autorizado, detalle de retenciones, redondeo, corrección y total | [Esquema](../../tests/acceptance/test_withholding_schema.py), 26 casos, `abbd20978d84`, [entrega](../../tests/acceptance/test_withholding_delivery.py), 8 casos, `d99b622b49e0` | Pendiente |

## T3.10 · Entrega al 18 de diciembre

[Presentación con marca](../../tests/acceptance/test_branded_ride.py), seis casos locales, `5612f9f143aa`. El RIDE de retención repite el sustento al cambiar de página. En 04 el generador admite marca y el servicio de entrega conservaba la plantilla base en esa fecha. El comportamiento vigente está en [#97](issue-97.md). Operaciones debe cotejar por cliente el HTML, texto, XML, PDF, destinatario e importes antes de habilitar cada familia. No consta en esta ejecución una republicación de correo.

## T3.12 y T3.13 · Referencias de la campaña

Revisiones de referencia [#38](../reviews/issue-38.md), [#54](../reviews/issue-54.md) y [#59](../reviews/issue-59.md). Para #43 y #45–#47 se conservan [correcciones](T3.2.md), [reentrega y anulación](T3.3.md) y [promoción](T3.4.md). Los diez escenarios de simulación se verifican en local. [Matriz de aceptación](T5.16.md) separa los casos de lotes y restauración. El dictamen de cierre sigue pendiente.

## Revalidación de escenarios con simuladores locales · 19 de diciembre de 2026

En `0e56f30` pasaron las 1.377 pruebas sin integración. Se reprodujeron las ocho huellas de las tablas de familias y presentación. La selección de correcciones dio 23 pruebas, `fbe519219c3d`, y la de acciones documentales dio 12, `c7ea4798f4d0`. Estas últimas incluyen anulaciones y reentrega con ambas claves de transporte tras 30 días simulados.

| Caso de T3.2 | Ensayo local observado | Huella JUnit |
|---|---|---|
| 1 | Tras 50 se consulta conservando la clave. Se evita el reenvío que provocaría 43. | `a10a4c95075a` |
| 2 | El código de secuencial ya registrado mantiene turno y conciliación. | `fcfafc8579ba` |
| 3 | El código en proceso conserva el turno. Un ensayo separado adelanta 24 horas y verifica escalamiento y consulta. | `0e1598388322` |
| 4 | Incertidumbre tras envío y bloqueo del turno antes de consultar. | `d1360367a2bc` |
| 5 | Corrección del rechazo NAT 52 con clave original y autorización. | `50cdb0778614` |
| 6 | Con corrección habilitada, la causa 65 sigue impidiendo corregir. | `1fb76bc6297b` |
| 7 | Despacho de la corrección de 1042 después de 1044 sin retroceder el cursor. | `ebed382a0113` |
| 8 | Aceptación de la tarifa histórica y rechazo de la ausente. | `7ee7d458114a` |
| 9 | Dos notas competidoras no exceden el saldo. | `9ec535c6c880` |
| 10 | Exclusión entre reserva de nota y anulación en ambos órdenes. | `055bf4fc606d` |

Las huellas corresponden a las pruebas seleccionadas por caso. La cobertura de ramas aisladas no reproduce una campaña fiscal completa en AWS. Se generó localmente el RIDE base de las seis familias con datos sintéticos. La extracción de texto confirmó clave y RUC Proveedor en los seis PDF. La plantilla de referencia produjo HTML y texto. La guía no mostró USD y la retención totalizó 22,50. El segundo emisor de dev no tenía publicaciones personalizadas de correo ni RIDE. El simulador de entrega solo recibe metadatos. El contenido de la plantilla de referencia y la recepción real de adjuntos requieren verificaciones distintas.

## Entorno retirado de dev con simuladores · 19 de diciembre de 2026

Se verificaron los destinos de despacho, consulta y correo exclusivamente simulados para el segundo emisor. Se inicializaron seis series sin uso previo. La factura identificada se usó como referencia de ambas notas. Las otras cinco rutas devolvieron 403 y su código de familia antes de habilitar los indicadores. Tras el ensayo se restauró la ausencia original de los cinco campos mediante una actualización condicional. Ninguna plantilla fue publicada.

| Tipo | Comprobante | Admisión y repetición tras abrir un cliente nuevo | Estado y entrega |
|---|---|---|---|
| 01 | Factura | 202, mismo ID | AUTHORIZED y SENT |
| 03 | Liquidación de compra | 202, mismo ID | AUTHORIZED y SENT |
| 04 | Nota de crédito | 202, mismo ID | AUTHORIZED y SENT |
| 05 | Nota de débito | 202, mismo ID | AUTHORIZED y SENT |
| 06 | Guía de remisión | 202, mismo ID | AUTHORIZED y SENT |
| 07 | Retención | 202, mismo ID | AUTHORIZED y SENT |

Cada decisión COMMITTED coincidió con el documento y su marca temporal precedía la observación del 202. Se cotejaron seis recepciones distintas con sus pares de evidencia, la huella y versión del XML firmado, su validación estructural y la referencia al PDF autorizado del proveedor simulado. El historial registró 42 eventos contiguos y las seis autorizaciones. Se verificó el drenaje. La entrega no prueba recepción en un buzón real ni autorización en Celcer.
