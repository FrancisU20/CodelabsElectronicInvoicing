# ADR 015 · Preparación del primer emisor

Codelabs aprueba para #259 la preparación local de un único emisor. Esta decisión precisa §10.2 y §15. Mantiene la [separación de ambientes](dev_celcer.md), la [custodia de Codelabs](signing_custody.md) y los límites SOAP. La apertura fiscal requiere una decisión independiente de T5.17.

## Identidad y alcance

El perfil opcional `stage2.productionPilot` solo se aplica en la fundación de producción con ambiente fiscal 2. Requiere un emisor, un titular de catálogo, un remitente, un rol de publicación de la misma cuenta, capacidad de contingencia y destino de alarmas. Sin el perfil se conserva la configuración anterior. Se rechazan la combinación con el destino de Celcer, las audiencias externas y el piloto de certificación.

El ERP tiene un cliente de consulta de documentos y cambios. Otro cliente permite administrar la credencial bajo aprobación independiente. La creación de estos clientes no concede acceso a emisores. Los permisos de negocio deben darse de alta aparte. La preparación elimina las rutas de escritura, el permiso para administrar series y la escritura del rol de la API. La aplicación vuelve a verificar los permisos. Una consulta pendiente devuelve 404 con `ADMISSION_NOT_CONFIRMED` y deja la activación al proceso de recuperación.

El firmante solo puede asumir la identidad lectora con la etiqueta del emisor del piloto. La aplicación valida ambiente y emisor. El publicador usa su propio rol IAM y el titular del catálogo. No se copian identidades, contraseñas, plantillas, documentos ni series desde dev.

## Trabajo pendiente y recuperación

Se conectan los cinco consumidores, el flujo de cambios de DynamoDB, el conciliador y los procesos de mantenimiento. **Un despliegue de este perfil puede ejecutar efectos pendientes del emisor** aunque la API de admisión siga cerrada. Antes de usarlo se requiere inventario vacío o conciliado de tabla, colas, tareas y evidencias, autorización de operación y verificación de la cuenta. Un evento de origen ajeno se rechaza. Un mensaje de otro emisor falla individualmente, registra la métrica del consumidor y sigue la política de reintento y cola de errores. No se autoriza su efecto.

El emisor ocupa el primer grupo de recuperación de los cuatro existentes. Conservar el mapa durante restauración y retorno. La huella de la solicitud de recuperación incluye el mapa. El origen permanece con escritura bloqueada y solo se admite el nombre de tabla previsto con sufijos de restauración válidos. Antes de añadir empresas se debe planificar y validar el reparto de grupos sin mover trabajo en curso.

## Correo

SES es el proveedor principal. La contingencia usa dos SecureString independientes bajo el prefijo de correo del piloto. Solo el conciliador horario lee la referencia de saldo y solo el trabajador de entrega recibe la de envío. El ingreso de eventos requiere su propio secreto de autenticación del webhook, incluso para inicializar el receptor de SNS. El valor y el alcance reales de cada credencial se comprueban al aprovisionar. Los controles de pausa, supresión, saldo y circuito siguen vigentes. Un fallo de correo no limita la admisión fiscal. En Celcer se conserva exclusivamente la excepción controlada de SES.
