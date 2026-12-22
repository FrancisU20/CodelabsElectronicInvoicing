# ADR 015 · Preparación del primer emisor

Codelabs aprueba para #259 la preparación de un único emisor en ambiente 2. Esta decisión precisa §10.2 y §15. Mantiene la [separación de ambientes](dev_celcer.md), la [custodia de Codelabs](signing_custody.md) y los límites SOAP. La apertura fiscal requiere una decisión independiente de T5.17.

## Custodia y aprobaciones de Codelabs

El titular confirmó para el primer piloto de #259 que Codelabs es el único custodio del certificado, la contraseña, las evidencias y las autorizaciones operativas. El piloto prescinde del custodio independiente del ensayo retirado. El ERP solo usa la API REST. El emisor acredita la representación y Codelabs verifica su vigencia, la cadena y la huella. El rol que registra esa constancia se mantiene separado de la función de alta.

Operaciones de Codelabs registra por separado las decisiones de congelación, validación, cambio y retorno con el alcance, la revisión y la identidad de cada ejecución. Se mantiene una cuenta de evidencia separada bajo control de Codelabs. Las decisiones no autorizan otra operación ni sustituyen la aprobación de apertura fiscal de T5.17.

## Identidad y alcance

El perfil opcional `stage2.productionPilot` solo se aplica en la fundación de producción con ambiente fiscal 2. Requiere un emisor, un titular de catálogo, un remitente, un rol de publicación de la misma cuenta, capacidad de contingencia y destino de alarmas. Sin el perfil se conserva la configuración anterior. Se rechazan la combinación con el destino de Celcer, las audiencias externas y el piloto de certificación.

El ERP tiene un cliente de consulta de documentos y cambios. Codelabs usa otro cliente para administrar la credencial previa validación interna. La creación de estos clientes no concede acceso a emisores. Los permisos de negocio deben darse de alta aparte. La preparación elimina las rutas de escritura, el permiso para administrar series y la escritura del rol de la API. La aplicación vuelve a verificar los permisos. Una consulta pendiente devuelve 404 con `ADMISSION_NOT_CONFIRMED` y deja la activación al proceso de recuperación.

El firmante solo puede asumir la identidad lectora con la etiqueta del emisor del piloto. La aplicación valida ambiente y emisor. El publicador usa su propio rol IAM y el titular del catálogo. No se copian identidades, contraseñas, plantillas, documentos ni series desde dev.

### C106 · Candidato de facturación individual

