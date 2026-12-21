# #259 · Verificación de los nueve controles del primer piloto

## Resumen

**Dictamen de T5.16 desfavorable para abrir la emisión.** El candidato derivado de `bb1d412` corrige los fallos de verificación descritos a continuación y mantiene cerrada la escritura del ERP. Codelabs asume la custodia completa del piloto según [ADR 015](../architecture/decisions/production_pilot.md). La apertura fiscal sigue siendo una decisión separada del titular.

La ampliación sobre `b0ea98b` prepara la generación operativa y corrige la restauración del piloto en local con datos ficticios. Se corrigió la configuración en la cuenta de evidencia por SSO y se contaron versiones y marcadores sin leer objetos. En dev se realizaron dos ensayos separados con tablas temporales, uno de restauración y otro de exclusión de escritores de recuperación. Sin cambios en la aplicación activa de dev, accesos a la cuenta productiva, emisiones ni correos. El código requiere integración y comprobación del paquete correspondiente.

## Controles y responsables

| Control | Estado | Resultado y condición de cierre |
|---|---|---|
| C082 | Parcial | Desarrollo verificó la carga funcional y los accesos con caché fría en memoria. Operaciones debe medir recursos, cuotas y costo atribuible en aislamiento. La conciliación de la factura de AWS continúa después del lanzamiento. |
| C087 | Parcial | Dos copias físicas íntegras y dos reconstrucciones locales del mismo corte con resultados equivalentes. Falta completar T5.15 con conciliación y reversión del servicio desplegado. Se mantiene el [ADR 013](../architecture/decisions/dev_celcer.md). |
| C088 | Parcial | DynamoDB rechazó siete escrituras del ensayo de recuperación en dev. El piloto protegió 64 solicitudes en local y rechazó 81 permisos desviados. El cambio y la evaluación del retorno pasaron con las 18 funciones en local. Faltan drenaje, conciliación, cambio y retorno de la API desplegada. |
| C089 | Parcial | Medidos los tiempos de restauración y la pérdida al corte en DynamoDB. Faltan RPO y RTO del servicio con efectos conciliados. |
| C090 | Parcial | Destinos corregidos y verificados. Faltan las reglas efectivas en origen, una versión replicada y su recuperación. |
| C103 | Parcial | Los tres consumidores requieren la ruta de pausa en la plantilla. Falta verificar en el canal del piloto remitente, cuotas, permisos, credenciales de contingencia, eventos y entrega. |
| C104 | Parcial | Se revisaron los quince escenarios y el cambio local. El dictamen requiere las mediciones físicas y la revisión de la versión integrada. |
| C105 | Parcial | El perfil preparado mantiene cerrada la escritura del ERP. Falta verificar alarmas, inventario, vaciado, conmutación y reversión con la versión autorizada. |
| C106 | Pendiente | Tras la aceptación, el titular autoriza por separado el ambiente 2, emisor, certificado, serie, corte y primer envío legítimo. |

## Archivos e invariantes

