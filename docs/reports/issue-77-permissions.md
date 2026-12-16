# #77 · Permisos de despliegue para certificación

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

La lectura de IAM no encontró el rol vinculado de API Gateway. El alta de ese rol compartido requiere una decisión de operación independiente. La solicitud de cuota Lambda está abierta y la última lectura aplicada sigue en 10. Faltan el bootstrap autorizado, el paquete verificado de master, la validación en AWS y la aceptación fiscal. Ninguna prueba local demuestra capacidad en AWS.
