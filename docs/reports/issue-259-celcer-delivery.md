# #259 · Entrega de Codelabs en dev Celcer

## Resumen

El 20 de diciembre de 2026 Operaciones desplegó la revisión `e3222ad` del [PR #263](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/263) exclusivamente en Stage 2 de dev, ambiente fiscal 1.
Una factura 01 pasó por REST, firma, recepción, autorización y dos avisos de SES. El titular confirmó en su buzón los dos diseños y los adjuntos.
La salida quedó cerrada tras la prueba. La recepción de eventos continúa activa. La evidencia cubre un emisor y un buzón.

## Archivos

| Archivo | Cambio |
|---|---|
| [ADR 013](../architecture/decisions/dev_celcer.md), [catálogo](../architecture/decisions/template_catalog.md) y [procedimiento](../runbooks/dev_ses.md) | Excepción autorizada, publicación y cierre |
| [Configuración](../../infra/stage2_settings.py), [pila](../../infra/stage2_stack.py), [permisos](../../infra/stage2_permissions.py), [correo](../../infra/stage2_mail.py) y [alarmas](../../infra/stage2_alarms.py) | Perfil privado independiente, IAM, SES, SNS y vigilancia |
| [Composición](../../src/invoicing/composition/mail.py), [emisor](../../src/invoicing/application/delivery/guarded_email_sender.py) y [eventos](../../src/invoicing/adapters/email/email_event_handler.py) | Destino limitado y eventos del tópico autorizado |

## Invariantes de AGENTS.md tocados

| Número | Garantía | Evidencia |
|---|---|---|
| 1, 3, 4 y 6 | Decisión antes del acuse, recepción única y turno libre | Diario, par de recepción y contador |
| 7 y 10 | Celcer, catálogo por emisor, publicador separado del ERP y envío limitado por IAM | Pruebas de síntesis y aislamiento en [trazabilidad](../architecture/TRACEABILITY.md) |
| 8, 12 y 13 | Control de supresiones, independencia fiscal y avisos distintos | Pruebas de cierre y tema ajeno, expediente por intento y dos eventos de entrega |
| 9 | Transiciones consecutivas | Lectura fuerte de los últimos 41 eventos del emisor, siete de esta factura |

## Pruebas

### Preparación

- Guard sin hallazgos. Ruff sin errores, 989 archivos con formato correcto. Mypy sin incidencias en 768 archivos. Distribución y síntesis correctas. Pasaron 1.760 pruebas locales con 37 integraciones excluidas y el control Quality de GitHub. Se verificaron el control de grupo con rol válido, la restricción de destinatarios, el catálogo de otro emisor y las alarmas de reputación.
- CloudFormation registró 26 altas y 16 modificaciones directas, con 15 referencias indirectas a ARN. Sin bajas. Se cotejaron la plantilla, el paquete de las 17 funciones, seis mapeos habilitados, cinco destinos programados y dos integraciones de API. No cambió la asignación de capacidad masiva.
- El catálogo de Celcer estaba vacío. El rol dedicado publicó por URL AWS_IAM con HTTP 200 en ambos canales. La generación pasó de 0 a 1. La revisión 1 de correo tiene huella de archivo `f66671ae33b5` y la de RIDE `d82dc15cbba2`. Se verificaron el propietario, las definiciones y el logo contra el archivo versionado.
- Antes de abrir la ventana, los 508 registros de entrega eran físicos. Los dos documentos en conciliación carecían de destinatario de correo. La cola de entrega y las DLQ estaban vacías. Se comprobaron remitente, destinatario autorizado, supresiones, cadena, vigencia y revocación del certificado. No hubo reentregas ni lotes nuevos.

### Resultado funcional

| Control | Observado |
|---|---|
| REST | Un POST y HTTP 202 en 4,13 s. La decisión COMMITTED ya existía al observar el acuse |
| Celcer | Una recepción RECIBIDA, una autorización y una revisión fiscal. Siguiente turno 4, sin reserva en vuelo |
| Evidencia fiscal | Firma y XSD válidos. Coincidencia del XML con la autorización. Huellas SHA-256 abreviadas del XML autorizado `6592c6e6554b` y PDF `9ad5a00b6bb1` |
| Provisional | Evento DELIVERED a las 18:02:28 de Ecuador. XML firmado de 8.747 bytes y RIDE de 36.334 bytes |
| Autorizado | Evento DELIVERED a las 18:02:32. XML autorizado de 10.174 bytes y RIDE de 36.400 bytes |
| Recepción | Dos intentos de distinto propósito, cada uno con su evento archivado en S3 y aplicado en tabla. Se cotejaron destinatario, versión de los adjuntos, selección de ambas plantillas, pie e imágenes en los PDF. El titular confirmó los dos correos, la marca, el XML y el PDF |
| Cierre | A los 32,12 s del inicio del POST se habían observado autorización y ambas entregas. Se cerró SES y se verificó tras vencer la caché. Brevo siguió cerrado. 41 alarmas OK, 12 colas revisadas, solo dos consultas anteriores en la cola de autorización |

La hora de entrega procede del evento del proveedor. Los tiempos de REST y de observación incluyen red y sondeo. La prueba confirma el flujo normal de 01 y la secuencia observada. No acredita casos adicionales de §17. P-03, P-11 y P-15 conservan sus requisitos de fallo, concurrencia o volumen. No se volvió a emitir la factura ni se alteraron los expedientes de las otras familias. Los escenarios de reintento se verifican por separado.

### Operación y costo

En el minuto de las 23:02 UTC, CloudWatch devolvió 34 invocaciones de Lambda, cero errores, cero limitaciones y cero cambios de estado de alarma. La ventana incluye actividad de fondo. CloudTrail registró una llamada del firmante a AssumeRole y una de la sesión de firma a GetParameter, ambas sin error. Este dato acredita una lectura en frío, sin medir saturación.

Las ocho alarmas nuevas cubren errores de ingreso, incertidumbre, cuota diferida, suspensión por emisor y dos umbrales para rebotes y quejas. Con una métrica estándar por alarma, su [precio de referencia](https://aws.amazon.com/cloudwatch/pricing/) suma USD 0,80 por mes completo antes de créditos. Los dos mensajes representan aproximadamente USD 0,00021 de [transporte SES](https://aws.amazon.com/ses/pricing/), considerando 91.655 bytes de adjuntos sin codificar. Se excluyen servicios auxiliares, redondeos y franquicias.

El corte de Cost Explorer previo a esta emisión devolvió USD 0,4110 estimados para el día de dev, con 13 servicios. El detalle horario está deshabilitado. Ninguno de esos importes es la factura atribuible al ensayo de volumen. Se conserva el [modelo del punto 11](issue-259-volume-cost.md).

## Desviaciones de la arquitectura

El [ADR 013](../architecture/decisions/dev_celcer.md) incorpora una excepción operativa de correo para un solo par autorizado. La ventana se cierra por control de SSM. El filtro de destinatario no distingue documentos del mismo par. No abrirlo con avisos pendientes o productores concurrentes.

## Preguntas para el arquitecto

La habilitación acotada de dev quedó resuelta. Para la recuperación física siguen vigentes las condiciones de [T5.15](../runbooks/restore.md).

## Pendiente para Francisco

La preparación para producción sigue parcial. Faltan dos recuperaciones físicas en un destino aislado fuera de AWS dev con corte ERP, retorno, RPO y RTO, la medición de capacidad y costo atribuible de P-15 y el dictamen integral. Las [excepciones fiscales](stage-3-acceptance.md) se comprobarán solo si se presentan de forma natural. Esta prueba no habilita otros emisores ni producción.
