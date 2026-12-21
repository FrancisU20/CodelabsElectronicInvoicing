# C106 · Preparación del primer ERP

## Alcance

[ADR 015](../architecture/decisions/production_pilot.md) conserva el cierre predeterminado. El candidato local solo admite facturas individuales del conector de Codelabs en la serie aprobada. Su generación fiscal y los permisos del ERP se administran aparte.

## Evidencia de producción

El rol exclusivo publicó una vez cada original de correo y RIDE de master. Se verificaron generación inicial, titular, huella, versión de objeto, contenido con logo, cifrado KMS y registro de publicación. El trabajador de entrega consulta el catálogo del emisor. Tanto este trabajador como el generador de RIDE pueden leer versiones bajo `templates/*`. Conviene acotar ese permiso antes de incorporar más emisores.

El certificado está activo y el contador conserva el corte confirmado. No hay adjudicación del siguiente número, generación fiscal ni permiso del ERP para el emisor. Cognito ofrece consulta y cambios. La API carece de ruta y permisos de almacenamiento para emitir. El remitente, DKIM, MAIL FROM y los eventos de SES están configurados. Los envíos siguen pausados. No se enviaron mensajes ni se solicitaron autorizaciones fiscales.

## Verificación local y límites

Se comparó el perfil cerrado con la plantilla instalada excluyendo el código empaquetado. El candidato agrega una ruta y modifica la API, su política, el servidor de recursos y el cliente de Cognito. Las pruebas sintéticas cubren el rechazo de otras series y clientes, la revocación, la repetición idempotente, las restricciones del diario, la tabla restaurada y el retorno cerrado. La síntesis se limita a configuración. No prueba el acceso efectivo del futuro escritor en AWS.

La revisión reprodujo tres omisiones en la validación del paquete. Se rechazaron en pruebas la sustitución de la serie por una partición de lotes, la falta de acceso al diario o a su cifrado y la pérdida de lectura del cliente. El mismo verificador se aplica al cambio y al retorno. También se cotejaron las operaciones de reserva y activación de una factura sintética con los permisos del candidato.

El control de alcance, Ruff y mypy pasaron. La suite local completó 1.932 pruebas sin integración. En la comprobación independiente, los dos paquetes sintéticos válidos pasaron y se rechazaron doce variantes alteradas.

## Pendiente de aprobación

Revisar el build integrado, el diferencial y los permisos efectivos antes de desplegar. Cotejar el cliente con Cognito, confirmar que el corte permanece intacto y decidir la habilitación fiscal y del correo por separado. Para detener nuevas admisiones, pausar el acceso, conciliar las pendientes y restituir el perfil cerrado conservando el contador y las evidencias.
