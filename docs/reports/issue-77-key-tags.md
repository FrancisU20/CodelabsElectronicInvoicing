# #77 · Incorporación de claves a la base de certificación

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Incidente

El paquete de master `13cd7e0` pasó Quality. Se comprobó la huella del ensamblado de la ejecución 49919373441. La primera alta terminó en ROLLBACK_COMPLETE. CloudTrail registró dos denegaciones de kms:TagResource durante CreateKey sin los parámetros originales. No permite atribuir el fallo a una etiqueta concreta. La segunda política intentó proteger las claves sin propietario con una denegación explícita. El simulador la aplicó a recursos concretos y permitió la operación sin identificador. KMS registró una denegación explícita también durante el alta. La variante se descartó.

Se comprobó por separado cada reversión. En la segunda, CloudFormation registró un identificador para la tabla cancelada, pero DynamoDB devolvió ResourceNotFoundException y no enumeró tablas. Antes de retirar cada pila fallida con autorización se verificó la ausencia de recursos de datos propios. No se reutilizó una clave anterior ni se habilitó producción fiscal.

## Decisión y comprobaciones

Se aplicó la [decisión de aislamiento](../architecture/decisions/certification_permissions.md) y el [procedimiento de importación](../runbooks/certification_permissions.md). Se crearon las dos claves con un intento por clave, conservación y rotación. La primera preparación de IMPORT rechazó DescribeKey inmediatamente después del cambio de versión de permisos. Una nueva preparación con la misma política solo propuso las dos importaciones. No se atribuye el primer rechazo a una causa confirmada.

La importación terminó en IMPORT_COMPLETE, con protección contra eliminación y ambas claves IN_SYNC. Se cotejaron políticas, identidad, rotación y alcance. KMS mostró InvoicingScope y no devolvió la etiqueta de pila. Se retiró el permiso temporal de etiquetado. El generador coteja el inventario privado con los recursos lógicos y físicos antes de producir ambos modos. La ejecución solo lee metadatos. Se restringieron los límites de trabajadores, lector y réplica por propósito. El cambio posterior de la base propuso once altas sin modificar las claves.

## Controles

- Guard, Ruff, formato y mypy estricto correctos. 1.325 pruebas locales sin integración. La síntesis de las definiciones de las claves coincidió con el ensamblado.
- Access Analyzer sin hallazgos en los cuatro documentos modificados. Se verificaron las versiones efectivas y que las acciones ajenas a KMS permanecen intactas.
- Simulador de IAM con 24 decisiones sobre claves de datos, certificados y ajenas. Se verificaron permisos de lectura, denegación de escrituras y aislamiento por uso y etiqueta. La simulación no demuestra capacidad en AWS.

## Aplicación

El ejecutor de CloudFormation conservó únicamente los cuatro permisos administrados de certificación, con confianza en CloudFormation. La base terminó en UPDATE_COMPLETE con protección frente al borrado. Se verificaron 13 recursos, la tabla activa inicialmente vacía, los cuatro depósitos vacíos y las dos configuraciones de réplica habilitadas hacia la clave prevista. Esto no acredita la replicación de un objeto.

Se crearon y verificaron los dos parámetros seguros y el control de correo con ambos proveedores desactivados. La revisión de Stage 2 mostró 172 altas, una API sin rutas y ningún cambio fiscal de producción.

## Detención de Stage 2

La creación de Stage 2 acabó en ROLLBACK_COMPLETE. CloudFormation acortó el prefijo automático de ReconcileBrevoCredits y el nombre resultante no coincidió con la autorización de events:DescribeRule. No se modificaron permisos de EventBridge. El tema de alarmas desapareció al revertir y la confirmación pendiente no acredita una suscripción activa.

El inventario conserva 17 grupos de registros y un pool de usuarios. Se comprobaron la identidad física de cada recurso, la retención y el alcance del pool. GetTemplateSummary identificó LogGroupName y UserPoolId para importación. Se conservó en privado la correspondencia de los 18 recursos. No se ejecutó tráfico de Celcer.

## Corrección de las reglas

La plantilla de certificación fija nombres distintos para las tres reglas bajo el prefijo ya autorizado. La comprobación de ambas audiencias coteja los nombres sintetizados con la política de consulta y el límite de longitud. Se mantienen las expresiones de horario, destinos y estados. Dev y producción fiscal mantienen los nombres automáticos.

La comparación de diez plantillas solo encontró diferencias en los tres nombres. La reimportación autorizada terminó en IMPORT_COMPLETE y conservó las 18 identidades físicas. Se activó la protección contra borrado. Los 17 grupos aparecen IN_SYNC. CloudFormation no incluyó el pool en la inspección de desviaciones. Se verificaron directamente en Cognito sus propiedades declaradas, incluida la restricción de alta administrativa, y la pertenencia a la pila.