- [Paquete](../../src/invoicing/adapters/recovery/stage2_package.py) y [topología](../../src/invoicing/adapters/recovery/stage2_topology.py). El emisor aprobado y el único grupo permitido se contrastan con los trabajadores. Una asignación válida con el ARN anterior en el publicador podía superar el control y bloquear los eventos. Se exige la misma ruta al evaluar el cambio y el retorno. Se conserva el vínculo específico de los ensayos locales.
- [Grupos de recuperación](../../src/invoicing/ports/state/bulk_recovery_groups.py). Síntesis, arranque, comprobación de plantilla y recuperación comparten el mapa del piloto. Un desplazamiento enviaba el trabajo a otro grupo. El [procedimiento](../runbooks/restore.md#primer-piloto-de-codelabs) exige también cotejar la huella del mapa que recibe el adaptador físico.
- [Reactivación de correo](../../src/invoicing/composition/reactivate_issuer_mail.py). Se valida el emisor antes de acceder a su reputación. El [verificador](../../tools/check_pilot_template.py) exige el parámetro de pausa correcto en entrega, ingreso de eventos y conciliación. La admisión fiscal permanece separada de la cuota de correo.
- [Trazabilidad](../architecture/TRACEABILITY.md) de §7.4, §8, §10, §11 y §17. El perfil exige una generación operativa independiente de la admisión y del feed. Se contrasta antes del cambio y del retorno. El escritor protegido conserva el grupo, el feed inmediato y una condición transaccional por escritura. No se desplegaron funciones ni se ampliaron permisos.

## Configuración de evidencia

Operaciones verificó la cuenta antes de la lectura. Los depósitos de diario y evidencia fiscal tenían versionado, Object Lock, bloqueo de acceso público y cifrado KMS. La clave habilitada coincide con la referencia del ambiente en el inventario y tiene rotación. La política de cada destino contempla la versión del depósito, la réplica de objetos y etiquetas para el rol esperado. La del diario requiere evaluar la conservación por prefijo. El depósito fiscal tiene retención predeterminada de siete años en modo GOVERNANCE.

El 20 de diciembre de 2026, hora de Ecuador, se corrigieron las diferencias con [storage.py](../../infra/storage.py). CloudFormation terminó en `UPDATE_COMPLETE`. Se conservó la plantilla desplegada salvo por los ciclos de vida de dos depósitos y dos denegaciones en la política del diario. La referencia indirecta de la política fiscal se reevaluó y su contenido permaneció idéntico. Sin reemplazos, cambios de claves, cambios de certificación ni borrados manuales.

| Destino | Vencimientos verificados en días para versión vigente / anterior |
|---|---|
| Diario | `manifests/` 1/1, `restores/` 400/1 y `admissions/` 120/120. La política deniega `s3:BypassGovernanceRetention` para manifiestos y admisiones. |
| Fiscal | `signing/` 2557/1. Se conservaron las cinco reglas previas y la protección de `claim/`. |

Se comprobaron cero versiones y cero marcadores en los cuatro prefijos inmediatamente antes y después de ejecutar. Se cotejaron las configuraciones efectivas y las políticas con el cambio aprobado. Las [reglas de ciclo de vida de S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lifecycle-mgmt.html) cubren también los objetos futuros. Una configuración de destino correcta no demuestra entrega ni recuperación.

El verificador de Stage 2 no recibe la fundación de origen. Una permutación de los dos ARN ficticios de KMS permite sintetizar reglas con la clave del ambiente equivocado. Antes de promover, contrastar las dos reglas del ensamblado exacto con la salida de la cuenta de evidencia para ese ambiente. El [procedimiento de recuperación](../runbooks/restore.md) mantiene el bloqueo si difieren. Falta comprobar el origen autorizado, una versión replicada y su restauración.

## Correcciones en la recuperación del piloto

El [adaptador de tabla](../../src/invoicing/adapters/dynamodb/dynamo_table_recovery.py) rechazaba el grupo al usar un escritor protegido. Tras corregir ese rechazo se reprodujeron cuatro entradas incorrectas antes del PITR. Se exige en el piloto un expediente del ambiente 2, la generación y el grupo en su posición original. Se comprueba el contexto al restaurar y al validar de nuevo. La [prueba de transacción](../../tests/acceptance/test_restore_table.py) comprueba la condición del escritor, el límite de 99 operaciones de negocio y el grupo del emisor. El perfil general sin mapa ni generación no acredita una restauración del piloto. Operaciones debe cotejar el emisor y el mapa aprobados antes de solicitarla.

La revisión reprodujo además tres configuraciones con indicadores de ensayo que superaban la verificación aunque el proceso no podía iniciar. La preparación, la lectura del paquete, el arranque y la verificación en vivo comparten la comprobación de generación del piloto. El cambio de tabla continúa condicionado al drenaje físico.

## Resultado del ensayo físico de tablas de C087 y C089

**Dos restauraciones correctas en AWS dev y tres tablas retiradas.** Operaciones aplicó la excepción puntual autorizada al ADR 013. El 20 de diciembre de 2026, hora de Ecuador, se usó únicamente DynamoDB en `us-east-1` con datos sintéticos. Se verificó la identidad por SSO y la disponibilidad de los tres nombres. Se contrastaron los permisos del operador y el acceso a las tablas e índices de 18 roles de servicio, incluidas las funciones de dev. Se revisaron también sus políticas para descartar permisos condicionales. No se modificaron permisos. No se consultaron datos fiscales ni se conectaron consumidores, streams, correo o Celcer.

El control final se confirmó a las 01:18:37.098 UTC. Se congeló el origen y se fijó el **2026-12-21 a las 01:18:39 UTC**. La primera comprobación con el corte disponible llegó a las 01:23:55.736 UTC, 316,737 segundos después del corte, con sondeos cada 20 segundos. En esa lectura, el punto más reciente publicado por DynamoDB tenía un desfase de 300,04 segundos. Ese desfase y la espera de disponibilidad son medidas diferentes.

| Copia | Solicitud UTC | Hasta tabla e índice activos (s) | Hasta validación (s) | Filas | Claves de índice | Filas faltantes |
|---|---|---:|---:|---:|---:|---:|
| A | 01:23:56.156 | 235,842 | 240,889 | 521/521 | 520/520 | 0 |
| B | 01:27:57.450 | 153,873 | 158,844 | 521/521 | 520/520 | 0 |

Los tiempos se miden desde cada solicitud. El estado activo se observó cada cinco segundos. Las solicitudes fueron consecutivas y partieron del mismo origen. Durante la creación se verificó el ARN de origen y se registraron la coincidencia, el instante del corte y las huellas de los identificadores físicos. Las tres identidades son distintas. Se cotejaron las claves de la tabla, el esquema y la proyección del índice `GSI_DUE`. Hubo lectura fuerte paginada de las tablas y verificación independiente del índice con consistencia eventual. Coincidieron el origen antes y después, las dos copias y los valores esperados de 500 filas de lote, 20 de caja y un control final sin indexar.

| Huella SHA-256 | Valor |
|---|---|
| Contenido por clave | `d9aca5dac78c90293a4cb27a44354ce40de2f806e9c5f28b92432e467bec06cd` |
| Índice por clave | `7c521094c875c59eba56431db78a7abe9084168f57a6b332a4df5b72d7bef71f` |
| Identidad de origen | `7bd2237a40a4f9012eba12fdc9c916c261b17c45ecc195250cafe736caef20d0` |
| Identidad A | `35d7391cfd38195e3ed737193e617db2d40f9324585797c8555f2ae172e90b3e` |
| Identidad B | `984043623d137c1606a1be3c1ecad8f496359610ac98d02518c6d8bbbe78872c` |

Tras cotejar identidades y etiquetas, se comprobó PITR desactivado antes de cada baja. Se retiraron ambas copias y luego el origen. La comprobación final a las 01:31:07.171 UTC confirmó la ausencia de las tres tablas. Desde la solicitud de creación hasta esa comprobación transcurrieron 776,461 segundos.

El **costo modelado del ensayo completo** fue de aproximadamente USD 0,00367. DynamoDB informó 1041 unidades de escritura y 96,0 de lectura en las operaciones instrumentadas. Se mantienen los supuestos conservadores de 0,01 GB por tabla, dos restauraciones, almacenamiento para las tres tablas durante todo el ensayo y PITR en el origen. Se usan las [tarifas de Virginia del Norte](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonDynamoDB/current/us-east-1/index.json) referenciadas abajo. Este cálculo excluye impuestos y gastos compartidos. No se consultó facturación.

**Alcance pendiente.** C087 y C089 pasan a parciales. La pérdida observada fue cero para el corte verificado con el origen congelado. Se midió la recuperación de tablas. Para T5.15 falta reconstruir efectos, conciliar y comprobar el regreso al servicio. El ensayo no acredita el RPO ni el RTO de la API, la réplica en otra cuenta, la conmutación de trabajadores ni el retorno. La autorización excepcional termina con la retirada de las tres tablas.

## Procedimiento y presupuesto aprobados para esta ejecución

**Alcance autorizado y ejecutado por única vez.** Excepción puntual al ADR 013 en dev, región `us-east-1`, durante dos horas. Se autorizó crear, medir y retirar tres tablas DynamoDB Standard bajo demanda, cifradas con clave propiedad de AWS. Reservar los nombres `pitr259-<uuid>-source`, `pitr259-<uuid>-a` y `pitr259-<uuid>-b`. Validar cuenta por SSO, ausencia de tablas homónimas y aislamiento frente a roles y procesos activos. Si no puede acreditarse, detenerse. Sin cambiar IAM ni conectar Lambda, S3, colas, certificados, Celcer, correo o simuladores.

1. Registrar nombres, etiquetas de ejecución e identidades físicas. Activar PITR en el origen sintético y comprobar su ventana. Cargar 500 filas de lote, 20 de caja y un registro de control determinista. Congelar las escrituras, obtener un resumen canónico por clave y fijar el corte al segundo UTC después de la última escritura confirmada.
2. Esperar que el corte esté dentro de la ventana restaurable. Ejecutar dos [restauraciones independientes](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/PointInTimeRecovery.Tutorial.html) directamente desde el origen al mismo instante. Registrar por destino el tiempo hasta `ACTIVE` y hasta validar índices, conteos, control y huellas con lecturas fuertes paginadas. Comparar la última escritura recuperada con la esperada y cuantificar cualquier pérdida. Informar por separado el desfase del último punto disponible. El ensayo solo mide las tablas. No cubre el RTO ni el RPO integral del servicio, la réplica de evidencia o el cambio de tráfico.
3. Usar los [permisos existentes de recuperación](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/backuprestore_IAM.html) únicamente para esos nombres. Verificar `sts:GetCallerIdentity`, `dynamodb:CreateTable`, `DescribeTable`, `TagResource`, `ListTagsOfResource`, `DescribeContinuousBackups`, `UpdateContinuousBackups`, `RestoreTableToPointInTime`, `GetItem`, `Scan` y `DeleteTable`. Limitar `PutItem` al origen. No otorgar permisos nuevos.
4. Incluso ante fallo, contrastar cuenta, nombre, identidad y etiquetas antes de retirar cada tabla autorizada. Desactivar y verificar PITR antes de la baja para evitar una [copia automática al eliminar](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/PointInTimeRecovery_Howitworks.html). Retirar destinos y luego origen, comprobar ausencia de los tres y registrar cualquier residual. Ante una identidad dudosa, suspender su borrado y escalar.

Con las [tarifas regionales de DynamoDB](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonDynamoDB/current/us-east-1/index.json) y el [modelo de recuperación](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamodbDisasterRecoveryStrategy.html) se estiman **USD 0,012**. Se presupuestan 0,01 GB por tabla incluidos índices, dos restauraciones a USD 0,15/GB, 10.000 unidades de escritura y 20.000 de lectura a USD 0,625 y 0,125 por millón, respectivamente. Dos horas de almacenamiento y PITR para tres tablas a USD 0,25 y 0,20 por GB-mes añaden unos USD 0,000037. El plan exigía suspender nuevas operaciones de prueba si la proyección superaba USD 0,10 o dos horas, manteniendo la retirada. Es una estimación sin impuestos ni gastos compartidos. No representa un límite automático ni un cargo observado.

## C088 · Cambio y evaluación del retorno

Con el paquete del piloto sintetizado con datos ficticios se ejercitaron `RestoreOrchestrator.switch` y `verify_return`. Se usaron 18 funciones con tabla, una sin estado y respuestas locales de los lectores de Lambda y del inventario. El caso válido pasó ambas comprobaciones. El publicador deshabilitado quedó bloqueado antes y después de la corrección. Las cuatro desviaciones siguientes, aplicadas una por vez sobre la revisión `be6089c`, superaban indebidamente ambas comprobaciones.

| Desviación aplicada | Cambio corregido | Evaluación del retorno corregida |
|---|---|---|
| Filtro sin la regla de intenciones pendientes | Bloqueado | Bloqueada |
| Respuesta por registro desactivada | Bloqueado | Bloqueada |
| Posición inicial `LATEST` | Bloqueado | Bloqueada |
| Función de API configurada para certificación | Bloqueado | Bloqueada |

La preparación, la lectura del paquete y la comprobación de la topología usan el mismo criterio para el publicador del piloto. Se exige un patrón JSON que reúna el prefijo de la intención y el estado pendiente. El [inicio del flujo en Lambda](https://docs.aws.amazon.com/lambda/latest/dg/with-ddb.html) se fija en `TRIM_HORIZON` para evitar omitir eventos al crear la asignación. La [respuesta parcial](https://docs.aws.amazon.com/lambda/latest/dg/services-ddb-batchfailurereporting.html) permite procesar el fallo de un registro reportado por el publicador. También se verifican el ambiente del despliegue y el ambiente fiscal de cada función con tabla. Operaciones debe verificar por separado las reglas de proyección del feed, las métricas y la cola de errores.

Las lecturas de escritores anteriores y eventos sin publicar, con valor desconocido o igual a uno, bloquearon el cambio y la evaluación del retorno. Para el retorno también se rechazaron compromisos, escrituras y efectos sin conciliar con cualquiera de esos valores. Los ceros del control positivo son valores de prueba. No acreditan drenaje físico. La síntesis de los perfiles predeterminado y piloto produjo 16 plantillas en total sin diferencias de recursos al excluir el código empaquetado. La preparación mantiene cerradas las escrituras del ERP.

### C088 · Escritores de recuperación en DynamoDB de dev

**Resultado parcial del 20 de diciembre de 2026.** Los procesos protegidos rechazaron las escrituras fuera de turno y el ensayo impidió volver a una tabla desactualizada. Falta verificar la conmutación de la API desplegada.

Codelabs autorizó una excepción puntual al ADR 013 para dos tablas sintéticas en `us-east-1`. Se verificó la cuenta por SSO, la disponibilidad de ambos nombres y el permiso del operador para las 24 combinaciones de acción y recurso. La revisión de permisos de los 18 roles de servicio evaluados no encontró acceso a las tablas. No se modificó IAM. El ensayo duró 77,1 segundos, incluida la retirada. No hubo despliegue, tráfico de Celcer, correos ni acceso a producción.

Cuatro procesos locales conservaron su tabla y generación originales durante la prueba sobre `e41888f`. Se usaron `DynamoStateStore.recovery`, `RehearsalWriter` y `ChangeFeed`. Cada activación comprobó en la misma transacción que la otra tabla estaba deshabilitada. Con ambos escritores detenidos lógicamente, el controlador comparó dos lecturas fuertes sucesivas de cada inventario. La copia se realizó por transacción, sin PITR. Para comparar contenido se excluyó el registro de control del escritor y se normalizó únicamente la generación del feed.

| Comprobación | Resultado observado |
|---|---|
| Dos cambios de origen a destino | Coincidieron 25 y 28 registros respectivamente antes de activar el destino. |
| Exclusión | DynamoDB canceló 7 de 7 intentos por la condición del escritor. Una lectura fuerte confirmó que ninguno dejó su marca. También se rechazó la generación anterior al reactivar la misma tabla. |
| Retorno limpio | Sin cambios en destino, el controlador permitió volver al origen con generación 3. Se añadió el evento 13. |
| Retorno con trabajo nuevo | En destino con generación 4 se añadió el evento 14. Una operación cambió cuatro registros. El controlador denegó el retorno y ambos escritores quedaron deshabilitados. |
| Repetición | La condición de unicidad rechazó el segundo intento de la operación 14. El inventario permaneció idéntico. |
| Feed y snapshot | Coincidieron los 12, 12, 13 y 14 eventos de cada lectura, sin huecos ni duplicados. Los tres cursores de generación anterior devolvieron `RESYNC_REQUIRED`. |
| Retirada | Se cerraron los cuatro procesos. Se verificaron la identidad y las etiquetas de cada tabla, con PITR y Streams desactivados. Tras eliminarlas se comprobó la ausencia de las dos. |

**Costo modelado de DynamoDB inferior a USD 0,001.** El SDK informó 322 unidades de lectura y 160 unidades agregadas en las transacciones con consumo informado. Ocho cancelaciones no informaron capacidad. Para presupuestar con margen se modelaron 1.000 unidades de escritura y 2.000 de lectura, más 0,02 GB durante 77,1 segundos. Con las [tarifas de Virginia del Norte](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonDynamoDB/current/us-east-1/index.json) de USD 0,625 y 0,125 por millón respectivamente y USD 0,25 por GB al mes de 730 horas, la estimación es USD 0,00088. La factura de AWS queda fuera de esta medición.

El controlador temporal tomó las decisiones de cambio y retorno. Esta ejecución no ejercitó `RestoreOrchestrator.switch` ni `verify_return`. El ensayo físico precedió a la corrección de las funciones ordinarias.

### C088 · Escritores ordinarios del piloto en local

En `e41888f`, las generaciones 8 y 9 de cada uno de los 16 perfiles con escritura producían la misma solicitud de DynamoDB tanto en la tabla original como en una restaurada. Se capturaron las transacciones de `Runtime.store` con un cliente inyectado y una escritura sintética. Ninguna de las 64 solicitudes exigía el control del escritor. La repetición con la corrección distinguió las 32 parejas. Las 64 solicitudes comprobaron dentro de su transacción la tabla de aplicación, la identidad física aprobada, la ejecución, la generación y la habilitación. La prueba usa las configuraciones de cada perfil, sin invocar los servicios externos de los handlers.

- La aplicación y la recuperación se excluyen por la presencia de `applicationTable` en el control del piloto. Las transacciones preparadas antes de transferir la escritura se rechazaron en memoria. La generación de 38 cifras se serializó y la de 39 se rechazó antes de abrir el cliente.
- El verificador aceptaba el cambio sin la fila de control. Ahora contrasta el origen deshabilitado y el destino vinculado antes y después del inventario, también en reanudación. Para evaluar el retorno deben estar ambos deshabilitados. Se rechazaron la identidad o ejecución ajenas, el origen activo, la fase de recuperación, el destino inactivo al cambiar, su reactivación indebida al evaluar el retorno y un cambio del origen durante la observación.
- Con el paquete sintetizado de 18 funciones con tabla y lectores locales, se aceptaron el cambio y la evaluación de retorno válidos. Ambas operaciones rechazaron el publicador deshabilitado y las cuatro desviaciones del cuadro anterior. La comparación de 16 plantillas, excluyendo el código empaquetado, solo encontró dos variables en las 18 funciones del piloto y el permiso transaccional de comprobación en sus 16 roles escritores. La API y el firmante conservan solo lectura. El control previo sigue indicando `erp-write-closed`.
- El costo marginal modelado es USD 0,00670 por mil documentos si se mantienen las 13.937 transacciones por 520 documentos de P-15. Se aplican dos unidades de lectura por condición a USD 0,125 por millón según el [modelo de costo](issue-259-volume-cost.md). Quedan fuera reintentos y cambios de capacidad bajo concurrencia. No se han medido latencia ni contención de esa fila bajo carga real.

### C088 · Ruta de la tabla restaurada en local

En `d97d002`, modificar solo `STATE_TABLE` en las 18 funciones dejaba las políticas y el stream en el origen. La preparación y la lectura del paquete lo aceptaban. El [ADR 015](../architecture/decisions/production_pilot.md) vincula ahora tabla, índice y stream mediante una única referencia. Se usaron cuentas ficticias, clientes inyectados y el orquestador de recuperación. No hubo operaciones de AWS en esta ampliación.

| Comprobación | Resultado local |
|---|---|
| Síntesis | Cinco configuraciones de ocho plantillas. El perfil predeterminado y el piloto base conservaron sus recursos al excluir los archivos de código. La copia mantuvo los 223 recursos de Stage 2. Cambiaron las referencias en 18 funciones y 18 políticas y se reemplazó la asignación del publicador. Se conservaron las salidas de la fundación. |
| Permisos | Al desviar un recurso por vez al origen, se rechazaron las 81 variantes de tabla, índice o stream. La regla de listado de streams del publicador conserva su alcance previo. Se exige la condición transaccional para los 16 escritores. La API y el firmante conservan solo lectura. |
| Protección del control | Las 96 variantes de permisos indebidos se rechazaron. Para cada uno de los 16 roles se probó una política administrada en el rol, una adjunta desde otro recurso, la falta de la condición de control, una escritura sobre el propio control, una escritura global y una con comodín que abarcaba el control. También se rechazó la escritura desde un lector. |
| Cambio y evaluación de retorno | Con las 18 funciones y sus roles, el orquestador aceptó ambos casos válidos. Rechazó en ambas operaciones las 13 desviaciones individuales. Siete afectaban al publicador, al filtro, al inicio, a la respuesta parcial, al ambiente, al consumidor residual o al rol. Seis afectaban a la pausa de admisión o barrido, a los escritores anteriores o a los eventos sin publicar, con un valor positivo o desconocido para estos dos contadores. |
| Paquete de vuelta | El origen de generación 7 y la copia de generación 8 tenían identidades y ejecuciones distintas. La plantilla de vuelta conservó la identidad y ejecución del origen con generación 9. El acceso de escritura del ERP siguió cerrado. |

**Pendiente para C088.** Operaciones debe aplicar el [procedimiento](../runbooks/restore.md) bajo pausa autorizada, acreditar el inventario y los permisos efectivos, medir el drenaje de las funciones, verificar las rutas desplegadas y conciliar colas, publicaciones y efectos antes de reabrir. El ejecutor de `tools/recovery/gate_execution.py` requiere el ensayo retirado y no corresponde al piloto. Quedan sin medir el tiempo de recuperación y la pérdida del servicio completo.

### C087–C089 · Recuperación con una corrección pendiente en local

Se reprodujo el mismo corte sintético dos veces con destinos distintos. El coordinador completó doce etapas en cada pasada. En la segunda se interrumpió después de aplicar la primera admisión y antes de guardar el cursor. Otro coordinador retomó el trabajo. Se reconstruyeron dos admisiones confirmadas, incluida la corrección de la factura devuelta, y se concilió una serie del ERP. Un evento de entrega resolvió la respuesta perdida del proveedor sin repetir el correo. Se recuperaron las dos supresiones, incluida la interrupción tras guardar la evidencia.

Ambas pasadas coincidieron en 27 registros lógicos y dos eventos consecutivos del feed. Para comparar se normalizaron los identificadores generados y las particiones derivadas. El inventario local de tres trabajadores bloqueó el cambio con tres intenciones pendientes. Tras retirar el permiso de escritura anterior se publicaron tres mensajes distintos y cero al repetir. Se verificó el cambio de destino y se rechazó el retorno mientras los tres efectos seguían abiertos.

| Trabajo de la revisión anterior por pasada | Antes | Después |
|---|---|---|
| 60 entregas de prueba separadas por un minuto virtual | 60 reintentos | Un cierre y 59 entregas reconocidas como ya resueltas |
| Republicaciones en una hora virtual | 60 | 0 |
| Turno de la revisión corregida | Avanzó | Avanzó |

El consumidor fiscal cierra el turno anterior solo cuando la lectura fuerte acredita una revisión superior válida del mismo documento, emisor y ambiente. La transacción vuelve a comprobar emisor, ambiente y revisión junto con el cierre. Una modificación concurrente impide confirmarlo. Las cabeceras ausentes, ajenas o inválidas y los mensajes adelantados conservan el reintento. La revisión independiente detectó dos casos de serie y fecha inválidas que lanzaban una excepción. Se corrigieron y pasaron las 373 pruebas dirigidas, con una de integración excluida.

En cada pasada la revisión vigente conservó la clave de acceso y el secuencial. Se firmó en local y alcanzó `AUTHORIZED` con una sola recepción SOAP simulada. Repetir la corrección con otra clave de idempotencia devolvió `202` e `Idempotent-Replay: true` sin otra recepción.

**Límite de la prueba.** Este ejercicio usa procesos y colas locales. Es independiente del ensayo físico de tablas y de la síntesis de las 18 funciones. Siguen pendientes la medición de pérdida y tiempo de recuperación de la API desplegada, el drenaje, la conciliación de efectos y el cambio y retorno del servicio en un entorno aislado autorizado.

## Pruebas y aceptación

| Verificación | Resultado |
|---|---|
| Guard, Ruff y formato | Sin hallazgos. 1.005 archivos con formato correcto en la revisión final |
| Mypy | Sin errores en 497 archivos de src y 778 del conjunto de CI |
| Paquete y síntesis | Distribución y rueda generadas. CDK con cuentas ficticias, 223 recursos en la aplicación piloto, 18 trabajadores con tabla y uno sin ella. Ocho plantillas predeterminadas sin diferencias de recursos al excluir el paquete de funciones |
| Pruebas sin integración | QA y la ejecución local del comando de CI aprobaron 1.873 pruebas cada uno. Se excluyeron 37 de integración. Las diez comprobaciones negativas iniciales fallaron antes de aplicar el cambio |
| Compatibilidad del verificador | La primera ejecución de QA detectó dos cambios en el mensaje de rechazo de un paquete de ensayo sin vinculación. Se conservó el error original. Ambas pruebas pasaron sin modificarlas. |
| Recuperación en memoria | Dos ejecuciones de 198 casos aprobados cada una. Incluyen cambio y retorno, escritor anterior, grupos y rutas. La ampliación de generación superó 165 casos específicos. El cambio inicial de C088 superó 199 casos de recuperación, entorno y preparación. Las pruebas detectaron las tres omisiones introducidas por separado en memoria, correspondientes a la generación, la tabla de aplicación y el control de origen |
| Revisión técnica | Se corrigieron los cuatro hallazgos de código. Se comprobaron las seis variantes de pausa inválida. La revisión de la ampliación fue favorable para publicar el código después de corregir los tres hallazgos de recuperación. La ampliación de C088 se revisó nuevamente tras comprobar la lectura de controles y el límite numérico de generación. El dictamen local de la ruta fue favorable después de rechazar políticas adicionales, pérdida de la condición transaccional, cambio de rol y escrituras sobre el propio control |

### P-15 en memoria

Se reutilizó la [carga local](../../tests/acceptance/multi_issuer_load.py) con un emisor, un lote de 500, reinicio al importar 250 filas y 20 ventas de caja en otra serie durante el despacho. Firma con material ficticio, SOAP local, reloj controlado y clientes de almacenamiento y credenciales en memoria. En el segundo ensayo del candidato cada operación utilizó un firmante recién inicializado. Los máximos por segundo corresponden al reloj de prueba.

| Indicador | Base | Candidato | Candidato sin reutilizar caché |
|---|---:|---:|---:|
| Documentos con identidad, firma, XML y PDF verificados | 520 | 520 | 520 |
| Ventas durante el despacho | 20 | 20 | 20 |
| p95 de admisión local de caja en ms | 0,702 | 0,587 | 1,459 |
| Consultas simuladas por servicio a STS, SSM y S3 del firmante | 1 | 1 | 520 |
| Pico observado por segundo y servicio | 1 | 1 | 2 |
| Reintentos internos de autorización | 0 | 0 | 0 |
| Reintentos internos de emisión | 500 | 500 | 500 |

El despacho registró una recepción por clave y 499 esperas de turno. Se verificaron 43.153 lecturas fuertes y 13.937 transacciones confirmadas por ejecución. El pico local se mantuvo por debajo de los presupuestos de T4.17. Queda por medir la concurrencia de funciones frías y el consumo técnico en un entorno aislado. El [modelo por mil](issue-259-volume-cost.md) conserva su alcance original.

### T5.16

| Escenarios | Evidencia del candidato y condición restante |
|---|---|
| P-01, P-04, P-06, P-07, P-08, P-13, P-14 | Regresiones locales de repetición, incertidumbre, ambiente, custodia, conflicto, correo y orden. Conservar los antecedentes de la [matriz](T5.16.md). |
| P-10 y P-11 | Comprobaciones locales. En la base desplegada, ambos enlaces pasaron de HTTP 200 a 403 tras expirar. La lectura produjo 509 documentos únicos en seis páginas y permitió continuar desde el corte. |
| P-02, P-03, P-05, P-09, P-12 | Recuperación lógica local. El corte físico doble quedó verificado con datos sintéticos. Faltan las barreras en destino, la conciliación y el retorno verificable. |
| P-15 | Volumen funcional local verificado. La prueba técnica aislada sigue abierta. Celcer queda excluido de las pruebas masivas. |

## Preguntas para el arquitecto

El [ADR 015](../architecture/decisions/production_pilot.md) recoge la custodia exclusiva de Codelabs y el contrato de generación. Quedan pendientes el ensayo integral y la exclusión de escritores. La revisión del código no autoriza la emisión.
