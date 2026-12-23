# Catálogo y propiedad de las plantillas

## Decisión

La aplicación guarda las definiciones de correo y RIDE en DynamoDB. El ámbito de una plantilla es el emisor y el ambiente fiscal, dentro del despliegue. Un registro de propiedad vincula ese ámbito con el cliente comercial. La identidad del ERP y el propietario comercial son conceptos independientes.

Cada edición crea una revisión inmutable. La publicación mueve el puntero con una condición de generación y escribe el registro del actor dentro de la misma transacción. Para revertir se publica una revisión anterior con una nueva generación. La operación requiere comprobar la propiedad y la existencia de la revisión.

## Activación

La primera implementación es interna. Codelabs es el dueño de sus dos plantillas y Operaciones realiza la primera publicación. El acceso de publicación se limita al emisor y ambiente autorizados mediante una identidad separada de las credenciales del ERP. En dev Celcer, el perfil explícito del [ADR 013](dev_celcer.md) habilita el publicador interno por URL Lambda con AWS_IAM y el rol dedicado. El lector de entrega solo puede consultar el catálogo de ese emisor en CERTIFICATION. La publicación aplica a futuras selecciones y conserva los documentos ya fijados.

Para habilitar el renderizado se conservará fuera de PITR una copia verificable de la revisión publicada. La entrega fijará la versión de correo por solicitud y el RIDE fijará su versión por documento, revisión fiscal y variante. El registro durable hará reutilizable esa selección después de un fallo o una restauración. Las variables de renderizado se validarán y escaparán al publicarlas y utilizarlas. La disponibilidad de un catálogo en memoria o en DynamoDB por sí sola no habilita el envío con una plantilla.

[Issue 27](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/27)

## Archivo y selección para la primera activación en dev

La publicación archiva cada candidato bajo `templates/` con una clave que incluye su SHA-256. En la misma transacción que actualiza `ACTIVE` y escribe la auditoría, se vincula la revisión con la evidencia elegida. Un candidato que pierde la carrera queda inerte. Una revisión publicada mantiene su referencia y un cambio de logo requiere otra revisión. Para las revisiones anteriores al vínculo, la auditoría confirmada identifica la evidencia recuperable. Al revertir, se publica la revisión histórica con una generación nueva.

El diario fija la plantilla de correo por solicitud antes de iniciar el intento. El generador privado fija la plantilla del RIDE por emisor, ambiente, documento, revisión fiscal y variante. Antes de fijar un candidato, ambos canales validan la referencia versionada, el ámbito y el hash. El generador valida sin acceso a DynamoDB. Una selección anterior se reutiliza y se verifica por referencia exacta. Un archivo ausente o inválido detiene la entrega. Una selección inválida existente requiere recuperar su evidencia exacta o una decisión operativa por caso. Instalar los lectores compatibles con ambas formas de clave antes de habilitar el nuevo publicador.

Una plantilla con variables nuevas se publica después de instalar el código que las entrega. Antes de volver a un paquete anterior, publicar de nuevo la revisión que ese paquete admite y comprobar que no queden entregas pendientes con la revisión nueva.

La primera operación administrativa de dev usa una URL de Lambda autenticada con IAM. Valida el ARN de la sesión de Operaciones, toma el actor del contexto autenticado y limita las escrituras al emisor sintético de Codelabs en certificación. El permiso de IAM Identity Center se asigna al usuario autorizado y está limitado a invocar esa URL.
