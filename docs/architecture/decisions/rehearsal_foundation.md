# Aislamiento de la recuperación en dev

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
