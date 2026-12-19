# RIDE con plantilla de emisor · #97

## Resultado

El generador aplicaba la plantilla de marca solo a la factura. Ahora el perfil XML determina el título y el bloque de información de las seis familias. La cabecera comparte marca, control fiscal, código de barras y color de acento. Las tablas de detalle repiten los encabezados. Se conserva el diseño genérico cuando no hay plantilla.

| Tipo | Contenido verificado |
|---|---|
| 01 | La muestra de factura conserva los mismos bytes de PDF. |
| 03 | Proveedor, domicilio, detalle de compra, pago e impuestos. |
| 04 | Factura modificada, fecha, motivo y valor de modificación. |
| 05 | Motivos, bases, tarifas, pagos y total. |
| 06 | Transporte, destinatario, sustento y bienes, sin total monetario. |
| 07 | Sujeto, período, parte relacionada, sustentos e impuestos con total retenido. |

## Evidencia

- Antes del cambio los cinco casos de `test_branded_ride_keeps_the_family_details` fallaron por ausencia de la imagen de marca. Pasan con la selección de plantilla compartida. La prueba de retención cubre dos sustentos.
- Se verificaron la firma y la correspondencia entre autorización y XML de las seis muestras de certificación. Se revisaron las seis páginas renderizadas y se comprobó la clave en cada PDF. No se emitieron documentos nuevos ni se sobrescribieron los originales.
- Ruff y formato correctos, 657 archivos. Mypy estricto sobre `src infra simulators tests` sin errores en 549 archivos. Pytest local con 905 pruebas aprobadas y 30 de integración excluidas. Guard contra `origin/dev` sin hallazgos.
- Se enviaron copias para revisión visual mediante SES de desarrollo, separadas del canal de eventos del worker. La aceptación del flujo de entrega y su trazabilidad se mantiene en #77.

## Alcance y reversión

Solo cambia la presentación de nuevas generaciones con plantilla. Sin cambios de infraestructura, plantillas publicadas, archivos fiscales, perfiles ni contratos. No hubo despliegue. Revertir el cambio del adaptador restaura el comportamiento anterior para las nuevas generaciones.

## Preguntas para el arquitecto

Ninguna.

## Alcance al integrar en dev

El adaptador genera las seis familias con plantilla cuando la recibe. La ruta de entrega de 04 conserva el RIDE base y el correo genérico según [T3.1](../reviews/T3.1.md). El cambio de presentación no modifica la selección del worker ni declara completada la aceptación de entrega de #77. La habilitación de marca para 04 requiere una selección persistida por familia que respete las revisiones previas.

Con 40 retenciones de un mismo sustento, la tabla de marca repite su referencia y las cabeceras al cambiar de página. La prueba sintética test_branded_withholding_repeats_support_on_each_page verifica el número de referencias frente al de páginas.
