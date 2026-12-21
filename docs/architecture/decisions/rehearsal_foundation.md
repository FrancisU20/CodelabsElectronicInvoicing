# Aislamiento de la recuperación en dev

**Sustituida para AWS dev por el [ADR 013](dev_celcer.md).** El origen, las dos copias y el transporte de ensayo fueron retirados. Este diseño conserva los criterios de aislamiento para revisión de recuperación. No habilita su aprovisionamiento en dev.

## Decisión

Operaciones prepara el origen sintético con una aplicación CDK separada. La aplicación ordinaria no instancia esta pila. El nombre de la tabla incorpora la identidad del ensayo de origen. Cada copia añade una identidad distinta. Una generación nueva es obligatoria incluso al regresar. El control almacenado en una copia recién restaurada pertenece al origen y no habilita sus escrituras.

El ambiente lógico se mantiene en dev con ambiente fiscal de certificación para conservar los simuladores. El prefijo físico y la dimensión de métricas del Runtime distinguen el ensayo. El nombre de la función, las identidades, la tabla, el historial diferido y los destinos de objetos se validan antes de pedir un cliente de DynamoDB. El catálogo de correo conserva su propio tiempo límite y comparte el destino protegido de la aplicación.

## Consecuencias

La primera composición solo permite almacenamiento. Mantiene la retención y el cifrado del producto con una clave propia, sin material de firma. No se habilitan proveedores ni tráfico. Antes de introducir trabajadores hay que vincular los simuladores dedicados, limitar cada rol a recursos propios y reservar la modificación del control al custodio. El rol de inventario regional debe ser independiente de los trabajadores. Rechazar cualquier camino hacia la tabla, las colas, parámetros, claves, diario o proveedores del servicio activo.

El control transaccional de DynamoDB protege la escritura que lo incluye. Las escrituras en objetos y colas, los efectos externos, el agotamiento de invocaciones previas y el permiso efectivo para bloquear al publicador requieren controles separados. Conservar la separación de los efectos de ambas recuperaciones y los identificadores de versión del diario sellado.

## Alternativas descartadas

Cambiar solo el nombre del ambiente de Stage 2 puede seleccionar SOAP externo. Filtrar por serie en la tabla compartida deja fuera operaciones que enumeran el ambiente. Reutilizar las copias anteriores perdería la acreditación del origen durante la creación. La guía de [recuperación](../../runbooks/restore.md) conserva las tres aprobaciones y el control independiente del retorno.

## Dos restauraciones desde un corte común

Se conserva una pila con una sola vinculación vigente. Las dos ejecuciones son secuenciales y parten del mismo segundo UTC sobre el origen sintético. Cada ejecución tiene su propio identificador, destino, permisos, generación de trabajadores y prefijo de evidencia. Se registra el identificador de versión de cada entrada del diario común sellado y se mantiene de solo lectura. Las escrituras del intervalo de cada ejecución deben quedar segregadas también fuera de la tabla. Si una ruta de escritura no permite esa separación se bloquea la ejecución.

Antes de reutilizar la pila se exige la conciliación del intervalo, el drenaje y la exclusión comprobada de los escritores anteriores. Cada cambio, también el retorno, exige una generación nueva y verificación de la identidad física. Si se confirmó una escritura en el destino, se conserva el diario del intervalo y se evalúa recuperación hacia delante con otro corte. En ese caso no se acredita el ensayo de retorno ni se inicia automáticamente la segunda ejecución.

## Transporte previo a la congelación

Cada ejecución usa colas independientes. Se conserva el plazo de visibilidad del trabajador y el límite de recepciones del servicio. Se separa la creación de las colas de la asignación de consumidores porque esta última también concede permisos. Las cinco colas de fallos de trabajo admiten como origen únicamente su cola correspondiente. La de fallos del stream no acepta otras colas como origen. En preparación se deniegan las operaciones de mensajes, purga e inicio de movimiento en las once colas.

El nombre de ejecución determina el inventario. El expediente vincula por separado la identidad física del origen con la ejecución. Las alarmas locales de mensajes visibles carecen de suscripciones en la fase inerte. No se puede habilitar tráfico sin revisar las acciones, el aislamiento de efectos, las asignaciones y el drenaje. La segunda ejecución requiere su propio control.

## Aprobaciones exclusivas del titular

**Alcance histórico del ensayo retirado.** El custodio externo que se describe a continuación queda fuera del primer piloto. Para el piloto aplica el [ADR 015](production_pilot.md) y las autorizaciones se registran bajo custodia exclusiva de Codelabs.

Se adopta para el ensayo una autorización distinta por ejecución y compuerta. El titular revisa el expediente y firma desde un dispositivo que el operador no controla. La clave de aprobación es independiente de la firma fiscal. Preferir un dispositivo que requiera presencia física y no permita exportar la clave. Dos permisos federados del mismo usuario no acreditan una aprobación independiente.

Un custodio externo al operador verifica la firma, la identidad, la vigencia y el contenido contra un expediente de versión fija. El registro inicial de la clave pública, su huella, la revocación y la sustitución requieren un canal independiente. El operador no puede elegir la lista de claves ni administrar el verificador. Este debe rechazar claves retiradas, autorizaciones ajenas a la ejecución y cambios de evidencia. Quedan fuera del repositorio y del chat las claves, firmas y expedientes operativos.

El custodio es la única autoridad que registra y consume una autorización. El ejecutor recupera una constancia vinculada al efecto exacto. Un reintento lee su resultado y revalida el destino antes de continuar. La firma de SWITCH sigue vinculada al plan usado por `verify_return`. Autorizar el retorno efectivo exige una nueva firma RETURN, tras observar el estado de ambas rutas y la ausencia de compromisos y efectos pendientes.

La protección debe impedir que el operador sustituya código, permisos o claves del custodio, lo suplante, registre constancias o invoque directamente el efecto. Acreditar la separación también frente al acceso administrativo y a las sesiones capaces de cambiar los controles de la organización. La política del primer transporte solo protege sus recursos. No satisface este requisito de custodia.

El diseño queda pendiente de implantación y prueba de denegaciones. Hoy `RestoreOrchestrator` comprueba el formato y conserva el digest. Esa comprobación no autentica a quien aprueba y no impide por sí sola una ejecución directa.
