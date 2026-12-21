# #259 · Alcance del generador de permisos de dev

## Causa y cambio

El argumento de cuenta `dev` se usaba también como nombre del entorno físico. Eso dirigía los permisos de S3, DynamoDB y restauración a la instalación retirada. La prueba usaba esa misma instalación ficticia como referencia.

[El generador](../../infra/bootstrap_policy.py) conserva la interfaz de consola y usa el destino y la pila de [Celcer](../architecture/decisions/dev_celcer.md). La base contiene una tabla y cuatro depósitos. El permiso de administración de políticas de restauración queda limitado al prefijo `invoicing-dev-celcer-foundation-RestoreInventoryAccess` con el sufijo generado por CloudFormation.

Los permisos de almacenamiento de dev se derivan de las [acciones de infraestructura](../../infra/foundation_actions.py). Se normaliza el tipo de cuenta antes de seleccionar los permisos. Se excluyen la réplica, las operaciones sobre filas, el listado de los depósitos fiscales y el acceso directo a objetos fiscales. La lectura de objetos de despliegue permanece en el depósito CDK. Las acciones de ciclo de vida se reservan al diario, evidencia fiscal y staging. Object Lock solo corresponde al diario y a la evidencia fiscal.

## Validación y límites

La [prueba](../../tests/unit/infrastructure/test_bootstrap_policy.py) compara los ARN con la plantilla sintetizada con cuentas ficticias. Antes del cambio fallaron tanto la comparación de almacenamiento como la de la política de restauración. La prueba falló al reintroducir por separado los nombres antiguos, la selección incorrecta por texto y el permiso de listado. Se compararon con la revisión anterior los documentos de permisos de la base productiva, la composición histórica de pruebas y los generadores de producción y evidencia. Los cuatro resultaron idénticos. La síntesis sin consultas conservó las seis plantillas generales y las dos de Celcer.

La política de dev omite `s3:ListBucket` para impedir la enumeración de rutas fiscales. [HeadBucket](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadBucket.html) también requiere esa acción. Si un ejecutor necesita esa comprobación, detener el alta y revisar el acceso antes de instalar la política. La síntesis local no demuestra que CloudFormation pueda realizarla.

Se conservan las acciones previas de identidad y gestión de claves. El alcance global de `kms:CreateKey` corresponde a la creación previa a la existencia del ARN. El generador no acredita los permisos efectivos ni el estado de una cuenta. Se requiere revisión y autorización independiente para aplicar cualquier cambio de IAM. El [procedimiento de cuentas](../runbooks/accounts.md) mantiene separado el alta de evidencia.

## Retorno

Ante diferencias, suspender la instalación y conciliar el inventario con el [mapa operativo](../architecture/decisions/dev_celcer.md#mapa-operativo). No instalar la política anterior ni recrear recursos del simulador. Sin preguntas de arquitectura abiertas.
