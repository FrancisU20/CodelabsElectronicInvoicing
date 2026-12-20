# Correo de prueba en dev

## Canal de la API

El [ADR 013](../architecture/decisions/dev_celcer.md) establece la entrega física para la campaña fiscal en dev. [El ensamblado de Celcer](../../infra/app.py) omite el perfil de SES y [la configuración de correo](../../infra/stage2_mail.py) excluye el envío y la recepción de eventos externos. El valor `PHYSICAL_DELIVERY` indica el canal registrado. Por sí solo no acredita que se entregó el documento.

Mantener los dos proveedores deshabilitados según el [procedimiento de dev](dev_celcer.md). No desplegar simuladores en AWS ni utilizar los parámetros, el conjunto de configuración o las colas del entorno retirado. Una entrada en el inventario privado de pruebas no habilita SES en Celcer.

## Comprobación aislada del transporte

Una comprobación del transporte requiere autorización expresa para el envío y el destinatario. No habilita el envío de comprobantes de Celcer.

1. Cotejar la cuenta de dev mediante STS con el perfil `codelabs-invoicing-dev` y la región del inventario. Confirmar que el remitente esté verificado, el envío habilitado y el destinatario autorizado para esa prueba. Revisar la lista de supresión y las restricciones de la cuenta. Si falta una condición, detenerse.
2. Generar fuera de línea un XML y un RIDE con identidad, firma y datos sintéticos. Comprobar firma, correspondencia del documento y clave del PDF. No leer certificados, expedientes fiscales ni documentos reales para esta prueba.
3. Usar un solo destinatario y el prefijo `[DEV]`. Identificar el ejercicio como prueba sin validez tributaria. Limitar el envío a un intento, con reintentos automáticos desactivados y constancia previa del intento. No cambiar políticas, controles de la aplicación ni identidades. Ante un resultado ambiguo, conciliar antes de considerar otro envío.
4. Separar aceptación de SES, entrega al servidor de destino y recepción en el buzón. Para la última, confirmar asunto y ambos adjuntos. Conservar únicamente resultados agregados y huellas abreviadas. No publicar direcciones ni identificadores del proveedor.

La prueba aislada no acredita la integración del worker con SES. Para habilitarla se requiere una decisión de arquitectura sobre los destinatarios permitidos, permisos, eventos de entrega, supresiones y reversión. Los controles de reintentos y fallos se prueban en local sin red.
