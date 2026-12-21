# Recuperación de la tabla fiscal

**Alcance de #77.** El [ADR 013](../architecture/decisions/dev_celcer.md) retira de AWS dev el ensayo sintético y las copias anteriores. Los pasos de simulación que siguen quedan fuera de operación. Nunca dirigirlos a la API, tabla o colas de Celcer.

Procedimiento de Operaciones para [R3](../reviews/stage-5-plan.md#r3--orden-de-restauración-entre-dynamodb-y-s3) y [§7.4](../architecture/ARCHITECTURE_v3_4.md). Ejecutar solo con el dictamen del bloque correspondiente, autorización expresa del ambiente y un responsable del ERP disponible. En el ensayo usar exclusivamente simuladores, credenciales de ensayo y destino aislado. La recuperación de dev requiere además el dictamen H2 de [4d](../reviews/block-4d.md).

## Abrir el registro

Para el primer piloto, Operaciones de Codelabs designa al responsable del corte y conserva las aprobaciones por ejecución bajo [custodia exclusiva de Codelabs](../architecture/decisions/production_pilot.md). El custodio independiente del ensayo anterior queda fuera del piloto. El responsable ERP fija el último envío acreditado por serie. El operador de correo acredita las listas de supresión. Mantener una sola autoridad para cambiar el control de ingreso. Registrar por paso en el expediente restringido los siguientes campos.

| Campo | Evidencia |
|---|---|
| Ejecución | runId, revisión del software, ambiente, generación, huellas de origen y destino, instante PITR en UTC |
| Control | rol del operador, autorización verificable y digest SHA-256, inicio y fin UTC, conteos previstos y observados |
| Continuidad | último corte ERP, último efecto acreditado, series bloqueadas por huella y motivo, destino vigente, punto de retorno y responsable |
| Cierre | RPO desde el último efecto reconstruido, RTO desde la congelación hasta el servicio, diferencias pendientes y ruta del expediente |

No registrar comprobantes, datos de personas, secretos ni identificadores de cuenta. Conservar la evidencia de cada paso en `restores/<runId>/`. El digest por sí solo no autentica al autorizador. Reanudar con los mismos parámetros y aprobaciones. Si cambian el destino o el punto, detenerse y registrar una nueva ejecución. No sobrescribir evidencias ni marcar manualmente pasos como completos.

## Compuerta 1 · Congelar

1. Operaciones interrumpe admisiones y publicadores, deshabilita la regla `AdmissionSweep`, espera a que terminen el barrido y sus continuaciones para que no se escriba `retentionObservedAt` en el origen, congela series, rota la generación de workers y acredita el drenaje. El ERP detiene los asignadores y entrega su corte. Conservar la tabla original.
2. Pausar correo en `PAUSED_RESTORE`. Verificar que el ingreso en generación g persiste eventos y supresiones en `S3_ONLY`. Esperar al menos 10 segundos desde la pausa por la caché. Comprobar que el punto PITR ya se alcanzó.
3. Registrar la aprobación con `freeze`. Sin las cinco evidencias de `FreezeProof`, pausa efectiva o aprobación, mantener el bloqueo. Si se aborta, verificar que el origen sigue siendo único, conciliar eventos del intervalo y barreras antes de reabrir por proveedor y serie.

## Compuerta 2 · Validar el destino

- En paralelo, restaurar a tabla nueva con `restore_table` e inventariar S3 con `AdmissionDiscovery.discover`. Verificar que el punto, el destino y el ambiente coinciden. Confirmar inventario estable y completo desde cinco minutos antes del punto, paginación y cursor. Mantener hasta cuatro emisores concurrentes y orden interno por instante y clave.
- Operaciones comprueba índices, TTL sin cabeceras ni claves de negocio, Streams, permisos efectivos, aislamiento, PITR y generación nueva de feed. Registrar la segunda aprobación con `validate_table`. Si falta una prueba o varían los conteos, impedir admisiones en destino. Corregir el destino aislado o volver al origen siguiendo la compuerta 1. Conservar ambas tablas.

## Reconciliar en destino con el despacho detenido

1. Aplicar ADMISSIONS y OWNERS, después REFERENCES. Exigir decisión COMMITTED, identidad y dueño originales. Activar PENDING incluso si ya existía. Liberar una reserva ajena solo si la decisión anterior permite hacerlo y coinciden dueño y estado RESERVED al escribir. Ante doble confirmación o prueba insuficiente, mantener el bloqueo y escalar a conciliación. Comprobar IDs de filas, versión del manifiesto y replay de referencias sin nuevos efectos.
2. En SERIES comparar diario ERP, adjudicación, firma, intento, resultado y autorización. Para una referencia posterior al corte comprobar su revisión previa antes de activarla. Verificar permisos, cursor de despacho y última fecha. Mantener congelada toda serie sin evidencia de su último envío. No reasignar clave ni secuencial ante incertidumbre.
3. En DELIVERIES reconstruir también solicitudes no terminales de documentos finales. Sin resultado ni evento conservar UNCERTAIN y bloquear el reenvío ciego.
4. Correo verifica el destino y sella el ingreso en g+1 con `S3_THEN_TABLE`. Drenar g desde el sello durante el timeout de la función de ingreso más 60 segundos. Repetir `cutover` y exigir C1 completo, incluidas generaciones anteriores. Verificar C2 hasta una pasada limpia. Con `reopen`, comprobar listas completas desde una hora antes del punto, barreras y pendientes por proveedor. Mantener pausado cada proveedor sin evidencia. Registrar cualquier envío posterior al corte para impedir duplicados al volver.

## Compuerta 3 · Cambiar y reabrir

Operaciones comprueba la conciliación, la lista de series excluidas, el destino del ingreso, los conteos, las alarmas y el registro del último retorno. Mantener detenidas las admisiones y la regla `AdmissionSweep` mientras se prepara el destino. Tras cambiar la configuración y antes de aprobar, leer mediante `GetFunctionConfiguration` la tabla y la generación efectivas de cada función de Stage 2 y registrar la verificación sanitizada junto con `ingressGeneration` e `ingressMode` del control de correo vigente. Si hay diferencias, detener el cambio. El registro del orquestador por sí solo no acredita un destino único. Obtener la tercera aprobación antes de `RestoreOrchestrator.switch(recovery, plan, observe, approval_digest=...)`. El cambio externo debe poder repetirse sin doble escritura. Si se interrumpe entre el cambio y su constancia, leer primero qué destino recibe escrituras. Un registro de inicio no demuestra un cambio consumado.

Construir SwitchPlan a partir de la plantilla sintetizada aprobada mediante [read_package](../../src/invoicing/adapters/recovery/stage2_package.py), del inventario esperado y de [Stage2Topology.verify](../../src/invoicing/adapters/recovery/stage2_topology.py). Proporcionar al lector una función que enumere en cada llamada todas las páginas de recursos de la pila y devuelva los nombres físicos de sus funciones. Conservar la revisión y la huella del paquete. El prefijo debe corresponder a ese despliegue. No introducir identificadores de infraestructura en el informe público.

Usar la misma restauración y un inventario aprobado derivado del paquete completo, con nombres lógicos de función, tabla, generación y pares de stream y consumidor. El lector debe contrastar la configuración efectiva en cada llamada, incluidos barrido, aislamiento de escritores y eventos pendientes. Mantener congelados los cambios durante la lectura. El orquestador vincula plan y aprobación, revalida procedencia y lee el control de correo vigente aunque haya completado el paso. Una ejecución antigua sin esa vinculación requiere revisión. No fabricar constancias retroactivas.

El verificador no configura recursos. En ausencia de un lector operativo validado y de un mecanismo efectivo de aislamiento, detenerse antes del cambio. Para evaluar el retorno, suspender correo, confirmar S3_ONLY con la generación del destino, deshabilitar ambos proveedores y drenar y conciliar los efectos del intervalo. Invocar `RestoreOrchestrator.verify_return(recovery, plan, observe, approval_digest=...)` con la misma aprobación. El lector devuelve el inventario actual bajo pausa y los conteos de compromisos, escrituras y efectos sin conciliar. Un control positivo solo permite evaluar el retorno con su autorización independiente. Verificar también la ruta de origen y el aislamiento de destino después de cualquier retorno autorizado.

| Situación | Acción segura |
|---|---|
| Antes de admitir tráfico nuevo | Mantener el ERP detenido. Si se vuelve al origen, pausar de nuevo correo, drenar, conciliar también los eventos y efectos de g+1, verificar un solo destino y registrar la generación vigente antes de reabrir. |
| Destino incierto o ambos destinos activos | Congelar ambos caminos. Inventariar escrituras y efectos desde el último corte común. Prohibir el retorno hasta acreditar un único propietario por operación. |
| Ya hay escrituras en destino | No redirigir al origen antiguo. Conservar el nuevo diario, fijar otro corte y recuperar hacia delante reconciliando el intervalo completo. |
| Destino confirmado | Cambiar workers y generación, comprobar que los anteriores no procesan trabajo y habilitar solo series conciliadas. Rehabilitar la regla `AdmissionSweep` solo tras verificar que la función de barrido apunta a la tabla y generación nuevas. Reanudar publicadores y acordar el reinicio del ERP. Verificar replay, feed sin huecos, efectos únicos, colas y alarmas antes de cerrar. |

Entregar a Operaciones la relación de exclusiones. Un cierre parcial mantiene las series afectadas bloqueadas y el incidente abierto. El recorrido sintético está en [T5.14](../reports/T5.14.md).

## Evidencia de origen durante la restauración

Construir DynamoTableRecovery con la propiedad evidence de RestoreOrchestrator. Conservar table/provenance.json bajo el prefijo inmutable de la ejecución. El adaptador vincula la identidad física de ambas tablas, el instante y la generación mientras el servicio proporciona el resumen. Reanudar TABLE con idénticos parámetros hasta que el destino quede activo. Verificar de nuevo todas las condiciones de VALIDATE. Ante ausencia simultánea de resumen y constancia, identidad distinta o contradicción, mantener el bloqueo. No rellenar manualmente la evidencia. Conservar los recursos y solicitar una nueva ejecución autorizada si no puede acreditarse el origen.

### Primer piloto de Codelabs

1. Fijar el emisor y `stage2.productionPilot.workerGeneration` del paquete aprobado. Comprobar en las 18 funciones con tabla el mismo emisor, el entero positivo en decimal canónico en `PRODUCTION_PILOT_WORKER_GENERATION` y el mapa exacto de `BulkRecoveryGroups.for_pilot(issuer)`. En el expediente del piloto exigir ambiente fiscal 2. Pasar ese mapa y generación como `bulk_groups` y `worker_generation` a `DynamoTableRecovery`. Cotejar `bulkRecoveryDigest` con la huella SHA-256 del JSON canónico de la lista de grupos. Detenerse antes del PITR ante omisión o diferencia.
2. Verificar que cada función con tabla conserve `DEPLOYMENT_ENVIRONMENT=production` y `FISCAL_ENVIRONMENT=PRODUCTION`. Leer el ARN actual del destino mediante `require_stream`. Compararlo con el inventario, el único mapeo habilitado y `PRODUCTION_PILOT_STREAM` de la versión actual del publicador. Exigir `TRIM_HORIZON`, `ReportBatchItemFailures` y una regla que incluya en el mismo patrón la clave de intención `INTENT#` y el estado `PENDING`. Si falla la lectura del filtro, mantener el bloqueo. Comprobar también los filtros del feed y las métricas, los reintentos y la cola de errores contra la plantilla aprobada. Repetir las lecturas al reanudar y antes de decidir el retorno. Tras el retorno autorizado, comprobar de nuevo la ruta del origen y el aislamiento de la copia.
3. Vincular `SwitchPlan.generation_key` a `PRODUCTION_PILOT_WORKER_GENERATION`. Rechazar variables de ensayo y contrastar la generación en el paquete, el inventario y las versiones activas. Operaciones debe comprobar en el destino el control `RESTORE#CONTROL` / `WRITER` con la huella física de la tabla, la ejecución, la generación del trabajador y la habilitación autorizada. Reservar una acción por transacción para esa condición. Verificar el drenaje de escritores y la publicación de eventos por separado. Repetir estos controles al reanudar y al evaluar el retorno. Si el destino recibió escrituras, mantener el bloqueo hasta conciliarlas.
4. Verificar `EMAIL_CONTROL` en entrega, ingreso de eventos y conciliación. Comprobar que se aplicaron las barreras de supresión y que las cuotas y permisos de los proveedores permiten reabrir. La reactivación solo se permite para el emisor del piloto.
5. Para la réplica, cotejar en el ensamblado de la fundación ambas reglas con la clave del ambiente obtenida desde la cuenta de evidencia de Codelabs. Verificar que el rol, la región y los contextos correspondan al diario y a la evidencia fiscal. Comprobar políticas y vencimientos antes de habilitar la réplica. Sin autorización para leer versiones y restaurar, registrar únicamente la configuración observada.

### Transferencia de escritura en el piloto

1. Mantener el tráfico detenido. Para el alta de la base y cada cambio de destino, obtener la identidad física de la tabla aprobada y preparar las variables `PRODUCTION_PILOT_TABLE_IDENTITY` y `PRODUCTION_PILOT_WRITER_RUN` según el [ADR 015](../architecture/decisions/production_pilot.md). Comprobarlas junto a la generación en las 18 funciones. Omitir `stage2.productionPilot.restoredStreamArn` para la base. Para una copia, fijarlo al `LatestStreamArn` leído de la tabla ya restaurada y cotejar cuenta, región, ejecución, índice activo e identidad física. Sintetizar de nuevo y exigir que el único bloqueo de preparación sea `erp-write-closed`. Verificar el paquete con `read_package` y contrastar con IAM efectivo el rol de cada función y los recursos de tabla, índice y stream. Detenerse ante acceso simultáneo a ambas tablas, lectores con escritura, permisos sin verificar o ausencia de la condición del escritor.
2. Operaciones crea el control inicial deshabilitado con condición de ausencia y comprueba su lectura fuerte. En una restauración, tratar la fila heredada del PITR como antigua, mantener la copia aislada y sustituirla solo tras contrastar identidad y contenido previo. Antes de la reconstrucción, deshabilitar el origen y drenar las funciones anteriores. Habilitar el escritor de recuperación en destino sin `applicationTable`. Mantener detenidos los consumidores ordinarios.
3. Tras conciliar, detener y drenar también la recuperación. Al transferir el destino a la aplicación, cambiar la fila bajo condición de coincidencia con su valor aprobado y comprobar en la misma transacción que el origen sigue deshabilitado. Fijar `applicationTable` al nombre del destino con `enabled=true`. Verificar con lectura fuerte los dos controles. No permitir que la función de aplicación administre la fila. El orquestador valida el resultado de esta maniobra, que requiere una autorización de Operaciones independiente.
4. Al evaluar el retorno, pausar los canales y deshabilitar también el destino conservando su vinculación de aplicación. Comprobar que ambos controles permanecen deshabilitados y conciliar los efectos del intervalo. Si se permite regresar tras la evaluación, reactivar solo el origen con su identidad, una generación nueva y la comprobación transaccional de que el otro escritor sigue deshabilitado. Impedir la reactivación de una versión sin barrera. Ante una escritura nueva en la copia, conservar ambas tablas y recuperar hacia delante.

### Precauciones para aplicar la ruta

- Preservar las [exportaciones que todavía se importan](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/intrinsic-function-reference-importvalue.html). Revisar el conjunto de cambios antes de operar. Cambiar [EventSourceArn exige reemplazar la asignación](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-lambda-eventsourcemapping.html). La plantilla mantiene habilitados consumidores y programación, incluido el barrido. Asegurar la pausa fuera del paquete antes de aplicarlo y durante la transición. Una actualización puede reactivar trabajo.
- Mantener cerrada la admisión y pausados el barrido y el correo. [Limitar la concurrencia a cero](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html) impide nuevas invocaciones de la función. Medir también las ejecuciones en curso, las escrituras anteriores y los eventos pendientes. Exigir cero observado y evidencia de conciliación de colas y efectos. Un valor desconocido bloquea. Verificar las versiones de Lambda, el rol efectivo y una sola asignación del publicador para el destino. Cualquier suscripción residual de otro consumidor al origen o a una versión anterior del stream bloquea.
- Evaluar el retorno con el paquete de la copia y ambos escritores deshabilitados. Exigir cero admisiones confirmadas, escrituras y efectos sin resolver durante el intervalo. Solo tras aprobar la vuelta, preparar el paquete del origen con su identidad y ejecución originales, generación nueva y su propio stream si era una copia. Repetir la revisión de permisos, drenaje y rutas antes de reabrir. Conservar los comprobantes de cada lectura.

### Lectura de trabajadores de Stage 2

Vincular a SwitchPlan mediante generation_key el nombre del atributo de generación de trabajadores definido y revisado para el despliegue. Registrar ese nombre en el expediente y conservarlo al reanudar. Si no existe, detener el procedimiento. No sustituirlo por la generación de correo, de feed, una variable numérica arbitraria ni la revisión de la función. Usar Stage2Topology.verify en SwitchPlan. Un expediente previo sin generationKey requiere revisión y permanece bloqueado. El orquestador proporciona la tabla de origen y el inventario aprobado también para evaluar el retorno.

Con la configuración congelada, enumerar todas las versiones en la región y leer cada una por su calificador. El trabajador debe tener únicamente la versión actual, con la tabla de destino y la generación decimal exacta. Cualquier versión adicional de un trabajador con estado, otra función con la tabla de origen o destino, o una configuración ilegible bloquea el paso. Conservar las versiones y solicitar revisión si hay discrepancias. Esta lectura no descarta ejecuciones en curso, referencias indirectas ni escritores externos a Lambda. Obtener por separado la evidencia de exclusión y drenaje para previous_writers. Sin ella, mantener el valor desconocido y el bloqueo.

### Reanudación de la validación y series

En cada reanudación con tabla vinculada, construir de nuevo la restauración y llamar a validate_table con la misma aprobación antes de reproducir admisiones, propietarios, referencias, series o entregas. Conservar la misma instancia del orquestador durante esos pasos. La relectura comprueba procedencia, configuración de la tabla, restricciones de TTL, rotación del feed e inventario. No repara una generación perdida. El procedimiento exige repetir la validación tras cualquier rechazo. Las llamadas genéricas con pasos sintéticos de pruebas no son un procedimiento de recuperación.

Fijar el conjunto de exclusiones en TableRestore.excluded antes de validar. Exigir igualdad de contadores por serie en origen y destino. Conservar las excluidas congeladas en ambos. Entregar un diario ERP por cada serie restante. El expediente vincula por huellas las series incluidas, las excluidas y el contenido ordenado de los diarios. Verificar la marca de esta ejecución en los contadores conciliados antes de continuar. Ante faltantes o discrepancias, detener el ensayo. No reconstruir retrospectivamente las huellas.

La protección transaccional de `RehearsalWriter` también se aplica a las escrituras de recuperación del piloto cuando se proporciona la generación operativa. Este uso mantiene el feed inmediato y no activa el perfil de ensayo. Las funciones ordinarias de la aplicación necesitan su propia exclusión y drenaje. El control de la tabla debe pertenecer al destino físico y a la ejecución, estar habilitado y conservar la generación del trabajador. El operador custodia el control, sin reutilizar generaciones. Reservar una acción de cada transacción para comprobarlo. El verificador de configuración no activa esta barrera. No abrir el tráfico por el mero éxito de una escritura protegida.

## Referencia histórica del ensayo retirado

Todas las secciones siguientes pertenecen al ensayo retirado. Sus procedimientos de despliegue, simuladores y alta del custodio externo quedan fuera del piloto. No ejecutarlos en AWS dev. Para el primer emisor rigen los pasos anteriores y el ADR 015.

### Preparación del ensayo aislado en dev

Usar una tabla de origen creada exclusivamente para el ensayo con ERP sintético. La tabla activa y las copias técnicas del lote anterior quedan fuera del ensayo. Verificar por separado el límite de concurrencia disponible, presupuesto, protección de borrado y retención antes de crear recursos.

1. Mantener el modo de simulación de dev separado del nombre físico de los recursos. No clonar la pila cambiando solo el nombre. El selector de SOAP interpreta un ambiente distinto de dev como destino externo. Verificar los destinos de SOAP y correo, firmante sintético, parámetros, colas, permisos y métricas antes de cualquier invocación. Bloquear toda ruta externa o al servicio activo.
2. Preparar un diario sintético versionado con los casos de admisión, intento incierto, serie, referencia y supresión. Fijar las referencias de versión desde su creación. Conservar una base sellada y separar las escrituras de cada ejecución. No copiar objetos presuponiendo que conservan el identificador de versión.
3. Asignar una autoridad de corte y un responsable del ERP simulado. Preparar las dos listas de supresión del simulador. El custodio de la topología revisa la configuración regional con su identidad independiente, sin conceder permisos de lectura de recursos activos a las funciones de ensayo. Conservar solo huellas, conteos y estados.
4. En la congelación detener admisiones, reglas, continuaciones, colas y publicadores del ensayo. Confirmar que se han drenado y retirar accesos anteriores también a objetos, mensajes y simuladores. Mantener el ingreso de correo en S3_ONLY y verificar que no quedan escrituras o efectos externos. Rechazar un valor desconocido de previous_writers. No inferir una pausa de la ausencia de métricas.
5. Exigir una aprobación FREEZE independiente por ejecución. Antes de comenzar la segunda, verificar el retorno autorizado de la primera, la conciliación y el drenaje. Ejecutar las dos restauraciones de forma secuencial desde el mismo segundo UTC, con identificadores y generaciones propios. Configurar worker_generation en DynamoTableRecovery antes de solicitar cada copia. Registrar el intento antes de la llamada y verificar el origen mientras el servicio aún devuelve RestoreSummary. Nunca reiniciar sin la generación original. El control de escritura heredado de la copia debe quedar inhabilitado hasta que el custodio establezca su nueva identidad física, ejecución y generación.
6. Validar la copia, impedir escrituras al origen y comprobar la denegación de un trabajador obsoleto antes del replay. Conservar la comprobación de generación en cada escritura. La proyección protegida debe reservar una acción de cada transacción y consumir cada grupo íntegramente. Drenar los grupos pendientes de A5 antes de cada validación del inventario. Si falla la validación, descartar las referencias de escritura y comprobar por separado el bloqueo de otros procesos. Conservar la constancia de la compuerta 2 al reiniciar. Verificar que cada ruta declara la generación del escritor antes de aprobar el cambio y antes de evaluar el retorno.
7. Antes de la tercera aprobación, exigir una única ruta de publicación de la tabla restaurada. Mantener bloqueada la conmutación hasta demostrar cómo se contiene al publicador durante la verificación de su asignación habilitada. El estado de la asignación no demuestra la ausencia de ejecuciones.
8. Comparar ambas ejecuciones en el mismo punto previo a la apertura. Conservar las huellas de los conteos por serie, historial, intentos, resultados, entregas y exclusiones. Verificar retorno en la primera antes de admitir trabajo nuevo. En la segunda, comprobar reapertura y efectos únicos. Registrar RPO, RTO y coste real de cada una. Si un control falla, mantener el bloqueo y conservar las evidencias.

## Lectura del paquete para el ensayo aislado

En el ensayo de dev, obtener la identidad de la copia desde la procedencia validada y comprobar su stream con una lectura física posterior a la activación. No derivar el valor esperado de la plantilla que se comprueba. Tomar la generación de trabajadores de la solicitud sellada de restauración. Mantenerla separada de la generación del ingreso de correo.

Construir el vínculo con `RehearsalTarget.switch_binding(targets)` y pasarlo a `read_package` como `binding`, con prefijo `invoicing-rehearsal-`. Registrar `generation_key=WORKER_GENERATION` en el plan. Rechazar un origen en lugar de una copia, una vinculación de otro ensayo o una asignación deshabilitada como prueba de conmutación. La lectura local de la plantilla verifica rutas. No concede permisos, no comprueba por sí sola la contención del publicador y no autoriza habilitar el mapeo.

Mantener al publicador sin posibilidad de ejecutar efectos hasta completar los controles de cambio. Una asignación habilitada con inicio en `TRIM_HORIZON` puede volver a entregar el historial retenido. Exigir evidencia del drenaje del historial, exclusión de escritores obsoletos y conciliación de identificadores lógicos sin efectos repetidos antes de reabrir. Para las dos ejecuciones aplicar la [separación secuencial](../architecture/decisions/rehearsal_foundation.md#dos-restauraciones-desde-un-corte-común).

Para la comprobación operativa leer la plantilla que devuelve CloudFormation para la pila actualizada y contrastarla con el paquete aprobado. Una síntesis local no sustituye esa lectura. Verificar la respuesta parcial de lote tanto en la plantilla como en la asignación efectiva.

## Transporte inerte por ejecución

Antes de crear la pila de transporte comprobar en el expediente restringido el origen físico, el identificador de ejecución y la huella de plantilla. El identificador no se reutiliza con otro origen. Comparar los nombres regionales de todas las colas, alarmas y la pila. Simular las acciones de datos para los roles de servicio y operación sobre los nombres nuevos sin contar con las políticas de cola. [La política referencia una cola existente](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-sqs-queuepolicy.html) y [la propagación de atributos puede tardar hasta 60 segundos](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_SetQueueAttributes.html). Si hay accesos incompatibles antes de crear, detenerse.

Solo tras dictamen favorable y cumplimiento de sus condiciones, validar por identificador el conjunto de 28 altas, la plantilla original, las dos identidades restringidas y protección de terminación. Mantener deshabilitada la reversión automática. Comprobar después la conservación de las políticas, TLS, cifrado, alarmas, orígenes permitidos, ausencia de asignaciones, movimientos y mensajes visibles, demorados o en vuelo. No recibir mensajes para comprobar el aislamiento. Ante error conservar e inventariar incluso colas sin política. No reintentar, borrar ni ampliar permisos automáticamente.

La instalación no acredita FREEZE. La vinculación al stream y la concesión de permisos requieren otra revisión. Medir por separado la actividad de cada ejecución y exigir comprobación física del publicador, del reconciliador, de los reintentos en curso y de los efectos pendientes antes de cualquier cambio o retorno.

## Publicador detenido durante la verificación del destino

La variante local de `RehearsalWorkers` con `binding` explícito comprueba el vínculo contra el destino de la copia. Sin vínculo mantiene la plantilla apagada. La variante de comprobación conserva las reservas a cero y permite representar el único mapeo del publicador en estado habilitado con respuesta parcial y lectura desde el inicio del historial retenido. El lector comprueba posición inicial, reservas y variables exactas. No sustituye la autorización de SWITCH.

Antes de materializar esta variante acreditar procedencia y control de escritura de la copia. Simular y releer las políticas individuales sin concesiones de escritura de datos, envío, invocación o acceso a proveedores. Verificar que no hay ejecuciones anteriores en vuelo ni efectos pendientes y que los escritores obsoletos están excluidos. Comprobar la edad del historial y su plazo de conservación. Si falta evidencia, conservar el bloqueo. El inventario posterior a la apertura requiere otra revisión. No usar el verificador de preparación para declarar tráfico activo.

## Autorización del titular desde un dispositivo separado

Usar este procedimiento únicamente cuando esté instalado el control externo de la [decisión de custodia](../architecture/decisions/rehearsal_foundation.md#aprobaciones-exclusivas-del-titular). Antes del alta comprobar la huella pública en un segundo canal y acreditar que el operador carece de acceso al dispositivo y a la administración del verificador. No usar claves fiscales, llaves de despliegue ni sesiones del operador para firmar.

1. El custodio fija la versión del expediente y obtiene un manifiesto UTF-8 legible. Incluir esquema `invoicing-rehearsal-dev-v1`, decisión explícita, ambiente dev, etapa, identificador único de autorización, ejecución, revisión, huellas de origen y destino previsto, corte UTC, generaciones de trabajo e ingreso, instante de emisión, vencimiento y versión y SHA-256 de la evidencia. Fijar además el destino físico desde VALIDATE, el paquete y plan en SWITCH y la referencia al cambio y al inventario pausado en RETURN. [Object Lock protege una versión](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html). Nunca resolver el expediente mediante la última versión disponible.
2. El titular contrasta los bytes del manifiesto con el expediente por un canal independiente. Ante una discrepancia no firma. Cada decisión requiere su propio documento y una confirmación consciente del efecto.
3. En el dispositivo del titular, con la clave de aprobación bajo su control, firmar los bytes exactos mediante [OpenSSH](https://man.openbsd.org/ssh-keygen.1). Transferir únicamente el manifiesto y la firma separada al custodio por el canal protegido.

```sh
ssh-keygen -Y sign -f "$APPROVAL_KEY" -n invoicing-rehearsal-dev-v1 manifest.json
```

4. El custodio usa una lista protegida que fija la identidad `rehearsal-owner`, el espacio de nombres y la clave pública registrada. Verifica la firma y las revocaciones sobre los mismos bytes antes de interpretar el documento. Un resultado criptográfico válido aún requiere comprobar el contenido.

```sh
ssh-keygen -Y verify -f "$APPROVED_SIGNERS" -I rehearsal-owner -n invoicing-rehearsal-dev-v1 -r "$REVOKED_KEYS" -s manifest.json.sig < manifest.json
```

5. Rechazar claves duplicadas en el documento, campos ausentes o desconocidos, decisión distinta de APPROVE, tiempo inválido y cualquier discrepancia con el plan y la versión aprobados. Consumir una sola vez mediante registro condicional por autorización y por operación. Una repetición exacta permite consultar la operación ya vinculada. Un efecto incierto exige comprobar el estado físico antes de reanudar. No reutilizar un identificador con otro contenido.

| Compuerta | Evidencia que debe revisar el titular |
|---|---|
| FREEZE | Corte ERP, cinco pruebas de pausa, correo, drenaje y punto recuperable alcanzado. |
| VALIDATE | Solicitud y procedencia de creación, identidad física actual, controles de escritura y exclusiones. |
| SWITCH | Inventario y conciliaciones, ruta del publicador, ingreso, plan de cambio y retorno previsto. |
| RETURN | Destino pausado, compromisos, escrituras y efectos sin conciliar en cero, origen comprobado y generación nueva. |

No emitir una aprobación de prueba contra un destino real. Mientras el operador pueda sustituir el verificador o ejecutar el efecto por otra vía, mantener las cuatro compuertas cerradas.

El valor de `approval_digest` se calcula como SHA-256 hexadecimal en minúsculas de los bytes exactos del manifiesto cuya firma verificó el custodio. No volver a serializarlo. El SHA-256 del expediente es otro campo dentro del manifiesto y se compara con la versión fijada. Antes de operar probar dos consumos simultáneos y un fallo entre la acción y su constancia. Para `verify_return` se conserva la huella del manifiesto SWITCH. Antes de cambiar de vuelta se exige la autorización RETURN independiente con su propia huella.

### Componente del custodio para B1

La única entrada prevista es `OwnerCustodian.consume(manifest, signature)`. El custodio genera el reto mediante `Approval.manifest()` con su inventario, entrega esos bytes exactos y la evidencia al titular y conserva el reto. Antes de firmar, comprobar la versión, la huella del expediente y cada campo en el dispositivo separado. La vigencia usa segundos UTC e intervalo cerrado al inicio y abierto al final. La generación de ingreso de SWITCH y RETURN corresponde al ingreso reabierto. RETURN también exige la generación posterior de los trabajadores.

El custodio instala por un canal separado las rutas absolutas de firmantes y revocaciones. Mantener un único titular habilitado con la identidad y el espacio de nombres de la guía. Proteger los archivos, el reloj, el ejecutable, el diario y el registro frente a sustitución. El registro condicional externo queda excluido de las restauraciones. Leer cada identidad física con una consulta independiente a la tabla indicada y calcular la misma huella de recurso e identificador que usa el adaptador de recuperación. Nunca derivarla del manifiesto recibido.

| Estado | Acción |
|---|---|
| Sin constancia | Comprobar firma, reto, evidencia, predecesor, identidad y tiempo antes de reservar la operación y su identificador. |
| STARTED | Detener el avance y conciliar el efecto físico y el diario. No liberar la reserva ni repetir la acción a ciegas. |
| COMPLETED | Consultar el resultado. Reanudar VALIDATE solo con el mismo diario y destino revalidados, antes del cambio de ruta. |

Falta instalar el adaptador independiente de inventario y retorno. Debe observar las dos rutas y volver a exigir sus precondiciones al efectuar el retorno. Impedir rutas directas al orquestador y al registro. La biblioteca por sí sola carece de esa separación.

### Alta independiente antes del primer ensayo

El titular utiliza un dispositivo separado. El custodio externo administra el verificador fuera del alcance de la administración actual. Completar una sola vez el alta y repetirla al cambiar de clave, administrador, mecanismo de ejecución o frontera de permisos.

1. El titular crea una clave específica en su dispositivo. Entrega al custodio únicamente la parte pública por el canal privado acordado. Ambos comparan la huella completa por un segundo canal autenticado. Si no coincide, detener el alta.
2. El custodio fija la clave, el nombre y el espacio de nombres, crea el registro de revocaciones y protege los archivos contra escritura y sustitución. Prueba la posesión con un reto aleatorio de alta distinto de un manifiesto de operación. No entregar ese reto al ejecutor.
3. El custodio verifica la revisión instalada y aporta evidencia de que el operador, incluso desde sus sesiones administrativas, no puede alterar el código, la confianza, el registro, los roles ni los controles superiores. Probar también la denegación de acceso directo al efecto y al cambio de generación. Revisar por separado quién puede asumir cada rol.
4. En un entorno de prueba del custodio, comprobar revocación con una clave de prueba, documento alterado, expiración, doble solicitud, interrupción y sustitución de destino. La revocación de ensayo debe usar una lista separada de la de operación.
5. El custodio conserva las evidencias completas en su archivo protegido. El reporte compartido recoge solo la revisión, el alcance, el resultado de cada denegación y las referencias opacas a las constancias. Una ausencia de evidencia mantiene B1 y B6 pendientes.

El alta acredita la vía de aprobación. Cada ejecución requiere después su propio expediente de FREEZE, VALIDATE, SWITCH y RETURN. Ante pérdida del dispositivo, revocar por el canal independiente y bloquear nuevas acciones hasta completar el alta de la nueva clave.

Antes de reservar se consultan las dependencias en el diario del orquestador y el estado del ingreso en el inventario independiente. La pausa de FREEZE debe haber superado el tiempo de drenaje. Durante la ejecución el orquestador vuelve a verificar sus condiciones. Tratar únicamente COMPLETED como resultado terminado. Si la firma caduca antes de reanudar una validación, mantener el bloqueo y conciliar con el custodio. No sustituir la reserva. El custodio limita la vigencia al intervalo de operación acordado y debe verificar la generación de retorno en el cambio efectivo.

### Prueba de posesión del titular sin autorizar operaciones

Ejemplo para equipos con OpenSSH compatible con `ssh-keygen -Y`. Consultar el [manual de OpenSSH](https://man.openbsd.org/ssh-keygen.1). Usar un directorio privado nuevo en cada extremo. Si ya hay archivos del mismo nombre, detenerse. Preferir un dispositivo con presencia física. Para una clave de archivo en un equipo separado con disco cifrado, el titular ejecuta lo siguiente y establece una frase de paso única cuando se le solicite.

```sh
umask 077
ssh-keygen -t ed25519 -C rehearsal-owner -f ./approval
ssh-keygen -lf ./approval.pub
```

Enviar solo `approval.pub` al custodio. El custodio ejecuta el segundo comando sobre la copia y ambos cotejan toda la huella por llamada autenticada. El titular conserva `approval` y la frase de paso fuera del alcance del operador y el custodio. No usar el chat ni el repositorio para intercambiar archivos.

El custodio comprueba que es una sola clave pública y que no ha sido revocada. En el directorio nuevo prepara un registro temporal exclusivo de alta. El custodio debe disponer del registro de revocaciones vigente en una ruta protegida indicada por REVOKED_KEYS. Si falta, detener el alta.

```sh
umask 077
printf 'rehearsal-owner namespaces="invoicing-rehearsal-enrollment-v1" %s\n' "$(cat ./approval.pub)" > ./enrollment_signers
test -r "${REVOKED_KEYS:?}" || exit 1
printf 'ENROLLMENT ONLY %s\n' "$(openssl rand -hex 32)" > ./challenge.txt
```

El custodio registra el reto pendiente, su vencimiento y su destinatario por el canal independiente. Envía `challenge.txt` al titular. El titular comprueba que solo hay una línea con el prefijo de alta y 64 caracteres hexadecimales, confirma el reto con el custodio y firma en su dispositivo.

```sh
ssh-keygen -Y sign -f ./approval -n invoicing-rehearsal-enrollment-v1 ./challenge.txt
```

El titular devuelve únicamente `challenge.txt.sig`. El custodio contrasta la firma contra su archivo original y la lista vigente.

```sh
ssh-keygen -Y verify -f ./enrollment_signers -I rehearsal-owner -n invoicing-rehearsal-enrollment-v1 -r "${REVOKED_KEYS:?}" -s ./challenge.txt.sig < ./challenge.txt
```

Exigir salida exitosa, reto vigente y consumo único. Registrar la prueba de posesión por separado. La lista temporal no sirve para operaciones. Mantener cerradas las compuertas hasta comprobar la instalación, la separación administrativa y las denegaciones del alta independiente.

### Simuladores para repetir un corte

Para preparar la plantilla local usar `create_rehearsal_simulators(targets, names=SimulatorNames(source, run))` con los UUID contrastados del expediente. Conservar el mismo par en reintentos y una ejecución distinta por copia. Comprobar contra el inventario que ningún identificador se reutiliza para otro origen. La variante sin parámetros conserva la pila pasiva inicial. No reutilizar los permisos de esa pila ni conectar el remitente ordinario a los recursos de ensayo. Antes de instalar se requiere revisar el diff, los permisos y las rutas por ejecución.

### Instalador del alta del custodio

El paquete ejecuta exclusivamente la prueba de posesión anterior. No incluye claves, configuración de nube ni el ejecutor de operaciones. Requiere un equipo POSIX de administración independiente, Python 3.12, OpenSSH en `/usr/bin/ssh-keygen` y almacenamiento local protegido con bloqueo de archivos y cambio de nombre atómico. No compartir el directorio de instalación ni replicarlo entre nodos. El custodio controla el reloj, los directorios superiores y el registro de revocaciones. Mantenerlos fuera del alcance del operador.

Desde una revisión verificada, el custodio puede construir el archivo autónomo y comprobar su huella por un segundo canal. Usar un destino nuevo.

```sh
uv run --locked python -m tools.recovery.build_enrollment custodian.pyz
shasum -a 256 custodian.pyz
```

El custodio recibe solo la clave pública Ed25519 o Ed25519 de dispositivo. Coteja la huella completa con el titular por otro canal. Fija en `OWNER_FINGERPRINT` ese valor independiente y en `REVOKED_KEYS` la ruta absoluta canónica de la lista vigente. El archivo debe ser regular, propiedad del custodio, sin escritura para terceros y dentro de un directorio privado. No crear un registro vacío para superar el control. Antes de emitir un reto el custodio comprueba manualmente la vigencia de la clave en su registro. Las actualizaciones del registro deben adquirir el mismo bloqueo exclusivo de archivo de `registry/lock` durante el cambio. El instalador verifica la firma contra una copia de la lista y contrasta su contenido otra vez al publicar la constancia. Ejecutar en una carpeta privada nueva del custodio, con el paquete verificado y la clave pública. Las rutas no deben contener enlaces simbólicos. Detenerse ante cualquier error.

```sh
umask 077
python3.12 -I -S ./custodian.pyz install ./registry ./approval.pub "${OWNER_FINGERPRINT:?}" "${REVOKED_KEYS:?}"
python3.12 -I -S ./registry/custodian.pyz challenge > ./challenge.txt
```

Transferir al titular únicamente `challenge.txt`. Aplicar el procedimiento de firma del reto en su dispositivo separado. El plazo de posesión es de diez minutos. El proceso conserva el original y bloquea otro reto vigente. Si vence, generar uno nuevo en otro archivo de salida. Conservar el archivo de salida original hasta completar la comprobación. Devolver únicamente la firma al custodio.

```sh
python3.12 -I -S ./registry/custodian.pyz confirm ./challenge.txt.sig
```

Tras un cierre correcto, `registry/enrolled` contiene juntos `receipt.json` y `signers`. Verificar la huella de los firmantes frente a la constancia. Archivar el reto y la firma por el canal protegido del custodio. Usar siempre el registro vigente de revocaciones al verificar cualquier operación posterior. Una segunda confirmación se bloquea. Ante interrupción inspeccionar el directorio y la constancia antes de decidir cómo proceder. No reinstalar encima ni eliminar el registro.

La prueba local usa una clave sintética, dos directorios del mismo equipo y procesos independientes. Solo el custodio externo puede acreditar la instalación definitiva y la separación de administración. Mantener cerrados FREEZE, VALIDATE, SWITCH y RETURN.

### Inventario de rutas antes del cambio de copia

Para cada ejecución, el custodio obtiene de forma independiente el inventario regional de Lambda y SQS con clientes de lectura. Vincular `RehearsalRoutes` a `RehearsalTarget` solo para preparar el paquete contenido. Cotejar la tabla, el depósito de recibos, el rol, el manejador y la reserva cero de ambos simuladores. Contrastar la URL SOAP protegida por AWS_IAM con la función de esa copia y las cinco colas con sus identidades físicas. Repetir la lectura al verificar el paquete. No reutilizar los valores de otra ejecución ni extraer el inventario de la propia plantilla.

Comprobar las versiones regionales, sus variables y destinos de error, y todas las asignaciones de eventos. Rechazar consumidores o productores cruzados y destinos de fallo configurados en el publicador. Una sección de fallo vacía en la lectura de Lambda carece de destino. Inspeccionar también el paquete antes de desplegar. Verificar por separado los permisos efectivos, los destinos de invocación asíncrona y el drenaje. El inventario de variables por sí solo no identifica a todos los productores posibles.

Esta variante conserva las reservas a cero y los bloqueos de proveedor. Ante una discrepancia mantener el ensayo detenido y conservar el inventario depurado. La preparación de rutas no habilita la firma, el envío, la conmutación ni el retorno.
