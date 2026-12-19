# Custodia de firma por emisor y ambiente

Decisión de diseño de #215 que amplía los ADR 007 y 011. La habilitación operativa sigue pendiente.

## Responsabilidad

El administrador del emisor elige la custodia por ambiente. El permiso de emisión no permite cambiarla. El cliente nunca selecciona el custodio desde el cuerpo de una factura. La versión de política es independiente de la versión del certificado y cambia al reasignar la custodia.

La admisión conserva `signingCustody` y `custodyVersion` en el anchor y el encabezado. Las filas heredan el par del lote. La restauración usa la evidencia original. Los registros históricos sin ambos campos corresponden a `CODELABS_MANAGED` versión inicial 1. Un par incompleto o desconocido se rechaza. El cambio de custodio exige drenar pendientes y resolver las correcciones abiertas. No se reinterpretan documentos en vuelo. Un cambio de certificado dentro de la misma modalidad mantiene los controles de vigencia, huella y revocación.

## Firma

- `CODELABS_MANAGED` conserva el firmante de §9. Antes de consultar material privado y antes de firmar, el perfil vigente debe coincidir con la política del documento, incluso con caché caliente. La contraseña y el contenedor permanecen separados. El costo incluye almacenamiento, lecturas, KMS y auditoría.
- `CLIENT_MANAGED` requiere un conector saliente del cliente. Hasta habilitar ese contrato se rechazan admisiones nuevas antes de crear el anchor. Las consultas y la recuperación de decisiones previas se mantienen. No existe sustitución automática por el firmante local.
- El conector recibirá una solicitud durable por revisión después de adjudicar el número. Descargará por referencia el XML congelado y devolverá una referencia inmutable. El verificador deberá usar el certificado público registrado y comparar el contenido realmente firmado con el original mediante C14N inclusiva sin comentarios. Solo una respuesta válida podrá ganar la escritura condicional. La espera mantiene el turno sin retener una ejecución. El archivo previo tiene prioridad sobre una nueva firma.
- La emisión delegada requiere pruebas de posesión, aislamiento y revocación, permisos independientes, control de capacidad, recuperación y certificación por familia. El cliente opera el conector. Codelabs mantiene la admisión y el envío al SRI.

## Reversión

Antes de introducir perfiles explícitos se despliegan lectores compatibles en todos los consumidores. Mientras solo haya perfiles históricos es posible retirar el cambio. Una vez activada la política explícita se debe bloquear la admisión afectada y drenar las revisiones pendientes antes de volver a una versión que ignore la política. Se conserva la evidencia.

## Condición para habilitar cambios

El alta y el cambio de modalidad no se exponen en este incremento. Antes de cambiar una política se debe cerrar la admisión nueva del emisor en ese ambiente, esperar las solicitudes en curso y drenar reservaciones, lotes y correcciones. La API de administración deberá impedir que una solicitud que leyó la política anterior pueda reservar después del cambio. La prueba de intercalación debe cambiar el perfil entre la lectura y la reserva y comprobar que no quede un comprobante admitido sin firmante. No modificar el perfil directamente mientras haya tráfico.
