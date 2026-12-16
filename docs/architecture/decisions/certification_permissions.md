# Aislamiento del despliegue de certificación

## Contexto

El ambiente de pruebas del SRI comparte cuenta AWS con producción fiscal. La opción `prod` de `bootstrap_policy` contempla ambos ambientes. El operador necesita una alternativa exclusiva antes del primer despliegue. La [herencia de etiquetas de API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-tagging-supported-resources.html) documentada para V1 no garantiza la protección de las rutas HTTP V2.

## Decisión

El operador instala tres límites externos y asigna cuatro políticas de ejecución al rol de CloudFormation del bootstrap, sin permisos heredados. Cada rol nuevo necesita el límite de su categoría. Los permisos efectivos de una función dependen de la intersección con su política individual. El rol de despliegue no puede modificar esos límites. Solo delega roles de funciones a Lambda y el de réplica a S3. La sesión del firmante conserva el alcance por emisor y versión.

La primera publicación conserva una API de certificación sin rutas. El segundo conjunto de permisos para API Gateway usa el identificador físico que devuelve la stack verificada. Nunca se pasa el identificador como argumento libre. La desactivación mantiene ese permiso hasta terminar la reversión.

## Consecuencias

Las condiciones de etiqueta y de llamada entre servicios deben verificarse en AWS. Si falta el contexto requerido se detiene la creación. No se autoriza ampliar el acceso regional para resolver un rechazo. La futura habilitación fiscal de producción requiere su propia revisión del rol de ejecución. El responsable de operación controla el inventario, la versión de cada política y las dos aprobaciones del diff.