La ausencia de `stage2.productionPilot.invoiceSeries` conserva la preparación cerrada. Solo se acepta el valor explícito `001-001` con emisor y titular de catálogo `codelabs`. El candidato añade al conector gestionado `invoicing/documents.write` y únicamente la ruta fiscal `POST /v1/issuers/{issuerId}/invoices`. Se excluyen lotes, otros tipos y administración de series. C107 amplía las operaciones admitidas. Codelabs operará desde Postman con numeración automática según §7.2. La configuración de la ruta por sí sola no cambia la modalidad. Antes de abrir se debe verificar el corte del titular, la ausencia de trabajo y la modalidad del contador. Una serie ya inicializada requiere el [cambio de modalidad](../../runbooks/deploy_prod.md#cambiar-la-modalidad-de-una-serie) aprobado y comprobado con la escritura cerrada. Conservar el corte y prohibir la reasignación de números.

La API comprueba el cliente de Cognito y lee de nuevo la autorización del cliente y del emisor en cada escritura. Verifica el tipo 01 y la serie antes de admitir o recuperar una respuesta idempotente. Solo escribe en el prefijo de admisiones del emisor en el diario y en las particiones transaccionales necesarias. La adjudicación y el envío siguen en los trabajadores fiscales.

El verificador con `--prepared` exige cierre. El candidato requiere comprobar por separado permisos efectivos, identificador físico del conector, generación fiscal, corte, estado del correo y decisión expresa de apertura. Antes de volver al perfil cerrado se pausa el acceso y se concilian solicitudes en curso. No se rebobina la serie ni se eliminan evidencias.

### C107 · Ciclo de vida de la factura

El candidato de C106 incorpora cuatro rutas de escritura con el mismo cliente, emisor y serie `001-001`: notas de crédito, correcciones, reentregas y anulaciones. Sustituye la exclusión de esas operaciones en C106. Los lotes, los demás tipos y la administración de series siguen cerrados.

La API acepta los tipos 01 y 04. En una corrección verifica el tipo y la serie antes de consultar el documento. El rol agrega la partición de la serie `04` y la comprobación condicional de `DOC#*` dentro de `TransactWriteItems`, que exigen las reentregas y el resultado de una anulación.

Instalar el paquete no habilita las notas de crédito ni las correcciones. Cada una exige su indicador en el perfil del emisor, `creditNoteEnabled` y `correctionEnabled`. La serie `04` se inicializa con el corte confirmado por el titular y usa numeración `EXTERNAL`, por lo que cada solicitud incluye `secuencial`. Las reentregas y las anulaciones quedan disponibles al instalar. Una anulación registra el trámite que el titular realiza en el portal del SRI y no lo sustituye.

### C108 · Todos los comprobantes y lotes

El candidato incorpora las rutas de nota de débito, liquidación de compra, guía de remisión, retención y lotes con el mismo cliente, emisor y serie `001-001`. Sustituye las exclusiones de C106 y C107 sobre esas operaciones. La carga de archivos y la administración de series siguen cerradas.

La API acepta los seis tipos y verifica la serie en cada solicitud. En un lote exige las filas en el cuerpo y comprueba que todas pertenezcan a la serie. El rol agrega las particiones de las series nuevas y `BATCH#*`, sin acceso a `staging/` ni `manifests/`.

Instalar el paquete no habilita ningún tipo. Cada uno exige su indicador en el perfil del emisor, `debitNoteEnabled`, `purchaseSettlementEnabled`, `remissionGuideEnabled` y `withholdingEnabled`, y su serie inicializada con el corte confirmado por el titular. Estas series usan numeración `EXTERNAL`. Se inicializa primero la serie y después se activa el indicador, porque la admisión de estos tipos no comprueba la serie.

Los lotes responden 503 sin saldo de capacidad. Para abrirlos, con autorización del titular y respaldo de la tabla vigente, se confirma `seed()` y luego `activate(row_limit=500, batch_limit=1)` de `BatchCapacityCutover`, cada una en su transacción y con lectura posterior. Entre ambas la API responde 429. `suspend()` los cierra.

Antes de volver a la versión anterior se retira `purchaseSettlementEnabled`, se suspende el saldo y se espera el cierre de las liquidaciones y los lotes en curso. La versión anterior no firma liquidaciones en producción ni permite a la API escribir en lotes.

## Trabajo pendiente y recuperación

Se conectan los cinco consumidores, el flujo de cambios de DynamoDB, el conciliador y los procesos de mantenimiento. **Un despliegue de este perfil puede ejecutar efectos pendientes del emisor** aunque la API de admisión siga cerrada. Antes de usarlo se requiere inventario vacío o conciliado de tabla, colas, tareas y evidencias, autorización de operación y verificación de la cuenta. Un evento de origen ajeno se rechaza. Un mensaje de otro emisor falla individualmente, registra la métrica del consumidor y sigue la política de reintento y cola de errores. No se autoriza su efecto.

El emisor ocupa el primer grupo de recuperación de los cuatro existentes. Conservar el mapa durante restauración y retorno. La huella de la solicitud de recuperación incluye el mapa. El origen permanece con escritura bloqueada y solo se admite el nombre de tabla previsto con sufijos de restauración válidos. Antes de añadir empresas se debe planificar y validar el reparto de grupos sin mover trabajo en curso.

El paquete aprobado fija el emisor y la generación de los trabajadores. Al preparar o actualizar el perfil se exige `stage2.productionPilot.workerGeneration` como entero positivo explícito. Cada función con tabla recibe el mismo valor decimal sin ceros iniciales en `PRODUCTION_PILOT_WORKER_GENERATION` y exactamente el primer grupo del emisor, con los otros tres libres. Un perfil anterior sin este valor requiere nueva preparación. Se rechazan las variables de ensayo `WORKER_GENERATION`, `REHEARSAL_RUN`, `REHEARSAL_IDENTITY` y `REHEARSAL_STREAM`.

Operaciones de Codelabs aprueba la generación separadamente de las de admisión y feed. En el cambio y la evaluación del retorno deben coincidir el paquete, el inventario, la generación de restauración y la configuración efectiva. Se exige también que el ARN del stream de destino coincida en el inventario, la asignación habilitada y `PRODUCTION_PILOT_STREAM` del publicador. Una diferencia bloquea la maniobra. La variable por sí sola no detiene ejecuciones anteriores. Se mantienen la exclusión y el drenaje físico de escritores, y el control transaccional de las escrituras de recuperación.

### Ruta de la tabla del piloto

Operaciones de Codelabs fija una sola ruta para el paquete de Stage 2. Al omitir `stage2.productionPilot.restoredStreamArn` se usan las referencias a la tabla de fundación. Para una copia restaurada se exige el ARN completo del stream vigente en la misma cuenta y región. De él se derivan la tabla, su índice `GSI_DUE` y los recursos de las políticas. El último sufijo de restauración debe coincidir con `writerRun`. Se conservan las exportaciones de la tabla base y la copia sigue bajo gestión de Operaciones. La plantilla no crea ni administra esa copia.

La preparación coteja los permisos declarados y las referencias de las funciones. El cambio y la evaluación del retorno exigen un paquete para la copia, el origen inmediato correcto y coincidencia con el inventario. La lectura de Lambda incluye cuenta, región, rol por función y consumidores de ambos streams. Las políticas efectivas, los permisos externos a la plantilla, la pausa y el drenaje requieren verificación operativa. Una vez autorizado el retorno se prepara otro paquete para el origen con su identidad y ejecución previas y una generación nueva. Si el origen ya era una copia, se usa el ARN de su propio stream vigente.

### Exclusión transaccional del escritor del piloto

El perfil requiere además `stage2.productionPilot.tableIdentity` y `stage2.productionPilot.writerRun`. La identidad es la huella SHA-256 del JSON canónico de la pareja ordenada `[TableArn, TableId]`. La ejecución es un UUID no nulo en 32 dígitos hexadecimales minúsculos. Operaciones asigna uno para la activación de la base. En cada restauración se usa el identificador de su expediente, que debe coincidir con el último sufijo de la tabla. Una vuelta a una tabla anterior conserva su identidad y su identificador de activación y exige una generación nueva. La generación admite de 1 a 38 dígitos sin ceros iniciales. Todo paquete anterior requiere nueva preparación bajo pausa.

Las 18 funciones con tabla reciben la misma vinculación. En preparación, los 16 escritores, incluido el publicador de plantillas, pueden comprobar la partición de control solo dentro de `TransactWriteItems`. La API de consulta y el firmante conservan solo lectura. El candidato incorpora a la API como escritor número 17 con esa misma condición. El cambio y el retorno cotejan el modo del paquete con las variables efectivas de la API. El identificador concreto del cliente se contrasta con Cognito durante la verificación operativa. Ninguna de esas funciones administra el control. La aplicación añade una condición a cada transacción y conserva hasta 99 acciones de negocio. Se mantienen el feed inmediato y la dimensión de producción. Este mecanismo se limita al perfil del piloto.

El control `RESTORE#CONTROL` / `WRITER` contiene `tableIdentity`, `runId`, `workerGeneration` y `enabled`. Para la aplicación del piloto también exige `applicationTable` igual al nombre de la tabla. El escritor de recuperación del piloto exige que ese atributo esté ausente. Así, una transacción preparada durante la recuperación se rechaza después de ceder el control a la aplicación, incluso si conserva la misma generación. Un rechazo del control requiere una revisión operativa. No equivale a un conflicto de negocio.

Operaciones controla la transferencia bajo pausa, verifica la identidad física y mantiene deshabilitado el origen. La verificación del cambio exige el control de aplicación habilitado en destino. Para evaluar el retorno se exigen ambos controles deshabilitados. Se repite la lectura fuerte antes y después de observar el inventario. Es obligatorio bloquear los cambios concurrentes de configuración durante la maniobra y drenar también los efectos externos. Una transacción de DynamoDB no cancela llamadas en curso a S3, SQS, el SRI o el proveedor de correo.

## Correo

SES es el proveedor principal. Entrega, ingreso de eventos y conciliación comparten el control de correo del ambiente. Solo se admite reactivar el correo del emisor configurado para el piloto. En Celcer se conserva exclusivamente la excepción controlada de SES.

Por decisión del titular, el primer piloto usa una única credencial de facturación de Brevo para consultar saldo y enviar en contingencia. Se almacena como SecureString en `/invoicing/production/email/brevo-api-key`. El conciliador horario conserva la referencia `BREVO_API_KEY` y el trabajador de entrega conserva `BREVO_SEND_KEY`. Ambos validan la misma ruta y sus permisos se limitan a leer ese parámetro y descifrarlo mediante SSM con el contexto del ARN. El envío carga la clave solo al seleccionar Brevo. El ingreso de eventos requiere un secreto de autenticación del webhook independiente, incluso para inicializar el receptor de SNS.

La clave web permanece separada. La cuenta y su saldo se comparten con la web. La clave de facturación tiene acceso completo en el proveedor. El compromiso de cualquiera de los dos lectores puede afectar recursos de toda la cuenta. La rotación afecta simultáneamente a los dos usos. Comprobar la actividad de la clave, la conciliación y el saldo disponible para el pico combinado antes de habilitar la contingencia. Brevo desactiva las claves tras 90 días sin llamadas satisfactorias, incluso sin vencimiento fijo. Ver [gestión de claves de Brevo](https://help.brevo.com/hc/en-us/articles/209467485-Create-and-manage-your-API-keys).

Se mantienen pausa, supresión, reserva de créditos y circuito. Los eventos de la web no deben alterar intentos ni supresiones del piloto. Mantener el webhook desactivado mientras no se acredite el aislamiento. Una entrega de prueba no acredita ese control. Una indisponibilidad de correo difiere la entrega sin limitar la admisión fiscal. Al volver a una versión que esperaba dos claves, mantener Brevo deshabilitado hasta reconciliar la configuración.

## Eventos de la cuenta compartida

Codelabs mantiene SES por SNS. El piloto rechaza la ruta de webhook de Brevo con 403 incluso cuando se presenta su secreto. El conciliador ya autorizado para saldo consulta [eventos por identificador](https://developers.brevo.com/reference/get-email-event-report). No se consulta tráfico global ni se agrega un lector de credenciales.

Antes de enviar se registran atómicamente intento, marcador y referencia vencible por emisor en DynamoDB. El conciliador coteja ambiente, emisor, intento de Brevo, solicitud, revisión, hora e identificador inmutable y comprueba el HMAC del destinatario de cada evento aplicable. El ingreso existente conserva barrera, evidencia y reputación. Un fallo de contrato genera alerta y reintento de consulta. El conciliador carece de operación de reenvío.

El calendario revisa hasta 12 referencias por minuto con 35 segundos de presupuesto para iniciar consultas y tres páginas de 100 por mensaje. Primera lectura al minuto, luego cada cinco minutos durante la primera hora y cada seis horas hasta completar 88 días para captar quejas. La consulta incluye 90 días. Se reserva margen para cambios de día y demoras. Si se pierde la ventana, el intento requiere revisión. Se aplica espera progresiva entre dos y 64 minutos ante fallos. El horizonte y la capacidad son decisiones para el piloto y requieren revisión antes de escalar. No garantizan detectar quejas posteriores.

Antes de volver a la versión anterior, cerrar ambos envíos, drenar consultas y conservar el índice y el diario para reanudarlos. Al restaurar se mantienen C1, C2 y las listas de bloqueados de §10.4.

## Lector del certificado

El firmante del piloto recibe el nombre físico mediante `Ref` y el ARN mediante `Fn::GetAtt` del mismo rol `ScopedCertificateReader`. La verificación de la plantilla exige ambas referencias al lector de la pila. En ejecución se comprueba el ARN completo con la cuenta del despliegue y el nombre resuelto. Las políticas de STS limitan el destino al ARN aprovisionado y conservan la etiqueta de emisor. No se deduce el nombre físico a partir del nombre de la pila. Celcer mantiene su lector fijo.
