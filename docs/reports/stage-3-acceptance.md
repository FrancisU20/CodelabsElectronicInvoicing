# Etapa 3 · Evidencia por familia

## T3.9 y T3.11 · Base de verificación

El 18 de diciembre de 2026, Desarrollo ejecutó 186 casos sintéticos en local sobre `2a22e11` con resultado satisfactorio. [Quality de la rama de #98](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/50424451530) corresponde a `539f281`. El entorno local usa datos de prueba y excluye integración. Cada huella identifica la selección de casos del módulo mediante los primeros 12 caracteres de SHA-256 de los pares JUnit `classname.name` ordenados y unidos con salto de línea, sin salto final. No identifica un comprobante.

| Familia | Precondición y resultado esperado en dev | Evidencia local observada | Estado de la prueba en dev |
|---|---|---|---|
| 01 | Factura nueva con comprador identificado, firma, tarifas y contadores para ambas notas | [Firma](../../tests/acceptance/test_sign_invoice.py), 35 casos, `92b7cf5dfa63` | Pendiente |
| 03 | Proveedor y causal válidos, entrega, corrección y bloqueo de producción | [Liquidación](../../tests/acceptance/test_purchase_settlement.py), 26 casos, `f0f7dd0b708b` | Pendiente |
| 04 | Factura nueva, límite acumulado sin ampliar por débito, tarifa histórica y exclusión ante anulación | [Crédito](../../tests/acceptance/test_credit_note.py), 26 casos, `899bd822bbf9` | Pendiente |
| 05 | Factura nueva, motivos e impuestos, devolución corregida y liberación del saldo | [Débito](../../tests/acceptance/test_debit_note.py), 34 casos, `14c26dffd446` | Pendiente |
| 06 | Destinatario y traslado válidos, corrección y correo con fecha sin importe | [Guía](../../tests/acceptance/test_remission_guide.py), 25 casos, `5df680d49b56` | Pendiente |
| 07 | Sustento 03 autorizado, detalle de retenciones, redondeo, corrección y total | [Esquema](../../tests/acceptance/test_withholding_schema.py), 26 casos, `abbd20978d84`, [entrega](../../tests/acceptance/test_withholding_delivery.py), 8 casos, `d99b622b49e0` | Pendiente |

## T3.10 · Entrega

[Presentación con marca](../../tests/acceptance/test_branded_ride.py), seis casos locales, `5612f9f143aa`. El RIDE de retención repite el sustento al cambiar de página. En 04 el generador admite marca y el servicio de entrega conserva la plantilla base según [#97](issue-97.md). Operaciones debe cotejar por cliente el HTML, texto, XML, PDF, destinatario e importes antes de habilitar cada familia. No consta en esta ejecución una republicación de correo.

## T3.12 y T3.13 · Estado pendiente

Operaciones debe acreditar en dev la puerta por familia, separación de emisores, versión y generación, XSD, firma, serie, decisión previa al 202, una recepción, autorización, repetición, feed y entrega. Debe comprobar ambas audiencias originales, alarmas y DLQ. La validación en celcer corresponde al propietario fuera de dev, incluidos los [casos 1, 5 y 7](../reviews/T3.2-sri-criteria.md). No se utilizaron certificados reales.

Revisiones de referencia [#38](../reviews/issue-38.md), [#54](../reviews/issue-54.md) y [#59](../reviews/issue-59.md). Para #43 y #45–#47 se conservan [correcciones](T3.2.md), [reentrega y anulación](T3.3.md) y [promoción](T3.4.md). Queda pendiente cotejar los diez escenarios de simulador y sus huellas individuales en dev. [Matriz de aceptación](T5.16.md) separa los casos de lotes y restauración. El dictamen de cierre sigue pendiente.
