# C106 · Lector de certificados del piloto

## Diagnóstico

El alta llegó hasta el almacenamiento cifrado. La confirmación de la credencial devolvió HTTP 400. El firmante rechazó su configuración antes de leer el certificado. El rol de 64 caracteres generado por CloudFormation acortó el prefijo que esperaba la aplicación. El ARN instalado coincidía con el recurso de la pila. La comprobación local de las 18 funciones con tabla aisló el rechazo en el firmante.

## Decisión y alcance

El [ADR 015](../architecture/decisions/production_pilot.md) vincula nombre y ARN del lector de la pila. La plantilla comprueba el origen de ambas referencias y la aplicación verifica el ARN exacto. No cambia la confianza del rol, los permisos, el lector de Celcer ni la API fiscal.

## Verificación y operación

Las pruebas cubren un nombre truncado, otra cuenta, un nombre distinto y el desvío de una o ambas referencias hacia otro rol. Verificar la configuración física tras desplegar. En caso de retorno, revertir configuración y código juntos y conservar cerrada la emisión. Mantener el historial de auditoría. Ante un alta vencida, repetir el procedimiento de custodia con aprobación vigente. Nunca activar por edición de la tabla.
