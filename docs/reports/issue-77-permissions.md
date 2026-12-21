# #77 · Permisos de despliegue para certificación

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Resultado y alcance

La [decisión de aislamiento](../architecture/decisions/certification_permissions.md) y el [procedimiento de operación](../runbooks/certification_permissions.md) separan las cuatro políticas de CloudFormation de los tres límites de los roles de aplicación. El generador es independiente del perfil genérico que incluye producción fiscal. Este cambio no instala políticas ni despliega recursos.

Los 19 roles de certificación quedan distribuidos entre 17 funciones, un lector y una réplica. El rol de ejecución solo puede delegar las funciones a Lambda y la réplica a S3. La política inicial reserva la API y el pool. Después de verificar la identidad y obtener el identificador de la stack, el modo de operación habilita permisos para las rutas, integraciones, autorizadores y etapas de esa API.

La lista explícita de acciones de cada documento evita comodines de servicio. Por legibilidad, cuatro constructores declarativos de políticas superan las 30 líneas. La revisión conjunta de límites y permisos evita publicar roles sin su restricción correspondiente.

## Evidencia local

Ruff y formato sin hallazgos. Mypy estricto sobre 695 archivos sin errores. La suite sin integración completó 1.313 pruebas, con 37 excluidas.

- Con los mismos destinos sintéticos y entorno de empaquetado, dos de diez plantillas cambian contra `12387bc`. Solo difieren la fundación y Stage 2 de certificación. Con entornos virtuales diferentes también variaban las huellas de los paquetes por rutas de ejecutables y sus registros de instalación. No cambió el código de las funciones.
- En una copia temporal de `fafee46` del PR #209 se aplicó el diff sin conflictos. Pasaron ocho pruebas específicas. El piloto sintetiza ocho rutas JWT y conserva los identificadores lógicos de la API y el pool y los límites de los roles. El modo inicial no crea rutas, etapas, autorizadores ni integraciones.
- Los nombres de 216 acciones del paquete de operación se cotejaron con la [referencia de servicios de AWS](https://servicereference.us-east-1.amazonaws.com/). El mayor documento ocupa 5.711 caracteres de los 6.144 admitidos. Esta comparación no valida las condiciones de ejecución.
- Las pruebas comprueban roles, límites, delegación, ausencia de permisos de producción explícitos, identidad incorrecta, activación de la API y restricciones del registro de acceso.

## Recursos sin identificador previo y riesgos

El alcance global de ciertas acciones responde a la creación sin identificador asignado o a la falta de autorización por recurso. Se restringen el alta y etiquetado inicial de claves y el alta del pool mediante región y etiquetas. La creación de mappings exige el destino Lambda de certificación. La enumeración de streams y consultas de metadatos regionales pueden ver nombres de otros recursos. La entrega de logs que requiere [API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-logging.html) solo figura en la política posterior, condicionada al servicio intermediario y la región. El [catálogo de CloudWatch Logs](https://docs.aws.amazon.com/service-authorization/latest/reference/list_logs.html) no ofrece alcance por recurso para esas acciones.

Queda pendiente comprobar en AWS la propagación de etiquetas reservadas en altas y lecturas, las condiciones de [KMS](https://docs.aws.amazon.com/kms/latest/developerguide/tag-permissions.html), el contexto de llamada del registro de acceso y los permisos efectivos. Un rechazo detiene la operación sin ampliar permisos automáticamente. Exigir revisión del ensamblado y de quienes pueden pasar el rol. Las políticas de identidad y los límites no sustituyen el control de confianza de cada rol.

## Bloqueos operativos

Se verificaron el rol vinculado de API Gateway, la confianza en el servicio y su política administrada después del alta autorizada. La solicitud de cuota Lambda está abierta y la última lectura aplicada sigue en 10. Faltan el bootstrap autorizado, el paquete verificado de master, la validación en AWS y la aceptación fiscal. Ninguna prueba local demuestra capacidad en AWS.

## Revisión de permisos de los roles

La [tabla de autorización de IAM](https://docs.aws.amazon.com/service-authorization/latest/reference/list_iam.html) incluye `iam:PermissionsBoundary` para `DeleteRole` y `UpdateAssumeRolePolicy`. Con la política completa de identidades y recursos sintéticos, el simulador IAM permitió esas dos acciones y `CreateRole` al proporcionar el límite correcto. Con un límite distinto denegó las tres. Se conserva la condición y se comprueban las cinco acciones de escritura por rol. El simulador recibe el contexto explícitamente y no demuestra su propagación real.

Access Analyzer no emitió hallazgos para los siete documentos de cada modo con destinos sintéticos. La verificación de plantillas cubre las dos configuraciones, el conjunto de tipos de recursos, las etiquetas de claves, los roles sin políticas administradas adjuntas y los parámetros SSM. El piloto conserva una única ruta de construcción del pool y de la API. La activación se comprueba también contra los permisos de lectura y escritura y el conjunto de reglas habilitadas.

Con contexto sintético, el simulador permitió la consulta del pool, la API, el mapping y la clave de certificación con la condición esperada y denegó cada consulta al sustituir el propietario o la función. También permitió crear la entrega de logs con el servicio intermediario esperado y la denegó con otro valor. Estas pruebas no sustituyen la verificación de los valores que AWS transmite durante la creación. La copia combinada con el ajuste de audiencias pasó 1.320 pruebas locales con 37 exclusiones por integración.
