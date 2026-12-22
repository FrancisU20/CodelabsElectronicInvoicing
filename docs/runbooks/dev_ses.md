# Correo de prueba en dev

## Canal de la API

El [ADR 013](../architecture/decisions/dev_celcer.md) mantiene la entrega física por defecto. `PHYSICAL_DELIVERY` indica el canal registrado. El perfil anterior `devSes` no abre la salida de Celcer. Nunca restaurar simuladores ni sus colas.

1. Validar STS de dev, región, identidad SES verificada, estado del buzón y autorización del titular para el documento y sus avisos. Configurar en el inventario privado `stage2.devCelcerDelivery` con `sender` y `allowlist` para un emisor con grupo asignado y un buzón. Verificar `devTemplatePublisherRoleArn`. No exportar el inventario ni el ensamblado a Git o logs.
2. Desplegar según [dev Celcer](dev_celcer.md) con ambos proveedores cerrados. Revisar IAM de remitente y destino, el conjunto de configuración, el tópico SNS y suscripción, las métricas de errores, aplazamientos, incertidumbre, suspensión, rebotes y quejas.
3. Usar el rol dedicado de la misma cuenta y la URL del publicador comprobada contra Lambda. Firmar con SigV4. Publicar por canal con generación esperada solo si procede. Verificar propiedad, revisión, logo y copia archivada por hash. No sobrescribir una publicación concurrente.
4. Aislar la ventana del emisor. Verificar en la tabla y las colas que no hay entregas pendientes del par ni otros productores activos. Si no se puede asegurar exclusividad, detenerse. Verificar las supresiones. En `/invoicing/dev-celcer/email/control` comprobar la versión y modificar únicamente `ses` a verdadero. Esperar la renovación de la caché.
5. Admitir solo el comprobante aprobado con `deliveryEmail` del buzón autorizado. Comprobar decisión, revisión, fijación de plantillas, avisos, XML, RIDE y eventos. Si hay incertidumbre, consultar el expediente y los eventos sin reenviar.
6. Cerrar `ses`, verificar el control tras la caché y mantener activo el ingreso SNS. Revisar pendientes antes de otra apertura. Para revertir una plantilla publicar la revisión anterior con una generación nueva. Conservar los diarios. No cambiar la numeración.

## Comprobación aislada del transporte

Una comprobación del transporte requiere autorización expresa para el envío y el destinatario. No habilita el envío de comprobantes de Celcer.

1. Cotejar la cuenta de dev mediante STS con el perfil `codelabs-invoicing-dev` y la región del inventario. Confirmar que el remitente esté verificado, el envío habilitado y el destinatario autorizado para esa prueba. Revisar la lista de supresión y las restricciones de la cuenta. Si falta una condición, detenerse.
2. Generar fuera de línea un XML y un RIDE con identidad, firma y datos sintéticos. Comprobar firma, correspondencia del documento y clave del PDF. No leer certificados, expedientes fiscales ni documentos reales para esta prueba.
3. Usar un solo destinatario y el prefijo `[DEV]`. Identificar el ejercicio como prueba sin validez tributaria. Limitar el envío a un intento, con reintentos automáticos desactivados y constancia previa del intento. No cambiar políticas, controles de la aplicación ni identidades. Ante un resultado ambiguo, conciliar antes de considerar otro envío.
4. Separar aceptación de SES, entrega al servidor de destino y recepción en el buzón. Para la última, confirmar asunto y ambos adjuntos. Conservar únicamente resultados agregados y huellas abreviadas. No publicar direcciones ni identificadores del proveedor.

La prueba aislada no acredita la integración del worker con SES. Los controles de reintentos y fallos se prueban en local sin red.
