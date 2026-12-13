# Correo transaccional con SES en dev

El worker de dev etiqueta el asunto con `[DEV]`. Solo usa SES para pares exactos de emisor y destinatario aprobados para las pruebas. Los demás pares siguen usando el simulador cuando el control de correo permite el envío. Si SES está deshabilitado o con el circuito abierto, los avisos de los pares autorizados quedan diferidos.

## Habilitación

1. Usa el perfil `codelabs-invoicing-dev` en `us-east-1` y coteja `aws sts get-caller-identity` antes de operar. Completa primero el despliegue de los simuladores y la etapa 2 según el [reporte de T2.10](../reports/T2.10.md#integración-en-dev-francisco).
2. Verifica en SES la identidad exacta del remitente en dev. El buzón debe poder recibir y confirmar el enlace de verificación. En el sandbox, el destinatario de prueba también debe estar verificado. Si se solicita acceso de producción de SES para esta cuenta, describe el uso transaccional en dev con comprobantes sintéticos y destinatarios de prueba autorizados.
3. Agrega `stage2.devSes` a la configuración privada que usa `INVOICING_CDK_TARGETS` en tu terminal. Guarda esa configuración fuera de Git y de las variables de GitHub Actions porque aparece en el ensamblado sintetizado. Usa esta forma con los valores aprobados en tu entorno.

   ```json
   {
     "sender": "documents@example.invalid",
     "allowlist": {
       "synthetic-issuer": ["mailbox@example.invalid"]
     }
   }
   ```

4. Revisa el diff de `DevStage/invoicing-dev-stage2` antes de desplegar. El permiso `ses:SendEmail` corresponde solo al worker y a la identidad, conjunto de configuración y destinatarios autorizados. El conjunto `invoicing-dev-delivery` publica eventos de entrega, rebote, queja y retraso al tema SES de dev.
5. Lee `/invoicing/dev/email/control` en SSM y conserva el modo y los campos de ingreso aprobados. Activa `ses` únicamente para la prueba autorizada. Emite un comprobante con datos sintéticos para un par permitido y verifica en el buzón el remitente, el prefijo `[DEV]`, los adjuntos y el evento de entrega asociado al intento existente. Con otro destinatario sintético del mismo emisor, verifica que el simulador procesa el aviso.

Para desactivar el envío real, conserva los demás campos del parámetro SSM y cambia `ses` a `false`. La caché del control dura hasta diez segundos. Los envíos ya aceptados por SES pueden completar su entrega.
