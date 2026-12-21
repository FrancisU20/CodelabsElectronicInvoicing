# Etapa 4 · Verificación en dev del 15 de diciembre de 2026

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

**Resultado parcial.** La cuenta de dev en us-east-1 se confirmó con STS. Se usó el worktree limpio del merge [#121](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/121) en `5f40fe6ce80a7157bc85ca9ef48418070960ccbc`, con [Quality en verde](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/49542967810). Se comprobó la ausencia del contexto y la variable de corte en la preparación y las plantillas. El PR #122 queda fuera.

La comparación por plantilla sin lookups mantuvo las dos audiencias, M2M y los recursos de estado. Se cotejaron el destino del simulador SOAP para los dos carriles y el poller, el simulador de correo, la exclusión del segundo emisor de SES y la generación 1 sin flags habilitados. Estas lecturas previas no sustituyen el preflight H10.

| Stack | Evidencia |
|---|---|
| Foundation | UPDATE_COMPLETE. Ciclo de vida y política del diario, exportaciones de staging. Se conserva esta actualización. |
| Simulators | Sin diferencias. No se desplegó. |
| Stage 2 | UPDATE_ROLLBACK_COMPLETE. La plantilla recuperada coincide con la previa. El código de la etapa 4 no quedó activo. |

## Diagnóstico

El catálogo numeraba rutas por posición. Al insertar cuatro familias delante de las acciones documentales, el ensamblado reasignó PilotRoute8–10 y trató de crear las acciones existentes como PilotRoute12–14. API Gateway rechazó las tres con CREATE_FAILED por ruta duplicada. El diff ya mostraba el cambio de identidad antes de ejecutar CloudFormation. Las siguientes comparaciones deben bloquear la actualización si una ruta existente aparece bajo otro identificador sin una migración revisada.

La regresión de [#123](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/123) falla antes del cambio en PilotRoute8. La síntesis corregida conserva las once rutas con sus permisos y agrega ocho. Pasaron 1.087 pruebas sin integración. No se reintentó el despliegue. Se requiere revisión de la corrección antes de volver a comparar y desplegar desde un SHA limpio que la incluya.

## Ejecuciones pendientes

| Orden | Prueba | Estado |
|---|---|---|
| 1 | test_dev_pilot.py y test_dev_sqs_recovery.py | Sin ejecutar tras el rollback |
| 2 | test_dev_batch_roles_can_write_the_import_intent | Pendiente de H10 y despliegue |
| 3 | test_dev_recovers_committed_batch_without_client_retry | 0 de 4. La recuperación no permite atribuir de forma determinista el escritor al reconciliador |
| 4 | test_dev_measures_mixed_series_with_attempt_evidence | Pendiente. Mide orden y evidencia, el rendimiento corresponde a P-15 |

#111 y #113 permanecen abiertos. P-15 requiere [segunda revisión de 4c](../reviews/block-4c.md#ratificación-del-arquitecto-sobre-la-contraverificación) y ventana exclusiva. #115 y #83 permanecen abiertos.

## Reintento del 15 de diciembre · 446b8d8

Se verificó la cuenta de dev por STS en us-east-1. Se usó el worktree limpio del merge de [#122](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/122), `446b8d870952042720ae18c2244a61ff2fa3facc`, con [Quality verde](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/49565392348). Frente a la revisión de producto `b242477` solo difieren los dos dictámenes de [#128](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/128). Véanse las [condiciones del despliegue](../reviews/block-4c.md#condiciones-para-reintentar-el-despliegue-de-la-etapa-4).

Foundation y Simulators sin cambios. En Stage 2 se conservaron PilotRoute0–10, las dos audiencias y M2M. PilotRoute11–18 fueron altas. Sin reemplazos de tablas, colas, buckets o funciones, sin variable de corte. La validación previa de CloudFormation rechazó el grupo de logs del importador por nombre existente. La actualización anterior lo había creado y retenido con DELETE_SKIPPED. Sin propietario activo, con siete días de retención y cero flujos, se importó con el mismo ensamblado y `--import-existing-resources`. El conjunto de cambios incluyó una importación y la retirada de la versión previa del adaptador. Se verificó igualdad de la plantilla desplegada con la sintetizada.

Se descartó una ejecución del piloto iniciada mientras la stack seguía en actualización al confundir el estado de una función con el de la stack. Después de confirmar UPDATE_COMPLETE en la stack se repitió el piloto completo. Pasaron las tres pruebas de API y las dos de SQS. Se comprobó la entrega del segundo emisor por simulador sin invocaciones al adaptador del primero.

H10 pasó antes de simular los tres roles. La prueba IAM pasó con permiso transaccional y denegación sin EnclosingOperation. P-02(b) pasó 4/4 tanto en preparación como en verificación, con ITEM#00001, importedThrough=1 e IMPORT DONE sin reenvío del cliente. Huellas respectivas de las variantes en línea y por manifiesto, primero activador y luego reconciliador en cada formato: `e9a0ed89b248`, `70ad35f2e504`, `52850349724f`, `ab8f70a3eb6d`. El escritor en la ventana del reconciliador es indeterminado porque el monitor puede adelantarse. Esta prueba no mide autorización fiscal.

### P-14 · Series mixtas

La primera verificación no pasó. Las series sintéticas elegidas para P-02 y P-14 estaban libres pero faltaba inicializarlas. Se observó SERIES_NOT_INITIALIZED y, en otra operación, FeedWriteConflict en IMPORT. Tras verificar que las reservas correspondían exclusivamente a la prueba, se inicializaron las tres series por el inicializador con corte cero. Los consumidores recuperaron el trabajo sin repetir los POST ni manipular checkpoints. Se debe inicializar antes de admitir incluso si se ha comprobado que una serie está libre.

Pasó test_dev_measures_mixed_series_with_attempt_evidence tras la recuperación. IMPORT DONE con publishCount=2, tres AUTHORIZED con huellas `faa00e146fd4`, `7e546e93828a` y `43b88a7f0a6d`. Tasas observadas de 0,343 y 0,705 por segundo para principal y control. El resultado demuestra orden y evidencia de intentos. La recuperación impide usar las tasas como referencia de rendimiento. Las doce colas quedaron vacías antes de P-15.

Con esta evidencia se cumplen los criterios de #111 y #113 del [dictamen](../reviews/block-4c.md#condiciones-para-reintentar-el-despliegue-de-la-etapa-4). El [intento de carga](T4.17.md#intento-en-dev-del-15-de-diciembre) no acredita el cierre de #115 ni de #83.

## Recuperación bajo contención

### Despliegue y alcance

El 15 de diciembre se aplicó el [dictamen sobre el diff de dev](../reviews/block-4c.md#diferencia-del-cdk-diff-antes-de-desplegar-1e21bdd) del [PR #140](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/140). STS confirmó dev antes de operar. El worktree limpio de `1e21bdd` cambia únicamente batch_importer.py, batch_source.py y row_contention.py en el producto frente a `446b8d8`. Sin código de etapa 5.

Foundation, OIDC y Simulators sin diferencias. En Stage 2 se comprobaron las 18 parejas Code.S3Key y aws:asset:path, la sustitución de la versión del adaptador y FunctionVersion de active. Sin más diferencias ni variable de corte. Se desplegó solo Stage 2 desde el ensamblado comparado. CloudFormation confirmó UPDATE_COMPLETE. El cotejo estructural de la plantilla original desplegada y la sintetizada no encontró diferencias. El alias active pasó de 9 a 10, coincidiendo con la versión del recurso de la stack.

### Importación del lote anterior

Huella `f9efe4a9a443`. Recuperación espontánea del lote admitido anteriormente. Sin repetir el POST ni alterar la tabla, las series o las colas. Ventana de observación en UTC, con lecturas fuertes y sin retrocesos. Se muestran la línea base y la primera lectura de cada valor distinto.

| Hora UTC | importedThrough |
|---|---:|
| 17:03:54 | 0 |
| 17:06:32 | 854 |
| 17:07:45 | 1.757 |
| 17:09:47 | 3.358 |
| 17:10:45 | 4.071 |
| 17:11:37 | 4.708 |
| 17:15:32 | 7.105 |
| 17:17:39 | 9.363 |
| 17:19:19 | 10.000 |

IMPORT quedó DONE con importedThrough = rowCount = 10.000 y publishCount acumulado de 27. Desde la actualización del importador hasta la lectura de las 17:20 UTC, sus logs registraron 2.599 unidades de FeedWriteConflict, 19 RETRY, un APPLIED y cero intent_consumer_failure. No se observó RowContention propagado ni PreconditionFailed en ese consumidor.

La comprobación paginada de las 17:19 UTC encontró 10.000 ITEM# consecutivos vinculados al documentId esperado. Las cuatro series tenían 2.500 registros NUMBER# cada una, todos correspondientes al documento de su posición. Se verificaron 12.908 secuencias consecutivas de feed desde la línea base. Es una comprobación de reservas e integridad del feed del emisor, no de autorización de cada documento.

### Piloto y procesamiento fiscal

Tras UPDATE_COMPLETE pasaron dos de tres pruebas de test_dev_pilot.py, el replay y la caducidad de la URL de descarga. test_dev_second_client_uses_the_core_without_codelabs_integration excedió 300 segundos de espera de AUTHORIZED y SENT. No se alcanzó la comprobación final de aislamiento del adaptador en esa prueba. La lectura posterior encontró NUMBER_CLAIMED y luego SUBMITTING. No se reenvió la factura.

En la lectura de las 17:19 UTC solo 284 filas eran terminales. Sin closedAt y con countsAreFinal falso. La DLQ del importador estaba vacía. La alarma de la DLQ de issue-bulk ya estaba activa a las 17:03:23 UTC, antes del comienzo de la actualización a las 17:05 UTC. Se observó un mensaje en esa DLQ. El procedimiento de reenvío de IMPORT no aplica a la cola fiscal.

De las 1.878 observaciones intent_processed del carril masivo en los tres minutos anteriores a las 17:20 UTC, 1.876 fueron RETRY y dos APPLIED. El número de reintentos no equivale al de documentos distintos. SeriesTurns._wait difiere los turnos posteriores al actual y OutboxPublisher._defer_effect vuelve a publicarlos. Estos datos requieren revisar la contención y el tiempo de espera del carril antes de repetir la carga.

### Diagnóstico posterior y condiciones pendientes

A las 17:24 UTC, la factura del piloto ya estaba AUTHORIZED. Una verificación de lectura sobre el mismo documento confirmó SENT, proveedor simulado, adjunto PDF y selección base. La consulta de Invocations de active entre las 17:10 y las 17:24 UTC no devolvió muestras. El resultado del piloto sigue siendo 2/3 por el plazo excedido.

El checkpoint siguió en 10.000 y la consulta de las 17:24 UTC devolvió 286 filas AUTHORIZED. No se acreditó el cierre fiscal. Durante los primeros 19 periodos de un minuto, las métricas de la cola issue-bulk sumaron 25.799 envíos, 11.670 recepciones y 7.036 eliminaciones. La edad máxima observada fue de 1.020 segundos. Son operaciones de SQS, no documentos. El crecimiento y los RETRY son compatibles con republicaciones mientras se espera el turno de serie. Falta aislar el peso de los retrasos de turno, la contención de las transacciones y las republicaciones por vencimiento.

El reconciliador registró 1.515 Throttles, dos AsyncEventsDropped y cero Errors en 17 periodos de un minuto. En la lectura de las 17:23 UTC se observaron tres mensajes en su DLQ y uno en la DLQ de issue-bulk. Ambas alarmas estaban activas a las 17:24 UTC. No se inspeccionaron sobres de las colas ni se atribuyó causalidad individual a los mensajes. Las consultas de logs de los cinco consumidores hasta las 17:23 UTC no mostraron intent_consumer_failure con error_type. No se ejecutó ningún move task.

La recuperación del importador está acreditada. El drenaje operativo permanece abierto. Faltan el estado terminal de todas las filas, closedAt, countsAreFinal, el cotejo al cierre de las series y el feed, las doce colas vacías y las alarmas de DLQ en OK. El lote sigue bajo procesamiento automático. No se activó el corte de prueba ni se envió otra carga. Esta evidencia pertenece a la recuperación y no constituye una repetición de P-15.

## Drenaje del lote anterior

### Intento detenido en Foundation · 16 de diciembre de 2026 UTC

**Recuperación incompleta.** La ventana se autorizó el 15 de diciembre de 2026, hora de Ecuador. STS confirmó el perfil `codelabs-invoicing-dev` en `us-east-1`. Se utilizó un worktree limpio en HEAD separado en `4f88466`. Las cuatro plantillas desplegadas coincidían en todos sus recursos con la síntesis de `1e21bdd`. El candidato se sintetizó sin contexto de corte y sin búsquedas. El `aws:asset:path` previsto para `issue-bulk` fue `../asset.c55f6d3a693e0dbbe69d12dace276cba5c254616201db034412f2ccccae223e4`. No llegó a desplegarse en Stage 2.

### Fotografía previa · 03:40 UTC

Huellas SHA-256 truncadas a 12 caracteres. Lote `f9efe4a9a443`, huella de admissionKey `9027dd6147dd`. Cabecera con 10.000 de 10.000 filas importadas, sin closedAt y con countsAreFinal falso. HeadObject confirmó anchor.json (versión con huella `ad34af2878d2`) y decision.json (`901d548b6903`), sin fecha de retención en la respuesta. ListObjectVersions contó cero versiones con más de 96 días en admissions/. No se leyeron contenidos.

| Estado | Filas | Documentos |
| --- | ---: | ---: |
| AUTHORIZED | 288 | 288 |
| ORDER_HOLD | 9.706 | 9.706 |
| ACCEPTED | 3 | 3 |
| SIGNED | 2 | 2 |
| NUMBER_CLAIMED | 1 | 1 |

Lecturas fuertes, sin discrepancias entre fila y documento. 9.716 intenciones INVOICE en PUBLISHED. Feed con lastSeq 21.719. Las cuatro series tenían 2.500 documentos cada una, sin congelación ni openGap ni gapDocumentId. En orden de primera aparición, las parejas nextToDispatch y turnVersion fueron (70, 139), (74, 146), (74, 147) y (74, 147). Había intento en vuelo en la primera, tercera y cuarta serie.

| Consumidor SQS | Huella del UUID | Estado |
| --- | --- | --- |
| issue-bulk | 193a9e7bec65 | Disabled, concurrencia máxima 2 |
| issue-interactive | bc163a4431a7 | Enabled |
| authorization-poller | ce68d00afa23 | Enabled |
| delivery-worker | 48b7381f00ca | Enabled |
| batch-importer | 47c2da46e2c7 | Enabled |

ReconcileDue deshabilitada. Control de correo OPEN. De las 50 alarmas métricas observadas, 48 en OK y dos en ALARM, las de ambas DLQ con mensajes.

| Cola | Visibles | En vuelo | Retrasados | Última edad disponible en segundos |
| --- | ---: | ---: | ---: | ---: |
| issue-bulk | 42.626 | 0 | 0 | 37.428 |
| issue-bulk-dlq | 1 | 0 | 0 | 38.327 |
| reconciler-dlq | 30 | 0 | 0 | 37.137 |
| issue-interactive, authorization-poller, batch-importer y delivery-worker, cada una | 0 | 0 | 0 | 0 |
| DLQ de esas cuatro colas y outbox-dlq, cada una | 0 | 0 | 0 | Sin muestra en 10 minutos |

La intención de issue-bulk-dlq con huella `35f6ff5ac0fa` corresponde al lote. En reconciler-dlq, huella conjunta de los identificadores sanitizados ordenados `8469374c2a04`, 24 eventos tenían cursor nulo y seis conservaban posiciones DOC/INTENT del paginador anterior. Cinco correspondían a WATCH (particiones 0, 1, 7 y dos en 8) y uno a WORK (10). Se validó el formato con ReconcileCursor. La lectura de sobres alteró temporalmente la visibilidad. No se recondujo, borró ni purgó ningún mensaje. Antes de conciliar esos eventos sigue siendo necesario acreditar una pasada completa de las 32 posiciones sin cursor.

### Comparación y detención

El diff de plantilla mostró en Foundation la política administrada sin vincular RestoreInventoryAccess, ciclo de 400 días de restores/ y denegación de bypass en admissions/ del Journal. Sin cambios de cifrado ni de configuración de Object Lock. Stage 2 incluía el barrido diario con sus recursos y alarma de throttling, SourcePayloadUnavailable, BulkPressure, ReconcileRecordFailure, los permisos previstos de api y reconciler, los 18 paquetes existentes con el inventario privado y la versión y alias del adaptador. Sin AdmissionSweepFailure ni AdmissionSweepErrors. Simuladores y OIDC sin diferencias. Evidence quedó fuera del despliegue.

A las 03:44:28 UTC, RestoreInventoryAccess falló con HTTP 403 AccessDenied en iam:CreatePolicy. CloudFormation canceló la actualización de JournalPolicy e inició la reversión. La simulación de permisos de solo lectura sobre el recurso fallido indicó implicitDeny para creación, consulta, versiones, etiquetado y eliminación. El alcance de identidades de infra/bootstrap_policy.py no incluye esa política administrada. Se requiere revisar el permiso mínimo del rol de ejecución y su reversión antes de un nuevo intento. No se modificaron permisos manualmente ni se reintentó.

A las 03:47:16 UTC Foundation terminó en UPDATE_ROLLBACK_COMPLETE. Tras la reversión, los recursos de las cuatro plantillas coincidieron de nuevo con la síntesis de 1e21bdd. Los UUID y estados de los mappings se conservaron, ReconcileDue siguió deshabilitada y las alarmas mantuvieron sus estados. Las versiones del anchor y de la decisión seguían siendo las mismas. Tras vencer la visibilidad de las lecturas, las colas afectadas mantenían 42.626, 1 y 30 mensajes visibles respectivamente, sin mensajes en vuelo ni retrasados.

No se desplegó Stage 2 ni se reanudó el consumo masivo. Quedan pendientes el drenaje y la conciliación por clave, serie, feed e intención, el cierre y la verificación de retención hasta closedAt más 90 días, las DLQ, las alarmas, el consumo y la primera ejecución del barrido en las 24 horas siguientes a su despliegue. No se inició el segundo despliegue, la escalera ni P-15. Esta evidencia documenta el bloqueo y no acredita capacidad ni retención efectiva.

### Reintento de recuperación · 16 de diciembre de 2026 UTC

Autorización del 15 de diciembre, hora de Ecuador. STS confirmó el perfil de dev. Se mantuvo el worktree limpio y separado en `4f88466`. El diff de las cuatro stacks coincidió byte a byte con el del intento anterior. Se reutilizó el mismo ensamblado, sin variable de corte, sin los cambios de #182 y #183. Las huellas de las versiones del anchor y la decisión coincidieron con las iniciales. Cero versiones de admissions/ con más de 96 días. Correo OPEN.

Se agregó al rol de ejecución de CloudFormation de dev la política en línea `InvoicingDevFoundationRestoreInventoryLifecycle`, limitada al nombre físico generado de RestoreInventoryAccess de Foundation, con el sufijo variable de doce caracteres. Incluye creación, consulta, eliminación, gestión de versiones y etiquetas. La simulación del rol permitió las diez acciones sobre ese patrón y las denegó sobre el recurso de control. AttachRolePolicy quedó denegada en ambos. Se verificó que la política de inventario creada no tiene adjuntos. El ajuste se hizo en el rol de dev y no está incorporado en el generador local de bootstrap.

Se repitieron las lecturas fuertes antes del reintento. Coincidieron las 10.000 filas, los estados de sus documentos, el feed, las cuatro series y las 9.716 intenciones INVOICE en PUBLISHED. Las 288 claves autorizadas tenían una recepción cada una. Las profundidades, los estados de los mappings y las alarmas coincidían con la fotografía anterior. Edades en segundos de la cola masiva y las DLQ masiva y del reconciliador, respectivamente, 38.148, 39.051 y 37.856. Cero en las otras nueve colas.

Foundation y Stage 2 terminaron en UPDATE_COMPLETE en ese orden. Sus recursos de plantilla coincidieron con los sintetizados. Los mappings conservaron sus UUID y estados. ReconcileDue permaneció deshabilitada. A las 03:58:16 UTC se solicitó habilitar únicamente issue-bulk con concurrencia máxima 2. BulkPressure ya estaba en ALARM desde las 03:56:47 UTC.

### Detención por presión sostenida

Muestras en UTC. Profundidades aproximadas de issue-bulk en orden visible, en vuelo y retrasada. Los pares de las cuatro series representan nextToDispatch y turnVersion.

| Hora | Cola | Series | lastSeq | AUTHORIZED |
| --- | --- | --- | ---: | ---: |
| 03:58:12 | 42.626 / 0 / 0 | 70/139, 74/146, 74/147, 74/147 | 21.719 | 288 |
| 04:03:16 | 39.912 / 23 / 2 | 86/170, 77/153, 74/147, 74/147 | 21.834 | 307 |
| 04:08:16 | 36.472 / 42 / 1 | 124/247, 77/153, 74/147, 77/152 | 22.075 | 345 |
| 04:11:44 | 34.518 / 41 / 1 | 132/263, 92/183, 74/147, 85/169 | 22.264 | 375 |

A las 04:11:48 UTC BulkPressure superó 15 minutos continuos en ALARM. Se solicitó la pausa inmediata y se confirmó issue-bulk Disabled y ReconcileDue DISABLED. La cola no llegó al umbral para habilitar la regla. En infra/stage2_queues.py la profundidad máxima superior a 20.000 basta por sí sola para activar la alarma aunque haya progreso. La reducción de mensajes no alcanzó ese límite. No se modificó la alarma ni se reinició su ventana.

CloudWatch, consulta a las 04:12:58 UTC con inicio a las 03:58:16 y periodos de un minuto. Valores disponibles, sujetos a retraso de publicación y redondeo temporal de la consulta.

- Cola masiva con 306 enviados, 8.739 recibidos y 8.659 eliminados. Lambda issue-bulk con 8.739 invocaciones, 799.694 ms de duración acumulada, cero Errors y un Throttle.
- Tabla de dev con 84.158 unidades de lectura y 113.592 de escritura. Incluye observación y actividad concurrente. No es coste exclusivo del lote.
- BulkFiscalProgress 91, FeedWriteConflict 16, sin fallos observados de IntentConsumerFailure ni ReconcileRecordFailure.
- Se observaron en ALARM BulkPressure, FeedWriteConflict, SoapLimiterSaturated, issue-bulk por throttling y las dos alarmas previas de DLQ. No se cumple require_alarms_ok.
- Tras la pausa, 34.222 visibles, 28 en vuelo y 2 retrasados en issue-bulk, cuatro en vuelo en authorization-poller. Las DLQ de issue-bulk y reconciler conservaban 1 y 30 visibles, sin nuevos mensajes observados. Las otras ocho colas estaban vacías. No se movieron ni eliminaron mensajes de DLQ.

Dos comprobaciones posteriores a la pausa encontraron 10.000 filas y documentos correspondientes, sin discrepancias de estado, sin cambios de secuencial ni sustitución de claves existentes. De las 380 claves recibidas por el simulador, todas con una única recepción, 375 estaban AUTHORIZED, cuatro AUTH_PENDING y una SUBMITTING. Esta última requiere conciliación de su resultado antes de considerar cualquier retransmisión. Las demás filas eran 9.616 ORDER_HOLD, tres NUMBER_CLAIMED y una ACCEPTED. Se observaron 1.820 intenciones INVOICE en PUBLISHED y cuatro series con intento en vuelo. La tercera serie conservó el cursor inicial. El avance de lastSeq no acredita por sí solo la continuidad del feed.

**Recuperación pendiente.** No hay closedAt. Las versiones del anchor y la decisión se conservan, pero falta probar su retención hasta 90 días después del cierre. La regla diaria del barrido quedó habilitada sin invocación observada al corte. Su primera ejecución y el resto de los criterios operativos siguen pendientes. Antes de otra ventana se requiere una estrategia de drenaje compatible con la parada de 15 minutos de [4d](../reviews/block-4d.md#condiciones-exactas-para-recuperar-el-incidente-de-dev). No se ejecutó el despliegue de guardas, la escalera ni P-15.

## Ventana excepcional de drenaje

16 de diciembre de 2026, horas UTC. [Procedimiento de recuperación, §§5–7 y 11](../reviews/stage-4-dev-recovery.md#11-procedimiento-de-recuperación). Se verificaron identidad de dev por STS y árbol limpio en `4f88466`. Sin despliegue. Se mantuvieron la alarma BulkPressure y sus acciones.

### Fotografía previa

A las 04:33:54, los cinco mappings y ReconcileDue conservaban la configuración del corte anterior. Los doce destinos dieron nueve colas vacías, issue-bulk con 34.252 visibles, su DLQ con uno y reconciler-dlq con 30. Ninguna en vuelo ni retrasada. Edades máximas observadas de 40.162, 41.570 y 40.375 s respectivamente. Alarmas en OK 51, en ALARM tres (BulkPressure y las dos DLQ). Feed en 22.268. Intenciones PUBLISHED de INVOICE 1.820 y de DELIVERY_AUTHORIZED dos.

La comprobación fuerte de 10.000 filas y sus documentos dio 379 AUTHORIZED, 9.616 ORDER_HOLD, tres NUMBER_CLAIMED, uno SUBMITTING y uno ACCEPTED. Se verificaron 380 recepciones sin duplicados. En las cuatro series había turno en vuelo.

| Serie | Posición | Cursor / versión | Huella del documento | Estado | Intenciones PUBLISHED |
|---|---:|---|---|---|---|
| 1 | 525 | 132 / 263 | 588d4abb534c | NUMBER_CLAIMED | b8bcdc6b03d0 |
| 2 | 366 | 92 / 183 | 650de3882582 | SUBMITTING | 44c774a3206f |
| 3 | 295 | 74 / 147 | 6f8b98cff4e4 | NUMBER_CLAIMED | a2fe80dc7fce y fe586386d2ca |
| 4 | 340 | 85 / 169 | 005ddf7c7e7b | NUMBER_CLAIMED | 13019761f2b2 |

Las tres cabezas NUMBER_CLAIMED carecían de intento actual, fase y lease. En la segunda serie, intento 92d8e4d3e539 en SENDING, lease vencido a las 04:11:38.293. HeadObject confirmó solicitud y resultado. Había una recepción. La intención 35f6ff5ac0fa de la DLQ masiva estaba DONE y fuera de las cuatro cabezas. No procedía moverla. Sin retransmisión manual.

### Muestreo y detención

T0 a las 04:50 UTC. Se solicitó habilitar issue-bulk a las 04:50:07 con concurrencia máxima y reservada de dos. ReconcileDue permaneció deshabilitada. No se alcanzaron diez minutos bajo 100 ni una hora de operación. La primera captura de cinco minutos se tomó a las 04:55:53 por una diferencia entre el reloj monotónico y UTC del programador local. Se corrigió la programación local y se consultaron nuevamente los intervalos de cinco minutos con GetMetricData a las 05:12:05. La última fila de métricas es parcial e incluye actividad en vuelo tras pedir la pausa.

V/F/R son mensajes visibles, en vuelo y retrasados. Cada serie muestra cursor y versión. Todas tenían turno en vuelo salvo la cuarta a las 05:00. Las DLQ conservaron uno y 30 mensajes, sin nuevas entradas observadas.

| UTC | V/F/R | Serie 1 | Serie 2 | Serie 3 | Serie 4 | lastSeq | AUTHORIZED | BulkPressure |
|---|---|---|---|---|---|---:|---:|---|
| 04:50:06 | 34252/0/0 | 132/263 | 92/183 | 74/147 | 85/169 | 22268 | 379 | ALARM |
| 04:55:53 | 26702/18/4 | 134/267 | 94/187 | 74/147 | 85/169 | 22297 | 383 | ALARM |
| 05:00:02 | 17277/7/1 | 145/289 | 94/187 | 74/147 | 97/192 | 22430 | 406 | ALARM |
| 05:05:02 | 9034/7/0 | 147/293 | 94/187 | 83/165 | 122/243 | 22646 | 439 | ALARM |
| 05:10:02 | 597/9/0 | 147/293 | 94/187 | 104/207 | 122/243 | 22775 | 463 | OK |
| 05:12:08 | 0/6/1 | 153/305 | 94/187 | 104/207 | 123/245 | 22819 | 470 | OK |

| Inicio UTC | Sent | Deleted | Received | BulkFiscalProgress | Profundidad / amplificación / estancamiento | FeedWriteConflict | Throttles / invocaciones masivas |
|---|---:|---:|---:|---:|---|---:|---|
| 04:50 | 76 | 7406 | 7425 | 4 | 1/0/0 | 3 | 5/7422 |
| 04:55 | 79 | 9695 | 9701 | 23 | 1/0/0 | 2 | 23/9697 |
| 05:00 | 120 | 8362 | 8369 | 35 | 0/0/0 | 5 | 25/8365 |
| 05:05 | 65 | 9089 | 9095 | 22 | 0/0/0 | 5 | 33/9090 |
| 05:10 | 29 | 61 | 61 | 7 | 0/0/0 | 2 | 0/62 |

Las cláusulas se evaluaron por separado con las expresiones desplegadas. En las cuatro capturas de cinco minutos también estaban en ALARM FeedWriteConflict, SoapLimiterSaturated y la alarma de throttles de issue-bulk, además de las dos de DLQ. Las restantes se mantuvieron en OK. En las ventanas completas de 15 minutos los conflictos fueron 10/378 y 12/478 eventos, y los throttles quedaron por debajo del 1 %. Sin Errors de issue-bulk ni incrementos observados de IntentConsumerFailure, ReconcileRecordFailure, UNCERTAIN o ReconcileOverdue. El reconciliador no tuvo invocaciones, errores, throttles ni AsyncEventsDropped. Esto no acredita los 30 minutos de funcionamiento requeridos.

La cabeza original de la serie 2 pasó a AUTHORIZED con una recepción, conservando clave y secuencial. El cursor alcanzó 94 antes de las 04:50:40. **Parada por §11.5 a las 05:10:42** tras comprobar de nuevo el turno 94, sin avance por más de 20 minutos, SUBMITTING con la fila siguiente en ORDER_HOLD. No aplicaba la excepción de RECONCILING. Se verificaron issue-bulk Disabled y ReconcileDue DISABLED a las 05:10:57. No se reactivaron.

La nueva cabeza efc26f7aee3a (posición 374) tenía intento 6b08d365d7ab en WAITING_SLOT sin lease de envío, solicitud presente, sin resultado y cero recepciones. Intención ede7df5482cc PUBLISHED con publishCount 17 y dueAt 04:57:23.592. Esto identifica la espera, sin demostrar por qué no progresó. La serie 4 también quedó en WAITING_SLOT. La primera tenía solicitud, resultado y una recepción en SENDING. La tercera estaba en NUMBER_CLAIMED sin recepción. No se modificaron documentos, series, feed ni intenciones a mano.

### Integridad, costo y pendientes

- Lecturas fuertes al terminar, antes del primer control horario. Coinciden posición y estado de 10.000 filas con sus documentos. Se conservaron secuenciales y claves ya presentes. Cuatro series de 2.500 documentos, aún en vuelo. Se contaron 471 recepciones únicas sin duplicados, incluidas las de las 470 autorizaciones. Feed contiguo de 21.719 a 22.819 inclusive, 1.101 eventos y cuatro ORDER_HOLD distintos.
- Lote abierto, sin closedAt ni prueba de countsAreFinal. Quedan 9.526 ORDER_HOLD, tres SUBMITTING y uno NUMBER_CLAIMED. Pendientes los códigos fiscales finales y el cierre de las series sin huecos. Entre las intenciones de documentos quedan cinco INVOICE y dos DELIVERY_AUTHORIZED en PUBLISHED, ninguna PENDING o CLAIMED.
- No se acreditan tres lecturas vacías de las doce colas, todas las alarmas en OK ni las 32 posiciones WORK/WATCH. Sin movimiento, borrado ni purga de DLQ.
- No se puede comprobar GetObjectRetention de las mismas versiones de anchor y decisión hasta closedAt más 90 días sin cierre. Desde las 03:55 hasta las 05:12 UTC no se observaron invocaciones del barrido. Pendientes su primera ejecución, errores, duración y recuento de objetos de más de 96 días.
- [Modelo H7](../../tests/integration/load_cost.py). Al corte de métricas se observaron 100.660 unidades de lectura y 41.056 de escritura en la tabla en esta ventana. Al sumar las 84.158 y 113.592 previas se obtienen 184.818 y 154.648, por debajo de tres millones cada una. En issue-bulk se observaron 34.636 invocaciones y 683,19 s acumulados. Son consumos parciales. LoadCost.per_thousand rechaza una carga sin terminar. Faltan cierre, partidas completas y base ociosa comparable para expresar el costo por mil.
- Recuperación parcial. Se solicita revisar la inmovilidad del turno 94 y su interacción con el momento de habilitar ReconcileDue antes de otra ventana. Sin despliegue de guardas, escalera ni P-15.

## Traza del turno 94

16 de diciembre de 2026, UTC. [Tercera revisión, §3](../reviews/stage-4-dev-recovery.md#3-corrección-de-producto-o-de-procedimiento). Consulta de solo lectura tras verificar STS en dev. Código de referencia `4f88466`. Sin reanudación, redrive ni despliegue.

### Lecturas fuertes

GetItem de los contadores, números y cabeceras y Query consistente de INTENT#. Serie 2, turno 94, documento efc26f7aee3a. Serie 4, turno 123, documento fcc0f32f9002. Ambos en SUBMITTING, revisión 1. Las horas se derivan de milisegundos de época. Un guion indica atributo ausente.

| Turno | Intención | Operación | state | version | publishing | dueAt | resumeAt | missedDeliveries | publishCount | revision |
|---:|---|---|---|---:|---|---|---|---:|---:|---:|
| 94 | 3164df293050 | INVOICE | DONE | 24 | - | - | - | - | 9 | 1 |
| 94 | aa3ff6f5f112 | INVOICE | DONE | 3 | - | - | - | - | 1 | 1 |
| 94 | 6d441de4dfa1 | INVOICE | DONE | 3 | - | - | - | - | 1 | 1 |
| 94 | df26cfcb66e2 | DELIVERY_INITIAL | DONE | 3 | - | - | - | - | 1 | 1 |
| 94 | ede7df5482cc | INVOICE | PUBLISHED | 50 | - | 04:57:23.592 | 04:51:22.904 | 0 | 17 | 1 |
| 123 | 20e31e4fbe41 | INVOICE | DONE | 18 | - | - | - | - | 7 | 1 |
| 123 | dfdee8efc6c2 | INVOICE | DONE | 3 | - | - | - | - | 1 | 1 |
| 123 | 73a32b80785b | INVOICE | DONE | 3 | - | - | - | - | 1 | 1 |
| 123 | ddcb3ce18e61 | DELIVERY_INITIAL | DONE | 3 | - | - | - | - | 1 | 1 |
| 123 | 18e9a332e563 | INVOICE | PUBLISHED | 20 | - | 05:17:16.664 | 05:11:16.449 | 0 | 7 | 1 |

### Correlación de invocaciones

CloudWatch Logs Insights en issue-bulk y outbox-publisher de 04:45 a 05:15. Se buscaron las diez huellas. Las 33 coincidencias de intent_processed pertenecen a issue-bulk. Los registros JSON de aplicación carecían de @requestId. Se recuperó cada par START/END del mismo flujo con GetLogEvents y se verificaron en Insights las 33 invocaciones por @requestId con START, END y REPORT. Se cruzaron los dispatch_deferred por flujo, intervalo y traza. No hubo intent_consumer_failure en los dos grupos. De 62 diferimientos en el intervalo, 22 corresponden a estas invocaciones. Se muestran huellas SHA-256 truncadas a 12 caracteres. Un guion indica campo o evento ausente.

| UTC | intentIdHash | Petición | Mensaje | result | ApproximateReceiveCount | visibilityDelayS | reason | delayMs |
|---|---|---|---|---|---:|---:|---|---:|
| 04:50:32.096 | 20e31e4fbe41 | 2285a8c2f3a3 | bfba9fe775aa | APPLIED | 1 | - | - | - |
| 04:50:33.350 | aa3ff6f5f112 | 289aa972ae24 | bf473ec30b88 | APPLIED | 1 | - | - | - |
| 04:50:35.127 | 6d441de4dfa1 | 6f9549ebef53 | 039a3f2fbc12 | APPLIED | 1 | - | - | - |
| 04:50:37.972 | ede7df5482cc | d25612acae51 | 67fa109c08ed | RETRY | 1 | - | slot | 1167 |
| 04:50:40.474 | ede7df5482cc | e25467a0a43e | b7268368ba4c | RETRY | 1 | - | slot | 1077 |
| 04:50:43.331 | ede7df5482cc | de6e17c581cc | 4a221da5e7f1 | RETRY | 1 | - | slot | 1896 |
| 04:50:45.576 | ede7df5482cc | 6e2fd7c8138a | 43dae12d191a | RETRY | 1 | - | slot | 1122 |
| 04:50:47.920 | ede7df5482cc | d7a2d3eb4456 | 91fc8953a74e | RETRY | 1 | - | slot | 1560 |
| 04:50:50.286 | ede7df5482cc | f140c024b9e8 | 5ed28d82d8aa | RETRY | 1 | - | slot | 1722 |
| 04:50:53.240 | ede7df5482cc | b08387622d3d | e8e65d39d4e9 | RETRY | 1 | - | slot | 1709 |
| 04:50:56.258 | ede7df5482cc | 16f866395d4f | 329c0175a7e8 | RETRY | 1 | - | slot | 1624 |
| 04:50:58.579 | ede7df5482cc | f85cefb72467 | a79e5dac68c2 | RETRY | 1 | - | slot | 1620 |
| 04:51:01.041 | ede7df5482cc | 9d682dd5f48e | e1672b5878af | RETRY | 1 | - | slot | 1462 |
| 04:51:04.939 | ede7df5482cc | 00702e4781de | 79322081f5db | RETRY | 1 | - | slot | 1983 |
| 04:51:07.277 | ede7df5482cc | aa53f352863b | d0859c292bd2 | RETRY | 1 | - | slot | 1728 |
| 04:51:09.517 | ede7df5482cc | edada566f3e2 | 50dabb5d5aa0 | RETRY | 1 | - | slot | 1848 |
| 04:51:12.852 | ede7df5482cc | 5da837ec8104 | ff2a8b607480 | RETRY | 1 | - | slot | 1645 |
| 04:51:16.855 | ede7df5482cc | 75a915ff22e3 | e3d215883392 | RETRY | 1 | - | slot | 1324 |
| 04:51:21.615 | ede7df5482cc | 92dd72a54ced | fed6185d264a | RETRY | 1 | - | slot | 1355 |
| 04:53:12.645 | 3164df293050 | 7df642aa1b51 | 00b0a73fd5c5 | ALREADY_DONE | 1 | - | - | - |
| 04:56:55.405 | 20e31e4fbe41 | e67131aae3dd | e34203b5b5ea | ALREADY_DONE | 1 | - | - | - |
| 04:59:36.225 | 3164df293050 | b00e793f046c | 970645ed445a | ALREADY_DONE | 1 | - | - | - |
| 05:02:42.810 | 20e31e4fbe41 | 0686a14f5786 | 9510d1563b5e | ALREADY_DONE | 1 | - | - | - |
| 05:06:05.191 | 3164df293050 | b5955a29a0db | 4385413fb664 | ALREADY_DONE | 1 | - | - | - |
| 05:08:31.011 | 20e31e4fbe41 | 909347bd2c8f | fdbac78e3414 | ALREADY_DONE | 1 | - | - | - |
| 05:11:02.657 | dfdee8efc6c2 | 2978fb3d8277 | c106b1fef81b | APPLIED | 1 | - | - | - |
| 05:11:03.206 | 73a32b80785b | 62ae741f6fa2 | f7613b2b5002 | APPLIED | 1 | - | - | - |
| 05:11:03.662 | 18e9a332e563 | c34ad61accdc | 3488661b9250 | RETRY | 1 | - | slot | 1962 |
| 05:11:05.874 | 18e9a332e563 | 974a064ecf9d | 4c83a5747df9 | RETRY | 1 | - | slot | 1935 |
| 05:11:08.105 | 18e9a332e563 | dad52e4760ec | d4ffaed4ba5d | RETRY | 1 | - | slot | 1888 |
| 05:11:10.315 | 18e9a332e563 | 7b050555a96a | 05e6aa9674ac | RETRY | 1 | - | slot | 1772 |
| 05:11:12.511 | 18e9a332e563 | 0a127bba7260 | 1a732018d8f3 | RETRY | 1 | - | slot | 1172 |
| 05:11:14.687 | 18e9a332e563 | bd4a6bcc7cae | 106c4a640d12 | RETRY | 1 | - | slot | 1826 |

### Clasificación de los dos finales

- **Serie 2, turno 94, (d) en la ventana observada.** Para ede7df5482cc se registraron 16 RETRY por slot. El último fue a las 04:51:21.615 con 1.355 ms. La versión 50 conserva la publicación confirmada sin publishing, con resumeAt 04:51:22.904 y dueAt 04:57:23.592. No consta otra recepción del consumidor hasta las 05:15, incluso tras vencer dueAt. ReconcileDue estaba deshabilitada.
- **Serie 4, turno 123, (d) en la ventana observada.** Para 18e9a332e563 hubo seis RETRY por slot. El último fue a las 05:11:14.687 con 1.826 ms. La versión 20 conserva resumeAt 05:11:16.449 y dueAt 05:17:16.664. El intervalo termina antes del vencimiento. Ocho registros de esta serie tienen hora posterior a la confirmación de la pausa de las 05:10:57. Se conserva esa diferencia entre fuentes. No se puede atribuir a una reactivación ni afirmar pérdida del mensaje.

En [OutboxPublisher](../../src/invoicing/application/outbox/outbox_publisher.py), _finalize_publication incrementa publishCount, quita publishing y fija el plazo tras publicar. Con missedDeliveries en cero, los plazos observados corresponden a la demora más 360 s. Ambas cadenas terminan con publicación confirmada y sin otro intent_processed observado. La clasificación (d) describe ese límite de observación. Los registros no prueban que SQS nunca entregara el mensaje ni identifican su ubicación. El contador es acumulado. [El consumidor](../../src/invoicing/composition/intent_batch.py) puede confirmar RETRY al cambiar la versión, pero el log no indica el acuse. No se observó IGNORED ni quedó un lease de publicación abierto.

Las dos cabezas tienen una intención recuperable con dueAt, de la misma revisión que su documento. A las 05:44 se observaron siete mensajes visibles en issue-bulk, uno en su DLQ y 30 en la del reconciliador. Sin mensajes en vuelo ni retrasados. Mapping y regla deshabilitados. Persisten 470 AUTHORIZED, 9.526 ORDER_HOLD, tres SUBMITTING y un NUMBER_CLAIMED. Feed 22.819. La traza permite preparar la ventana del §4 con autorización y SSO renovada. El cierre del lote sigue pendiente.

## Cierre del lote

### Ventana del 16 de diciembre de 2026 · pausa antes de habilitar el consumidor

**Cierre pendiente.** Se aplicó [la tercera revisión, §4](../reviews/stage-4-dev-recovery.md#4-condiciones-de-la-siguiente-ventana) sobre el código desplegado `4f88466`. Horas UTC. STS confirmó dev. Sin despliegue, retransmisión manual ni cambios en datos, perfiles o permisos.

A las 05:51:48, ReconcileDue y el mapping de issue-bulk estaban deshabilitados. Los otros cuatro mappings estaban habilitados. De las 12 colas, nueve estaban vacías. Había siete mensajes visibles en issue-bulk, uno en su DLQ y 30 en la del reconciliador, sin mensajes en vuelo ni retrasados. La previsión de cero visibles difería de la fotografía. Los siete ya estaban visibles en la traza de §3. En DynamoDB constaban cinco INVOICE y dos DELIVERY_AUTHORIZED en PUBLISHED. La igualdad de cantidades no demuestra correspondencia individual. BulkPressure y las alarmas de las dos DLQ estaban en ALARM. Se repitieron los controles antes del inicio.

Lecturas fuertes de las cabezas. Las horas de dueAt corresponden a la intención INVOICE viva. Las demás intenciones de cada cabeza estaban DONE y sin dueAt. La serie 3 carecía de intento en curso.

| Serie y turno | Documento | Intento y fase | INVOICE viva | dueAt previo | publishCount antes → después |
|---|---|---|---|---|---|
| 1 · 153 | f898f295b9dc | 67a83587fcfc SENDING | 4503bfb78fe3 | 05:16:35.792 | 1 → 2 |
| 2 · 94 | efc26f7aee3a | 6b08d365d7ab WAITING_SLOT | ede7df5482cc | 04:57:23.592 | 17 → 18 |
| 3 · 104 | a4e474aff6b9 | NUMBER_CLAIMED | e1551282f22e | 05:15:12.451 | 1 → 2 |
| 4 · 123 | fcc0f32f9002 | a7c348d332de WAITING_SLOT | 18e9a332e563 | 05:17:16.664 | 7 → 8 |

A las 06:10:00 se habilitó únicamente ReconcileDue. A las 06:11:05 el control detectó 15 Throttles con 11 invocaciones visibles y ordenó la pausa. A las 06:11:17 se verificaron la regla DISABLED y el mapping Disabled. Nunca se habilitó issue-bulk. No se cumplieron dos pasadas limpias.

Los datos consolidados del minuto 06:10 sustituyen a la muestra temprana. CloudWatch registró 33 invocaciones, 40 Throttles, 33 eventos asíncronos recibidos, cero Errors, cero AsyncEventsDropped y ninguna muestra de ReconcileRecordFailure. Los 40 throttles cuentan intentos de ejecución, no documentos perdidos. Logs Insights devolvió 33 REPORT entre 06:10:43.579 y 06:10:45.891. La duración máxima fue 3.899,75 ms.

El [handler](../../src/invoicing/composition/reconcile.py) programa dos invocaciones asíncronas por cada uno de los 16 shards sobre la misma función. El máximo concurrente observado fue cuatro, igual a la reserva consultada y [configurada](../../infra/stage2_functions.py). El máximo regional de la cuenta fue seis frente a un límite de 1.000. La evidencia apunta a saturación de la reserva durante la ráfaga. Las 12 posiciones persistidas estaban en versión 2 y sin cursor ni lease activo. [ReconciliationWindow](../../src/invoicing/application/reconciliation_window.py) puede retornar sin persistir posiciones vacías. No se usa ese recuento como prueba de dos pasadas completas.

Las cuatro cabezas registraron missedDeliveries igual a uno. Una quinta intención INVOICE, b786876aa838, corresponde a un documento ya AUTHORIZED y también sigue PUBLISHED con missedDeliveries igual a uno. Los cinco dueAt quedaron entre 06:22:43.724 y 06:22:45.338. La cola masiva pasó de siete a doce visibles y las dos DELIVERY_AUTHORIZED pasaron a DONE. Las DLQ conservaron sus profundidades. No se movieron ni eliminaron mensajes.

La verificación posterior confirmó 10.000 filas y sus documentos con las mismas posiciones, claves existentes y secuenciales. Siguen 470 AUTHORIZED, 9.526 ORDER_HOLD, tres SUBMITTING y un NUMBER_CLAIMED. Se observaron 471 recepciones únicas sin duplicados. lastSeq permaneció en 22.819 y las series en 153, 94, 104 y 123. Cinco republicaciones observadas, cero nuevas recepciones. La tasa por recepción y los intervalos medios por serie son indeterminados. La ventana duró 65 segundos, insuficientes para evaluar el umbral de 60 minutos de A4.

Quedan pendientes la revisión de la concurrencia del reconciliador y otra ventana autorizada. No se acreditan closedAt, countsAreFinal, cierre de series, feed final, vaciado de las doce colas ni alarmas en OK. Tampoco se acredita la retención hasta 90 días tras el cierre, la primera ejecución del barrido ni el costo por mil de H7. Ninguna prueba local demuestra capacidad en AWS.

### Ventana de la cuarta revisión · 16/12/2026 · cierre pendiente

Procedimiento de la [cuarta revisión, §§5 y 7](../reviews/stage-4-dev-recovery.md). Horas UTC. Identidad de dev comprobada con STS. Código desplegado 4f88466. No se desplegaron los cambios del reconciliador incluidos en dev.

**Antes de habilitar.** A las 14:17:40 había 470 AUTHORIZED, 9.526 ORDER_HOLD, una NUMBER_CLAIMED y tres SUBMITTING. El simulador registraba 471 recepciones únicas. Las series estaban en 153, 94, 104 y 123 y el feed en 22.819. De las doce colas había tres con mensajes. La masiva tenía 12 visibles, su DLQ uno y la del reconciliador 30. Ambas entradas estaban deshabilitadas.

La consulta de checkpoints devolvió WORK y WATCH para los shards 02, 04, 07, 08, 09 y 10, ventana 29956690, versión 2, lease a cero y sin cursor. Coinciden con la predicción de §5. En las cinco INVOICE vencidas se leyó dueShard directamente. En las dos DELIVERY_AUTHORIZED ya DONE se reconstruyó el shard con due_shard, pues habían salido del índice.

| Intención | Shard | Estado previo del documento o efecto | publishCount previo |
|---|---|---|---|
| b786876aa838 | 10 | AUTHORIZED | 18 |
| ede7df5482cc | 04 | SUBMITTING | 18 |
| 18e9a332e563 | 02 | SUBMITTING | 8 |
| e1551282f22e | 02 | NUMBER_CLAIMED | 2 |
| 4503bfb78fe3 | 07 | SUBMITTING | 2 |
| f12ba7d89c9e | 08 | DONE | — |
| 938e32a97438 | 09 | DONE | — |

**Apertura.** ReconcileDue se habilitó a las 14:35:00. Las cinco INVOICE pasaron de una a dos entregas omitidas y la cola de 12 a 17 visibles. Tras el primer tick, los minutos 14:36 y 14:37 registraron 33 invocaciones cada uno, edades máximas de 189 y 76 ms, cero throttles, errores y descartes, sin ReconcileRecordFailure y con 30 mensajes en reconciler-dlq. A las 14:38:41 se habilitó issue-bulk con reserva y concurrencia máxima de dos. La intención b786876aa838 llegó a DONE y el simulador conservó una sola recepción para su documento.

**Muestreo.** Métricas consolidadas por intervalos de cinco minutos, con extremo final excluido. Las profundidades son lecturas puntuales al final en orden visible, en vuelo y retrasada.

| Desde | Invocaciones reconciliador | Throttles | Edad máx. ms | Duración máx. ms | Enviados / eliminados | Cola | AUTHORIZED | Feed | Avance fiscal |
|---|---:|---:|---:|---:|---|---|---:|---:|---:|
| 14:35 | 165 | 43 | 3421 | 3551,75 | 56 / 60 | 0 / 6 / 1 | 479 | 22.873 | 9 |
| 14:40 | 165 | 0 | 188 | 2939,48 | 11 / 11 | 0 / 8 / 0 | 479 | 22.873 | 0 |

| Desde | Republicaciones observadas | Recepciones por serie | Segundos medios entre recepciones por serie | Recepciones/min con profundidad inferior a 1.000 |
|---|---:|---|---|---:|
| 14:35 | 5 | 0 / 3 / 2 / 4 | — / 11,56 / 21,36 / 13,84 | 1,8 |
| 14:40 | 0 | 0 / 0 / 0 / 0 | — / — / — / — | 0 |

La primera ventana incluye el arranque con el consumidor apagado. Las republicaciones son incrementos observados de missedDeliveries en las cabezas y en la intención adicional. No se completaron los 60 minutos de A4. En los diez minutos hubo 33 invocaciones por minuto, los 43 throttles ocurrieron en el primero, sin Errors ni AsyncEventsDropped del reconciliador ni muestras de ReconcileRecordFailure o IntentConsumerFailure. Se registraron tres FeedWriteConflict y cero errores y throttles del consumidor. La lectura acumulada a los diez minutos fue de 275.291 unidades de lectura y 157.378 de escritura.

**Detención obligatoria.** A las 14:45:14 issue-bulk-dlq pasó de uno a dos mensajes. Se solicitó detener el consumidor y la regla de inmediato. A las 14:45:23 ambos figuraban deshabilitados. A las 14:45:34 y 14:45:36 aún se registraron dos APPLIED. A las 14:46:47 la DLQ masiva tenía cuatro visibles, reconciler-dlq seguía en 30 y la cola masiva tenía cuatro visibles y uno en vuelo. Las nueve restantes estaban vacías. ReconcilerFailures, SoapLimiterSaturated y la alarma de la DLQ masiva continuaban en ALARM. Sin lectura de cuerpos, borrado, redrive ni retransmisión manual.

Logs Insights registró 34 diferimientos por slot y uno por register. Entre 14:40:19 y 14:45:34 no se observó intent_processed del consumidor. La visibilidad configurada es de 360 s y maxReceiveCount es 5. Los registros disponibles no identifican qué mensajes llegaron a la DLQ ni prueban que el limitador haya causado el desvío.

**Control posterior.** Lectura fuerte de 10.000 filas y 10.000 documentos concordantes, 2.500 por serie, sin cambios de secuencial ni sustitución de claves existentes. Se contaron 480 AUTHORIZED, 9.517 ORDER_HOLD y tres SUBMITTING. El simulador registró 481 recepciones únicas, una por clave observada. La recepción adicional corresponde a la segunda cabeza. Se verificó la presencia de objetos con HeadObject, sin interpretar el resultado como autorización.

| Turno | Versión | Estado del intento fiscal | INVOICE PUBLISHED | Publicaciones | Solicitud / resultado | Recepciones |
|---:|---:|---|---|---:|---|---:|
| 154 | 307 | WAITING_SLOT | 69968f5ee564 | 17 | sí / no | 0 |
| 96 | 191 | SENDING | e43939fc9f44 | 1 | sí / sí | 1 |
| 107 | 212 | ORDER_HOLD sin intento fiscal | 123e84718dfb | 1 | — | 0 |
| 127 | 253 | WAITING_SLOT | eac2d31745d3 | 17 | sí / no | 0 |

El feed contenía 1.160 posiciones consecutivas de 21.719 a 22.878 sin ORDER_HOLD duplicados. Las cuatro INVOICE de la tabla eran las únicas intenciones de documento pendientes. Se observaron 18 checkpoints persistidos. Este recuento no acredita las 32 posiciones al cierre.

**Pendiente de cierre.** No se acreditan closedAt, countsAreFinal, terminalidad ni códigos finales, liberación de las series, vaciado de colas, alarmas en OK, retención a 90 días del cierre ni costo H7. No se observó invocación del barrido en el intervalo consultado. Se requiere revisar los tres ingresos adicionales en la DLQ y la actuación ante la evidencia ya archivada en el turno 96 antes de otra ventana. Ninguna prueba local demuestra capacidad en AWS.

### Quinta revisión · Lecturas L1 a L6 del 16/12/2026

[Procedimiento, §5](../reviews/stage-4-dev-recovery.md#5-lecturas-necesarias). Horas UTC. Identidad dev verificada por STS. Mapping masivo y ReconcileDue deshabilitados. Sin despliegue ni ventana.

#### Hechos observados

**L1.** RecursiveInvocationsDropped de AWS/Lambda por FunctionName, suma por minuto desde el 15/12 a las 16:30 hasta el 16/12 a las 17:25. En issue-bulk hubo 27 descartes en 12 minutos con muestra. Sin muestras en issue-interactive ni authorization-poller.

| Día | Minutos UTC | Sumas respectivas |
|---|---|---|
| 15/12 | 16:30, 16:36, 16:42, 16:48, 16:54 | 1, 1, 1, 1, 1 |
| 16/12 | 04:51, 04:57, 05:03, 05:09 | 3, 4, 4, 4 |
| 16/12 | 14:39, 14:40, 14:45 | 4, 2, 1 |

**L2.** GetFunctionRecursionConfig devolvió Terminate en issue-bulk, issue-interactive y authorization-poller. Devolvió Allow en reconciler, batch-importer y admission-sweeper.

**L3.** Para e43939fc9f44, turno 96, intent_processed registró PUBLICATION_PENDING a las 14:39:35.517 en la recepción 1 con 2 s de visibilidad y RETRY a las 14:39:42.668 en la recepción 2 sin acortamiento. Sin dispatch_deferred correlacionado. FeedWriteConflict en el consumidor a las 14:39:26.063, 14:39:34.845 y 14:39:42.661. En el mismo flujo de logs, el tercer conflicto y el RETRY están entre el mismo inicio de invocación a las 14:39:41.512 y su fin a las 14:39:42.670. El siguiente dispatch_deferred pertenece a otra invocación. LastModified de result.json por HeadObject a las 14:39:43, con precisión de segundos. La lectura fuerte del intento dio sendLeaseUntil a las 14:41:11.764.

**L4.** Entre 14:35 y 17:23, correlación por traza de los logs del consumidor. Cada huella tuvo 16 intent_processed RETRY en recepción 1 y 16 dispatch_deferred por slot. Última actividad de 69968f5ee564 a las 14:40:04.095 y de eac2d31745d3 a las 14:40:19.255.

**L5 y L6.** Solo se recibió de issue-bulk-dlq con 60 s de visibilidad, sin borrar ni reencolar. El contador aproximado incluye la lectura. Se conservó solo la huella de la intención y los atributos indicados. Estado por lectura fuerte.

| Huella | SentTimestamp UTC | Recepciones | Lineage presente | Estado |
|---|---|---:|---|---|
| 35f6ff5ac0fa | 15/12 16:30:22.734 | 7 | Sí | DONE |
| b786876aa838 | 16/12 04:51:16.104 | 6 | Sí | DONE |
| ede7df5482cc | 16/12 04:51:21.588 | 6 | Sí | DONE |
| 269b4cae2e6a | 16/12 04:51:48.176 | 6 | Sí | DONE |

#### Interpretación y límites

H-R11 cumple el criterio de confirmación de L1 en las dos ventanas. La métrica agregada no identifica la intención de cada descarte. Los cuatro envíos preceden a las 14:38:41. SentTimestamp no fecha la entrada a la DLQ.

El último conflicto precede al RETRY en 7 ms, compatible con un choque tras SOAP. La proximidad temporal por sí sola no prueba causalidad. **H-R12 no acortaría ese RETRY del turno 96**, porque PUBLICATION_PENDING ya consumió la primera recepción. Se requiere validar este límite antes del segundo despliegue. El lote sigue abierto. Ninguna prueba local demuestra capacidad en AWS.

Al volver a consultar, la DLQ tenía cuatro visibles y cero en vuelo. El mapping y la regla seguían deshabilitados.

### Segundo despliegue de dev · Detención antes de aplicar cambios · 16/12/2026

**Resultado.** Se detuvo el procedimiento en la comparación previa. No se ejecutó el despliegue ni se abrió una ventana. Sigue vigente el despliegue de `4f88466`. No corresponde revertir.

**Registro.** El PR #206 incorporó el [segundo dictamen](../reviews/issue-202.md#segunda-revisión--hallazgos-1-y-2) sin modificaciones, con comprobación byte a byte antes y después de la fusión. Después se fusionó #204. Ambos tenían Quality en verde. El candidato de dev `9bbbd65f1249421365d6017520984be9a4c25923` difiere de `bce0469` solo en las 84 líneas nuevas de ese dictamen.

**Controles previos.** Identidad de dev verificada con STS. Worktree limpio en el SHA candidato. El mapping de issue-bulk conservaba el UUID `67beea90-9e0c-400f-98d6-de769cdc0ec9`, estado Disabled y concurrencia máxima 2. La regla `invoicing-dev-stage2-ReconcileDueC5A21BB0-0UNctQhskHK8` estaba DISABLED. Ambos estados se comprobaron de nuevo tras el diff.

**Comparación.** CDK 2.1149.0, inventario privado de dev y síntesis local sin consultas de contexto. La plantilla original de CloudFormation coincidía con el ensamblado conservado del despliegue anterior. Se compararon las cuatro plantillas de dev y se corroboró el resultado mediante cdk diff exclusivo de Stage 2 sin crear un conjunto de cambios.

| Recurso | Resultado frente a lo desplegado |
|---|---|
| Foundation, OIDC y simuladores | Idénticos |
| IAM | Sin diferencias |
| Alarmas nuevas | AdmissionSweepErrors, AdmissionSweepFailure, BulkBacklog, ReconcilePositionDeferred y reconcilerThrottled |
| Alarmas modificadas | BulkPressure, FeedWriteConflict y ReconcilerAsyncEventAge |
| reconciler | Código, reserva de 4 a 6 y RECONCILE_FANOUT en 4 |
| issue-interactive, issue-bulk y authorization-poller | Código y RecursiveLoop Allow |
| Demás funciones | **15** cambios de código frente a los **13** previstos |
| Versión del adaptador | Se retiraría el recurso de versión anterior y se crearía otro |
| Alias active | Cambiaría FunctionVersion a la versión nueva. Sigue en 11 |

**Motivo de la detención.** El inventario de ejemplo sintetiza 17 funciones. El real sintetiza 19, incluidas [template-publisher y client-codelabs](../../infra/stage2_stack.py#L129). Ambas ya existen. El [adaptador](../../infra/stage2_functions.py#L77) vincula active a current_version. El cambio de paquete produce también la sustitución de la versión y la actualización del alias. Estas operaciones exceden la [tabla autorizada](../reviews/issue-202.md#condiciones-del-segundo-despliegue). No se alteró la configuración para excluirlas.

Al resintetizar `4f88466` se comprobó que el contenido de aplicación coincidía con el paquete conservado. Variaron las primeras líneas de cinco ejecutables de dependencias y sus cinco archivos RECORD. Por ello se usó como referencia la plantilla realmente desplegada.

**Lote al corte previo.** 480 AUTHORIZED, 9.517 ORDER_HOLD y 3 SUBMITTING. Se observaron 481 recepciones y el feed en 22.878. Cursores de serie en 154, 96, 107 y 127. De las doce colas, issue-bulk tenía cinco visibles, cero en vuelo y cero retrasados. Su DLQ tenía cuatro visibles y la del reconciliador 30. Las otras nueve estaban vacías. Sin recepción de mensajes ni intervención sobre las colas.

**Pendiente de revisión.** Validar si el alcance del segundo despliegue admite los dos cambios de código adicionales, la sustitución de la versión y el cambio del alias. Quedan pendientes las verificaciones posteriores, la aceptación de H-R9, H-R11 y H-R12 en dev y el cierre del lote. Ninguna prueba local demuestra capacidad en AWS.

### Segundo despliegue de dev · Stage 2 · 16/12/2026

**Alcance autorizado.** Francisco aceptó las diferencias de #207, fusionado como `12387bc`. Para esta recuperación se admiten cambios de código, versión o alias de funciones existentes en dev. Detienen el despliegue los cambios imprevistos de permisos, datos, colas o configuración y cualquier baja salvo una versión antigua de función. Las condiciones de parada de las ventanas se mantienen.

**Aplicación.** STS confirmó dev. Se usó el worktree limpio de `9bbbd65f1249421365d6017520984be9a4c25923` y el mismo ensamblado de CDK 2.1149.0 comparado en #207. Se repitió el cotejo con las plantillas originales antes de ejecutar el despliegue exclusivo de DevStage/invoicing-dev-stage2. Se confirmaron los cambios de código de las 19 funciones, la sustitución de la versión del adaptador, su alias y los cambios previstos de recursión, reserva, variable y alarmas. Sin diferencias de IAM, datos, colas, Foundation, OIDC ni simuladores.

CloudFormation confirmó UPDATE_COMPLETE a las 18:44:12 UTC. La plantilla original posterior coincidió íntegramente con el ensamblado. El alias active pasó de 11 a 12. Se retiró la versión anterior.

| Verificación en dev | Resultado |
|---|---|
| Mapping issue-bulk | Mismo UUID `67beea90-9e0c-400f-98d6-de769cdc0ec9`, Disabled y concurrencia máxima 2 antes, en los sondeos durante el despliegue y después |
| ReconcileDue | Misma regla `invoicing-dev-stage2-ReconcileDueC5A21BB0-0UNctQhskHK8`, DISABLED en los mismos controles |
| GetFunctionRecursionConfig | Allow en reconciler, batch-importer, admission-sweeper, issue-interactive, issue-bulk y authorization-poller |
| Reconciliador | Reserva 6 y RECONCILE_FANOUT 4 |
| AdmissionSweepErrors, AdmissionSweepFailure, BulkBacklog, ReconcilePositionDeferred y reconcilerThrottled | Cinco creadas, cada una con una acción habilitada. Las cinco en OK a las 18:46 UTC |

### Primera ventana tras el segundo despliegue · 16/12/2026

Procedimiento de la [quinta revisión §7](../reviews/stage-4-dev-recovery.md#7-orden-seguro) con el límite D + 1 de la [validación de lecturas](../reviews/stage-4-dev-recovery.md#validación-de-las-lecturas-l1-a-l6). Horas UTC. Ninguna prueba local demuestra capacidad en AWS.

**T−15.** A las 18:44:34, verificación de 10.000 filas y documentos concordantes, secuenciales y claves existentes conservados. Se observaron 481 recepciones únicas, una para el turno 96. El lote tenía 480 AUTHORIZED, 9.517 ORDER_HOLD y tres SUBMITTING. Feed en 22.878. De las doce colas, issue-bulk tenía cinco visibles y cero en vuelo o retrasados, su DLQ cuatro visibles y reconciler-dlq 30. Las otras nueve estaban vacías. D = 4, límite 5. BulkPressure y las alarmas de las dos DLQ seguían en ALARM. Se observaron 18 checkpoints y un consumo acumulado de 300.530 unidades de lectura y 157.554 de escritura.

| Turno | Versión | Fase o estado | Intención INVOICE PUBLISHED | Publicaciones |
|---:|---:|---|---|---:|
| 154 | 307 | WAITING_SLOT | 69968f5ee564 | 17 |
| 96 | 191 | SENDING con resultado archivado y lease vencido | e43939fc9f44 | 1 |
| 107 | 212 | ORDER_HOLD | 123e84718dfb | 1 |
| 127 | 253 | WAITING_SLOT | eac2d31745d3 | 17 |

**Apertura.** Tras repetir los controles de identidad, estados, colas, feed y cabezas, la regla se habilitó a las 19:00:00. A las 19:01 y 19:02 se acreditaron cinco invocaciones por minuto, cuatro grupos, 32 posiciones visitadas y ninguna diferida o fallida. Edad máxima de 44 y 42 ms, respectivamente, sin throttles, errores ni descartes. Se solicitó habilitar el mapping a las 19:03:56 con concurrencia 2.

**Mensaje heredado.** La DLQ masiva pasó de cuatro a cinco. La huella adicional `01498cbe0c87` tenía SentTimestamp de las 04:56:21.942, Lineage presente, contador 6 incluida la inspección e intención DONE por lectura fuerte. Se continuó conforme al límite D + 1. Solo se recibió de la DLQ con visibilidad de 60 s. No se borró ni se reencoló ningún mensaje. No hubo un segundo ingreso. La DLQ del reconciliador permaneció en 30.

**Hito.** A las 19:07:38 el turno 96 estaba AUTHORIZED con una sola recepción fiscal y los cuatro cursores habían avanzado a 157, 101, 109 y 132. La misma unicidad se confirmó al final. RecursiveInvocationsDropped no tuvo muestras en ninguno de los tres consumidores en la consulta consolidada.

**Muestreo.** Minutos desde T0. Los totales de CloudWatch se consolidaron después de detener. Cada fila cubre los cinco minutos anteriores. La profundidad se expresa como visibles, en vuelo y retrasados. Los estados son lecturas puntuales. El último intervalo incluye la pausa.

| Minuto | SQS enviados / eliminados / recibidos | BulkFiscalProgress | FeedWriteConflict | Cola masiva | AUTHORIZED | lastSeq | Cursores |
|---:|---|---:|---:|---|---:|---:|---|
| 5 | 75 / 74 / 74 | 1 | 0 | 0 / 0 / 5 | 481 | 22.887 | 154 / 97 / 107 / 127 |
| 10 | 576 / 578 / 607 | 99 | 59 | 2 / 1 / 1 | 579 | 23.491 | 179 / 125 / 127 / 154 |
| 15 | 488 / 489 / 520 | 119 | 62 | 0 / 2 / 0 | 698 | 24.202 | 200 / 127 / 176 / 201 |
| 20 | 143 / 145 / 147 | 31 | 12 | 0 / 0 / 0 | 726 | 24.353 | 205 / 129 / 178 / 218 |
| 25 | 59 / 59 / 65 | 18 | 9 | 0 / 0 / 0 | 744 | 24.460 | 205 / 135 / 183 / 225 |
| 30 | 178 / 177 / 183 | 57 | 14 | 0 / 1 / 0 | 804 | 24.834 | 235 / 135 / 214 / 225 |
| 35 | 470 / 469 / 496 | 102 | 53 | 0 / 2 / 0 | 903 | 25.419 | 247 / 149 / 257 / 254 |
| 40 | 461 / 461 / 486 | 109 | 49 | 0 / 0 / 1 | 1.015 | 26.096 | 301 / 165 / 257 / 297 |
| 45 | 247 / 249 / 254 | 82 | 11 | Sin lectura | — | — | — |
| 50 | 409 / 407 / 423 | 121 | 41 | Sin lectura puntual | — | — | — |

| Minuto | Recepciones por serie | Segundos medios entre recepciones por serie | Recepciones/min |
|---:|---|---|---:|
| 5 | 0 / 0 / 0 / 1 | — / — / — / — | 0,2 |
| 10 | 24 / 26 / 20 / 24 | 10,96 / 10,05 / 8,22 / 7,15 | 18,8 |
| 15 | 23 / 4 / 48 / 45 | 5,48 / 5,37 / 6,18 / 6,72 | 24 |
| 20 | 5 / 2 / 4 / 21 | 2,25 / 3,72 / 6,22 / 7,42 | 6,4 |
| 25 | 0 / 6 / 4 / 8 | — / 3,78 / 2,65 / 4,56 | 3,6 |
| 30 | 29 / 0 / 27 / 0 | 2,46 / — / 2,77 / — | 11,2 |
| 35 | 12 / 15 / 48 / 28 | 5,40 / 4,52 / 6,22 / 8,71 | 20,6 |
| 40 | 52 / 13 / 0 / 43 | 4,08 / 5,70 / — / 4,36 | 21,6 |

Se observaron cuatro incrementos de missedDeliveries de las cabezas durante el primer minuto. No hay una hora completa para A4. BulkPressure volvió a OK a las 19:07:02. Las cláusulas de profundidad y amplificación dieron cero y la de estancamiento se activó en dos intervalos de cinco minutos. Se observaron alarmas transitorias de ExpiredIntent y throttles del trabajador de correo. En el corte final solo persistían las dos alarmas de DLQ.

**Detención sin reapertura.** La última lectura automática previa a la interrupción fue a las 19:44:31 para descartes y a las 19:44:37 para las cabezas. El equipo que supervisaba la ventana entró en suspensión por cierre de tapa a las 19:44:44 y despertó a las 19:49:29. La protección local detectó que el último sondeo tenía más de 160 s y solicitó la pausa a las 19:49:35. El monitor principal la registró a las 19:49:38. La pausa fue automática. Se comprobaron el mapping Disabled y la regla DISABLED. El equipo suspendido no podía detener los servicios remotos durante ese intervalo.

Además se confirmó retrospectivamente una condición de parada de §11.6. A las 19:48:18.617 se registró un IntentConsumerFailure en delivery-worker, operación DELIVERY_INITIAL, huella `5519666fa4a3`, WriteConflict y RETRY en recepción 1. En la recepción 2 a las 19:52:48.135 la misma intención registró APPLIED. Esto acredita el procesamiento posterior de la intención, sin acreditar recepción del correo por el destinatario. No se atribuye el conflicto a una escritura concreta. No se abrió otra ventana.

**Balance.** Los minutos 19:00–19:48 sumaron 245 invocaciones del reconciliador, cinco por minuto. Los resúmenes de cuatro grupos por minuto sumaron 32 posiciones por minuto sin posiciones diferidas ni fallidas. Edad máxima de 159 ms. Sin errores, throttles ni descartes asíncronos del reconciliador. El consumidor masivo tuvo 3.255 invocaciones sin errores ni throttles. Sin ReconcileRecordFailure, UNCERTAIN ni ReconcileOverdue. Se registraron 310 FeedWriteConflict. A las 20:06 UTC el consumo acumulado desde el inicio de la recuperación era de 427.646 unidades de lectura y 317.956 de escritura. H-R9 queda pendiente al faltar 11 minutos para los 60 consecutivos. No se extrapola una duración de primera hora incompleta.

**Control posterior.** A las 19:49:50 había 1.213 autorizadas. Tras completarse trabajo en vuelo se verificaron 1.215 AUTHORIZED, 8.782 ORDER_HOLD, dos SIGNED y una SUBMITTING. Aumento neto de 735 autorizaciones. Las 10.000 filas concordaban con sus documentos, sin cambios de secuencial ni sustitución de claves existentes. Se comprobaron 1.216 recepciones únicas y 5.568 posiciones consecutivas de feed entre 21.719 y 27.286, sin ORDER_HOLD duplicados. Los cursores y versiones quedaron en 364/727, 171/340, 318/635 y 366/731. La cola masiva tenía dos visibles y cero en vuelo o retrasados, las DLQ masiva y del reconciliador cinco y 30 visibles respectivamente, las otras nueve colas vacías.

**Pendiente.** Revisar la interrupción de la vigilancia y el WriteConflict de correo antes de otra ventana. El lote sigue abierto con 8.785 pendientes. No se acredita el cierre, la retención, el primer barrido ni el costo H7. Sin cambios de IAM, redrive, borrado, escalera ni P-15.

### Cancelación y aislamiento del ensayo anterior en dev

La decisión posterior del propietario cancela la reanudación de esta carga y sustituye el requisito de cierre para limpiar sus mensajes por una verificación de aislamiento. La prueba quedó incompleta y no acredita P-15. Las cuatro series son de uso exclusivo del ensayo cancelado.

Se verificaron 10.000 filas y sus encabezados, con 2.500 documentos por serie. Una transacción condicional archivó las 14 intenciones pendientes (cuatro de emisión y diez de entrega), retiró sus claves activas y congeló las cuatro series. Se cotejaron las 14 copias con los originales. Se conservaron turnos, secuenciales, retención y estado fiscal. La segunda lectura confirmó 1.215 AUTHORIZED, 8.782 ORDER_HOLD, dos SIGNED y una SUBMITTING. El encabezado del lote se conserva sin simular un cierre.

Se retiraron individualmente dos mensajes de intenciones aisladas, cinco de intenciones ya concluidas de la DLQ masiva y 30 recorridos caducados de la DLQ de reconciliación. La pasada de sustitución cubrió las 32 posiciones sin fallos ni aplazamientos. Las doce colas quedaron sin mensajes visibles, en vuelo ni retrasados. Las alarmas de las colas y de presión volvieron a OK. Sin purga ni redrive. La autorización de retirada quedó agotada.

Al finalizar el aislamiento, el consumidor masivo y ReconcileDue permanecían deshabilitados. Para otra campaña se necesitan series nuevas y comprobar primero que el lote aislado no recupere intenciones activas. Si una restauración toma un punto anterior a la cuarentena, detener la reapertura hasta acreditar de nuevo el aislamiento. La supervisión de otra ventana debe sobrevivir a la suspensión del equipo local.

### Comprobación previa a la nueva aceptación · 19 de diciembre de 2026 UTC

**Hechos.** STS coincidió con el destino privado de dev. La lectura fuerte identificó un encabezado de 10.000, 14 copias aisladas y cuatro contadores congelados. Las 14 cabeceras de documento pertenecían al mismo lote y sus series coincidieron exactamente con los cuatro contadores. Ninguna clave original estaba activa. Las operaciones archivadas eran cuatro de emisión y diez de entrega. Dos comprobaciones de las doce colas dieron cero visibles, demorados y en vuelo. El mapping masivo y ReconcileDue estaban deshabilitados. No se consumieron mensajes ni se modificó el lote.

CloudWatch mantenía en alarma el control diario de errores del barrido. En las 30 horas consultadas hubo tres invocaciones con error alrededor de las 04:00 UTC del día 18 y una invocación con cero errores alrededor de las 23:45 UTC. El período es de 86.400 segundos. **Hipótesis.** Los errores anteriores aún afectan a la ventana móvil. Antes de admitir una nueva carga hay que volver a comprobar el estado efectivo de las alarmas.

La comparación preliminar de la rama de #98 en `539f281` con la custodia de #218 activada en la síntesis mostró un cambio de ciclo de vida bajo `signing/`, cambios de permisos en API, firmante y ambas vías de emisión, la nueva función de custodia con su rol, rutas, clientes y controles, y actualización de código, versión y alias. Los simuladores no cambiaron. Este cotejo no sustituye el diff del SHA a desplegar.

**Criterio vigente para dev.** El [cambio de límite](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/219) sustituye la secuencia histórica de [T4.28](T4.28.md). El predecesor debe ser un lote nuevo de 100 con cierre y conteos verificados. Para 500 se requieren cuatro series nuevas de 125, caja aparte y corte en 250. Se conservan los controles de drenaje, exclusividad, alarmas, recepción única, cuotas, latencia, costo y retirada del contexto. El lote cancelado queda excluido.

### Despliegue de custodia y admisión · 19 de diciembre de 2026 UTC

Se desplegó `7cf4a58` desde un árbol limpio. La diferencia con `23c452f` se limita a tres informes. Se verificaron STS y las plantillas anteriores contra el inventario de dev. Se repitió la lectura fuerte de las 14 intenciones aisladas y sus encabezados, con cero originales activos y coincidencia de las cuatro series congeladas. Las 12 colas estaban drenadas. El prefijo de firma estaba vacío.

Con autorización expresa para los permisos de dev se aplicaron exclusivamente Foundation y Stage 2 con `invoicing:signingCustody=dev`. Foundation añade el ciclo de vida de firma. Stage 2 incorpora 21 recursos, actualiza políticas de API, firmante y los dos consumidores de emisión, ámbitos y audiencias, reglas de eventos, código y alias. El único recurso retirado fue la versión anterior de la función de mapeo. Las dos pilas terminaron en `UPDATE_COMPLETE` y sus plantillas coincidieron con la síntesis. La plantilla de simuladores permaneció idéntica.

El mapping masivo conservó su identidad y concurrencia máxima de dos. El mapping y ReconcileDue siguieron deshabilitados. Las seis funciones devolvieron `Allow`, con reserva 6 y paralelismo 4 del reconciliador. El importador no tenía corte configurado. La síntesis de ensayo, aún sin aplicar en este punto, difirió únicamente en la variable de corte del importador para la fila 250.

En el despliegue histórico se comprobaron cuatro clientes y cuatro rutas JWT de custodia. El [retiro posterior en código](issue-215.md) requiere una nueva comprobación en AWS. Una solicitud del cliente de emisión al listado de firma obtuvo HTTP 403. El emisor sintético mantuvo acceso a la API y se verificaron los destinos simulados de correo y SRI. Este control negativo por sí solo no acredita el alta de un certificado ni la emisión completa.

A las 02:18 UTC el primer ciclo del monitor de custodia emitió una señal de éxito. Se registró una invocación sin errores ni limitaciones. A las 02:20 UTC quedaban 64 de 65 alarmas en OK. La única excepción fue AdmissionSweepErrors, con errores del 18 a las 03:57, 03:58 y 04:00 UTC dentro del período diario y una invocación sin errores a las 23:47 UTC. Se mantuvo la pausa.

### Reapertura de recursos compartidos y primera carga · 19 de diciembre UTC

El barrido de las 03:57 UTC no registró errores. Antes de la apertura se comprobaron 65 alarmas en OK, identidad, aislamiento y colas drenadas. Se habilitó ReconcileDue. Tres minutos consecutivos tuvieron cinco invocaciones, cuatro grupos, 32 posiciones y cero fallos o diferimientos, con edades máximas de 47, 41 y 43 ms. Se habilitó el mapping masivo con concurrencia dos.

La API aceptó 100 facturas sintéticas en línea. El control previo comprobó que las series estaban libres, pero se omitió su inicialización. Las cuatro cabeceras de serie devolvieron `SERIES_NOT_INITIALIZED`. Se inicializaron desde cero con la función nativa, más una serie independiente de caja. El lote se recuperó por reintento automático sin segunda admisión. El p95 de las 20 admisiones concurrentes fue 868,48 ms. Se observaron alarmas transitorias de ExpiredIntent, que volvieron a OK. El cotejo por fila de serie, secuencial y evidencia de recepción contra el simulador dio 100 autorizadas y 100 recepciones únicas. Se comprobó cierre, drenaje y 65 alarmas en OK. Se excluye esta ejecución de la comparación de amplificación por los reintentos de preparación.

### Línea base con series preparadas

Se inicializaron cuatro series distintas y una de caja antes de enviar 100 facturas en línea. Se verificó que el primer lote ya estaba cerrado y drenado. Se registraron alertas transitorias de CommittedAdmissionOverdue, ExpiredIntent y GAP_DECISION_REQUIRED. Antes de subir de nivel las 65 alarmas habían vuelto a OK y las doce colas estaban drenadas. No se alteraron alarmas ni se forzaron turnos.

La segunda ejecución cerró con 100 autorizaciones y 100 recepciones únicas cotejadas por fila. La caja obtuvo 20 autorizaciones y p95 de admisión de 660,44 ms. El feed entregó 955 eventos contiguos, con los 120 documentos autorizados y ninguno ajeno. CloudWatch registró 954 escrituras y 121 conflictos en la ventana, 126,83 por mil escrituras. Las métricas agregadas y la secuencia persistida son mediciones independientes. Se observaron 523 envíos y 523 eliminaciones por el consumidor masivo, dos entregas perdidas contabilizadas en intenciones, sin errores de ejecución ni throttles observados. La tasa de recepción entre los extremos de la evidencia fue 0,179 por segundo. El control `next_level` indicó 500.

### Ensayo de 500 con manifiesto · Detención

Se inicializaron otras cuatro series y una de caja. El único cambio temporal fue el corte exclusivo en la fila 250. La API aceptó el manifiesto y se registró una lectura inicial, el corte en 250, una reanudación desde 250 y otra desde 449. Las tres lecturas partieron del byte cero. La importación llegó a 500 y la intención IMPORT quedó en DONE.

A las 04:51:51 UTC se registró un único `IntentConsumerFailure` en el importador, operación IMPORT, recepción 1, resultado RETRY, tipo `InjectedFault`, huella `2d387ef48221`. Coincide con la intención terminada. [ImportHalt](../../src/invoicing/composition/import_halt.py) lanza la excepción tras guardar el checkpoint y [el consumidor](../../src/invoicing/composition/intent_batch.py) emite la métrica general. El control de la ventana detuvo la regla y el mapping al observar la señal. No se registraron descartes recursivos ni fallos del reconciliador.

La lectura posterior registró 51 ACCEPTED, 445 ORDER_HOLD, 3 SUBMITTING y 1 AUTH_PENDING, sin autorizaciones en ese corte. Se observaron dos recepciones distintas en el simulador. La caja aún no había iniciado. Se retiró el corte, se verificó la plantilla original de Stage 2 y se comprobó la ausencia de la variable en el importador. No se puede acreditar la medición continua de P-15 con esta pausa.

### Reanudación del mismo manifiesto y activación de A5 · 19 de diciembre de 2026

En dev, revisión `7cf4a58`, se autorizó exceptuar exclusivamente el corte inyectado. CloudFormation confirmó UPDATE_COMPLETE a las 04:54:45 UTC. Se cotejaron las tres plantillas, la actualización exitosa del importador y la ausencia del corte. El cliente local de CDK quedó esperando después del éxito y se terminó solo ese proceso. Se habilitaron la regla y luego el consumidor sin reenviar el manifiesto. Las 20 facturas de caja concurrentes se autorizaron con p95 de admisión de 833,34 ms.

A las 05:04:14 UTC el control pausó ambos recursos. El cálculo inicial usó solo el tramo desde la reapertura y contó 2 throttles sobre 136 invocaciones. Ese denominador parcial era incorrecto. La ventana completa de CloudWatch del intervalo [04:49, 05:04) UTC arrojó 2 sobre 1.012 (0,20 %), dentro del 1 %. En esa misma ventana hubo 427 FeedWriteConflict sobre 1.091 FeedWrite (391,38 por mil). A las 05:05 fueron 433 sobre 1.228 (352,61 por mil). El umbral independiente de 300 por mil de [A5](../reviews/block-4d.md) obliga a mantener la pausa. Las escrituras cuentan transacciones exitosas con claves FEED, no eventos individuales.

El mapping conservó su UUID y quedó Disabled, con ReconcileDue DISABLED. Sin nuevos fallos del consumidor, descartes recursivos, fallos de registros de reconciliación ni mensajes observados en DLQ. El cotejo fuerte de las 500 filas con cabeceras y último estado publicado dio 485 ORDER_HOLD, 4 SUBMITTING y 11 AUTHORIZED. El simulador registró 12 recepciones distintas sin repetición. El feed de los 520 documentos, incluida caja, tenía 1.232 eventos contiguos y cero discrepancias.

La contención sobre HEAD es la hipótesis que se ensayará con [A5](../architecture/decisions/feed_sequencing.md). Los ensayos previos de 100 fueron en línea. Queda repetir por manifiesto 100 y después 500 en condiciones continuas, tras resolver el lote pausado. Este corte no acredita P-15 ni capacidad del SRI real.

### Activación de A5 en dev · 19 de diciembre de 2026

Se fusionó [#222](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/222) con Quality verde. Desde el árbol limpio de `ff77b3ede5ebfc4205848e8b6ca458888b8d0ad8` se sintetizó con custodia y publicación diferida en dev. La plantilla coincidió byte a byte con la revisada. STS confirmó dev. La plantilla viva anterior coincidió con la base de comparación. Se verificaron 14 intenciones aisladas, cero originales activos y cuatro series congeladas del lote cancelado.

Un mensaje en vuelo del importador impidió el primer intento de bloqueo de entrada. SQS registró una recepción y una eliminación por el consumidor a las 05:21 UTC, tras la visibilidad de 1.800 segundos. El importador quedó vacío y los conteos del lote se mantuvieron. Se bloqueó temporalmente la API con reserva cero. Antes del cambio solo se observaron cinco mensajes visibles en issue-bulk, con su mapping y ReconcileDue deshabilitados.

Se desplegó exclusivamente Stage 2 de dev. La actualización comenzó a las 05:23:42 UTC. CDK finalizó correctamente y CloudFormation registró UPDATE_COMPLETE. El conjunto de cambios enumeró también dependencias indirectas. Los eventos efectivos de actualización se limitaron a 20 funciones, nueve políticas y un alias, con creación y retirada de una versión del mapper. La plantilla final coincidió con la síntesis. Sin cambios de colas, mappings, reglas ni tablas.

Se comprobaron directamente nueve funciones activas con actualización exitosa y DEFERRED_FEED habilitado. Las políticas instaladas permiten lectura y escritura de pendientes en su ámbito. Solo los dos proyectores de esas nueve funciones pueden consultarlos por rango, retirarlos y escribir el historial. Esta inspección de políticas no sustituye una prueba de ejecución. Se retiró la reserva temporal de la API y se verificó su estado original sin reserva.

El mapping conservó el UUID y quedó Disabled, con ReconcileDue DISABLED. El último corte registró cinco mensajes visibles en issue-bulk y cero en las demás colas observadas, incluidas las DLQ. Siguen 500 filas importadas, 11 AUTHORIZED, 4 SUBMITTING y 485 ORDER_HOLD. No se reabrió ni reenvió el lote. Quedan por medir la convergencia, la latencia del historial y los conflictos de la proyección con tráfico. La activación no acredita P-15.

La API volvió a estar disponible para clientes autorizados sin otra barrera de entrada comprobada. Se restableció antes de ensayar la proyección y la reparación en AWS, desviación del orden previsto en el ADR. Streams está configurado, pero con ReconcileDue detenido un aviso perdido puede dejar el historial atrasado hasta la reanudación. No iniciar cargas nuevas en este estado.

Las seis funciones de autopublicación conservaron Allow. El reconciliador mantuvo reserva 6 y fanout 4. BulkPressure entró en ALARM a las 05:21:40 UTC, antes del despliegue. La expresión registró tres puntos de presión en 05:04, 05:09 y 05:14. La cola pausada con mensajes antiguos y sin progreso es compatible con esa condición. No se silenciaron alarmas.

### Primera reanudación con A5 · 19 de diciembre de 2026

Se conservó la admisión original con 500 filas importadas. STS confirmó dev, con simuladores de SRI y correo. Se verificaron la plantilla de Stage 2 de `ff77b3e`, las nueve configuraciones y políticas, los 14 registros aislados sin originales activos y las cuatro series congeladas del lote anterior. Había 11 facturas autorizadas, cinco mensajes visibles en issue-bulk, ninguna DLQ con mensajes y cero grupos de historial pendientes.

Se habilitó ReconcileDue a las 05:34 UTC. En los minutos 05:35 y 05:36 se registraron cinco invocaciones por minuto, cuatro grupos, 32 posiciones visitadas, ninguna diferida, cero fallos, throttles y descartes y edad máxima de 40 y 42 ms. Se reactivó el mismo mapping con concurrencia dos a las 05:37 UTC. Los cálculos móviles de 15 minutos usaron intervalos completos alineados al minuto, incluidos los minutos anteriores a la apertura.

El control operativo incluyó una parada adicional ante cualquier alarma distinta de BulkPressure. A las 05:39:55 UTC ExpiredIntent pasó a ALARM con un punto a las 05:38. A las 05:40 se pausaron de nuevo la regla y el consumidor. La señal indica que el observador encontró un INTENT con dueAt vencido. La métrica no identifica el registro. No se puede atribuir a una factura ni a un correo concreto. Esta señal aislada no es una parada obligatoria en 4d.

CloudWatch registró 453 escrituras del historial entre las 05:37 y las 05:40 inclusive, sin muestras de FeedWriteConflict, IntentConsumerFailure, ReconcileRecordFailure ni OutboxPublishFailed. Se observaron 118 avances fiscales. Los turnos de las cuatro series pasaron de 3, 3, 5 y 4 a 31, 33, 35 y 34. El cotejo tras la pausa dio 129 autorizadas, dos NUMBER_CLAIMED y 369 ORDER_HOLD. El simulador registró 129 recepciones distintas. Las 500 filas coincidían con sus cabeceras y el último estado publicado. Había 1.930 eventos contiguos con identificadores distintos para 520 documentos incluida la caja, sin grupos pendientes.

La lectura posterior del índice y de los registros en tabla encontró 23 intenciones DELIVERY_AUTHORIZED con RETRY y cuatro INVOICE publicadas. Ninguna conservaba un vencimiento anterior a las 05:39. Las colas de errores estaban vacías. La autorización de continuación conserva las paradas de 4d y la vigilancia de ExpiredIntent, sin detener solo por esa alerta una vez despejada la señal inicial.

### Continuación con los controles de 4d · 19 de diciembre de 2026

ExpiredIntent volvió a OK a las 05:45:55 UTC. Las 65 alarmas estaban en OK antes de habilitar ReconcileDue a las 05:46. En las posiciones vencidas del lote dejaron de aparecer las 23 intenciones de correo y solo permanecían cuatro de facturación con vencimiento futuro. Esto no confirma entrega en buzones reales. Los minutos 05:47 y 05:48 registraron cinco invocaciones cada uno, cuatro grupos y 32 posiciones visitadas, sin diferimientos, throttles, fallos ni descartes. Las edades máximas fueron 48 y 34 ms. Se habilitó issue-bulk a las 05:50 con la misma identidad y concurrencia dos.

La carga ya tenía 129 autorizaciones. Se observaron 500 a las 06:00 UTC, con las cuatro series en el turno 126. El simulador registró 500 recepciones y 500 claves distintas. Se cotejaron las 500 filas con sus cabeceras y con el estado más reciente del historial. Hubo 4.154 eventos consecutivos con 4.154 identificadores distintos para 520 documentos incluida la caja, sin discrepancias ni grupos pendientes en el corte. El contador público avanzó en 2.922 eventos desde la activación de A5.

El cotejo por posición verificó la referencia externa, la serie, el secuencial, la clave, el par de evidencias de cada recepción y su correspondencia exacta con el simulador. El reconciliador cerró el lote automáticamente a las 06:04:47 UTC. La cabecera quedó con 500 filas importadas y los contadores con 500 AUTHORIZED. No se observaron intenciones activas en el índice ni mensajes en las doce colas, incluidas las DLQ.

| CloudWatch en UTC | Avances fiscales | FeedWrite | FeedWriteConflict | Invocaciones masivas | Throttles masivos | ExpiredIntent |
|---|---:|---:|---:|---:|---:|---:|
| [05:34, 06:05) con pausa | 489 | 1.815 | 0 | 1.848 | 0 | 6 |
| [05:50, 06:05) | 371 | 1.362 | 0 | 1.386 | 0 | 4 |

En el intervalo completo hubo 1.818 envíos y 1.823 eliminaciones en la cola masiva, con cinco mensajes iniciales. No se observaron errores del consumidor masivo, fallos de publicación ni de reconciliación, posiciones diferidas, errores o throttles del reconciliador ni muestras de RecursiveInvocationsDropped en las seis funciones vigiladas. La métrica FeedWrite cuenta ahora transacciones de publicación por bloque. No contabiliza intentos de adquirir WRITER ni equivale al número de eventos.

El resultado acredita la recuperación de este lote en dev con simuladores. Las pausas y el antecedente de 100 en línea impiden acreditar P-15 continuo. No se envió tráfico al SRI real ni se ejecutó una carga nueva.

ExpiredIntent volvió a OK a las 06:05:55 UTC, sin modificar los umbrales ni las acciones. En el corte final las 65 alarmas métricas consultadas estaban en OK y las doce colas seguían vacías. El mapping original y ReconcileDue quedaron habilitados para la operación normal de dev.

## Nueva escalera por archivo y validación de reinicio · 19 de diciembre de 2026 UTC

Base de operación `0e56f30487f614478bc52e16ee15f2a47bf105ed` en dev. Se verificaron destino, simuladores, plantilla desplegada y aislamiento del lote cancelado, con 14 intenciones fuera del circuito y cuatro series congeladas. Al inicio las 12 colas estaban vacías y las 65 alarmas en OK. Se utilizaron cuatro series nuevas por nivel y otra para caja. La caja se cuenta por separado.

| Control | 100 | 500 antes de la pausa |
|---|---|---|
| Inicio del control tras enviar | 06:33:52 | 06:46:17 |
| Importación | 100 sin corte | 500 tras corte en 250 |
| Autorizadas en simulador | 100 | 107 |
| Recepciones distintas / totales del lote | 100 / 100 | 107 / 107 |
| Caja autorizada y p95 de admisión | 20, 610,94 ms | 20, 630,22 ms |
| Eventos contiguos y documentos | 955 para 120 | 1.799 para 520 |
| Segundos consecutivos de muestreo | 310 | 265 |

### Nivel 100

A las 06:39:47 se verificó el cierre. Los cuatro cursores llegaron a 26. Las tasas por serie fueron 0,1636, 0,2014, 0,1752 y 0,1736 recepciones por segundo. En recepción y consulta se observaron picos por segundo de 2 globales, 2 del emisor y 1 masiva. Se cotejaron 100 recepciones con sus evidencias. Hubo 476 transacciones FeedWrite sin conflictos observados, 498 mensajes enviados y 498 eliminados, cero missedDeliveries y cero throttles del reconciliador. ExpiredIntent pasó a ALARM a las 06:35:55 y volvió a OK a las 06:43:55. Se comprobó el drenaje y la normalización de alarmas antes de subir a 500.

### Nivel 500 y detención obligatoria

Se desplegó exclusivamente Stage 2. El único cambio en la plantilla fue la variable de corte del importador limitada al lote nuevo. Se observó un arranque frío, un checkpoint en 250 y dos lecturas de manifiesto desde el origen. Se cotejaron las huellas del lote y la intención IMPORT con el único InjectedFault autorizado. El importador alcanzó 500 sin nueva admisión.

A las 06:48:49 el consumidor de entregas registró WriteConflict en DELIVERY_AUTHORIZED, recepción 1 con RETRY. El control detectó la segunda señal de IntentConsumerFailure y pausó issue-bulk y ReconcileDue a las 06:49:35. La causa interna del conflicto no se puede atribuir a una escritura específica con ese registro. ExpiredIntent también estaba activa. La muestra de la parada registró 970 FeedWrite, cero conflictos de feed, cero descartes recursivos, cero errores o throttles de issue-bulk y cero ReconcileRecordFailure.

Al estabilizarse quedaron 107 AUTHORIZED, 2 NUMBER_CLAIMED y 391 ORDER_HOLD. Cursores 32, 25, 27 y 27. Las 500 filas coincidían con sus cabeceras y el último estado publicado coincidía en los 520 documentos sin grupos pendientes. Se retiró el corte mediante el despliegue exclusivo de la plantilla original. La comparación completa confirmó igualdad, UPDATE_COMPLETE, actualización correcta del importador y ausencia de la variable. Ambos controles seguían deshabilitados.

A las 06:53:18 la misma intención de entrega registró APPLIED en recepción 2 y quedó DONE. Se distinguió el envío preliminar del autorizado, ambos SENT. Se comprobó la referencia del proveedor simulado y el PDF autorizado. El reintento de entrega no requiere retransmisión fiscal. Con autorización específica se reanudó el mismo lote a las 06:54:27 sin otra admisión. El control conserva los dos fallos históricos y detiene ante uno nuevo. La pausa impide certificar la ventana continua de P-15.

### Segundo conflicto y observación del reintento bajo carga

A las 06:56:41 el consumidor registró WriteConflict en DELIVERY_INITIAL. El control de ensayo detuvo el consumidor masivo y la regla a las 06:57:40. Tras estabilizarse se contaron 255 AUTHORIZED, 1 NUMBER_CLAIMED, 1 SIGNED y 243 ORDER_HOLD. Las 255 recepciones eran distintas. Cursores 70, 66, 60 y 63. Las 500 filas coincidieron con sus cabeceras. Se verificaron 2.688 eventos contiguos para los 520 documentos sin diferencias de estado.

Para observar la recuperación bajo carga se cambió el monitor externo y se reanudó el mismo lote a las 07:01:00. Se dejó de pausar por WriteConflict identificado en DELIVERY_INITIAL o DELIVERY_AUTHORIZED. Se conservaron los controles sobre duplicados, DLQ, descartes recursivos, reconciliación, presión y consistencia. Es una variación de la condición de detención de [4d](../reviews/block-4d.md) para esta observación. No cambió el consumidor desplegado.

A las 07:01:11 la segunda intención pasó a APPLIED en recepción 2 y quedó DONE. Para ambos documentos se cotejaron las versiones de objetos. Hubo un intento y un resultado por entrega preliminar y otro par por entrega autorizada. En el primer caso el resultado autorizado ya existía a las 06:48:50. En el segundo, los resultados preliminar y autorizado existían a las 06:56:42 y 06:56:58 respectivamente. El reintento automático no creó otro par. Las intervenciones manuales se limitaron a los controles del ensayo, sin reenvío ni manipulación de mensajes.

### Resultado fiscal y reintentos de entrega

El lote cerró a las 07:07:10 UTC con 500 filas importadas y 500 AUTHORIZED. Se cotejaron las 500 filas con sus identificadores, los pares de solicitud y resultado y las llamadas del simulador. Hubo 500 recepciones para 500 claves distintas. Las cuatro series llegaron al turno 126. Las tasas por serie, contando las pausas entre el primer envío y el último resultado, fueron 0,1081, 0,1046, 0,1056 y 0,1047 por segundo. Las 20 facturas de caja también llegaron a AUTHORIZED. El historial sumó 4.155 eventos contiguos con identificadores distintos para 520 documentos, sin grupos pendientes.

Tras el cierre fiscal aún había cinco intenciones de entrega publicadas y vencidas. La lectura posterior del índice y de la tabla dio cero intenciones activas, sin intervención sobre los mensajes. En las 500 facturas se verificó exactamente una entrega autorizada SENT por documento. 211 tenían además el envío preliminar SENT y 289 solo el autorizado. Ningún registro marcó possibleDuplicate. La comprobación corresponde a proveedores simulados.

El muestreo empezó antes del control y continuó durante las transiciones. En el nivel de 100 cubrió de 06:33:23 a 06:38:32 UTC. Para 500 recogió 265, 223 y 509 segundos en tres tramos, de 06:45:54 a 06:50:18, de 06:54:05 a 06:57:47 y de 07:00:18 a 07:08:46 UTC, con ambos extremos incluidos. No se rellenaron los intervalos sin muestra. En los minutos de 06:45 inclusive a 07:08 exclusive, CloudWatch registró 104.265 unidades de lectura y 158.440 de escritura en tabla, 240 y 34.111 respectivamente en GSI_DUE. Son sumas de los puntos disponibles en dev, con tráfico de caja y verificación incluido. No equivalen a una factura de AWS. Faltan la ventana continua y la comparación completa con reposo y tarifas de [T4.27](T4.27.md).

Las 12 colas se observaron vacías al final del minuto 07:16 UTC. La alarma del importador volvió a OK después del drenaje. Se verificaron las 65 alarmas normales antes de iniciar la siguiente prueba. Se midieron 2.397 mensajes enviados y 2.397 eliminados en issue-bulk, cero missedDeliveries, cero throttles del reconciliador, 2.115 FeedWrite y cero conflictos de feed. Se cumplieron los umbrales de presión de BulkStep frente a la base de 100. Las muestras discontinuas cubrieron 493 recepciones y 489 consultas masivas, por lo que se mantuvo pendiente la validación de rendimiento continuo.

## Repetición continua de 500 · 19 de diciembre de 2026 UTC

### Alcance y control del entorno

En AWS dev con simuladores se comprobó la identidad por STS, el aislamiento del lote cancelado y la coincidencia de la plantilla de partida con el despliegue. Se usó un checkout limpio de `0e56f30487f614478bc52e16ee15f2a47bf105ed` para Stage 2 exclusivamente. Se descartó antes de desplegar una síntesis con distinto resumen del activo y se reutilizó el activo original. El cambio consistió en IMPORT_HALT_AT_ROW limitado al nuevo lote en la fila 250 y 20 metadatos locales aws:asset:path. Sin cambios de código ni IAM. Tras retirar el corte, la pila quedó UPDATE_COMPLETE, la actualización de la función en Successful y la plantilla desplegada idéntica a la inicial. Los cambios posteriores de herramientas y pruebas de #227 y #228 no se desplegaron como parte del ensayo.

Se usaron cuatro series nuevas de 125 documentos y caja separada. El muestreo independiente cubrió 1.134 segundos consecutivos de 07:54:40 a 08:13:33. La marca anterior a la solicitud fue 07:54:53 y a las 07:55:12 ya constaba la aceptación. El coordinador externo de caja falló al leer AUTHORIZED antes de que existiera el contador. Solo se reinició la coordinación, con una sesión de caja distinta de la del lote. No se repitió la admisión ni se interrumpieron el muestreo, el consumidor o la regla.

### Resultado observado

El importador registró un único fallo inyectado en la fila 250. Se verificaron ambas huellas del corte y se completaron las 500 filas. A las 08:08:55 ya había 500 AUTHORIZED. El cierre se registró a las 08:13:09. Las 500 recepciones correspondieron a 500 claves distintas según la evidencia y el simulador. Los cuatro turnos llegaron a 126 con tasas respectivas de 0,1761, 0,1761, 0,1708 y 0,1648 por segundo. Caja alcanzó 20 de 20 autorizadas con p95 de 696,35 ms. El historial tuvo 4.155 eventos contiguos y distintos para los 520 documentos, sin grupos pendientes.

Se mantuvo el ajuste del monitor externo descrito en el ensayo anterior. Dos conflictos de escritura de entrega pasaron a APPLIED en la segunda recepción de SQS, sin intervención. DELIVERY_AUTHORIZED pasó de conflicto a aplicada entre 08:03:27 y 08:08:00, y DELIVERY_INITIAL entre 08:08:35 y 08:13:05. Se observaron tres IntentConsumerFailure contando el corte, sin ReconcileRecordFailure, descartes recursivos ni conflictos de feed. Ninguna factura requirió reenvío fiscal manual. Las 500 tenían exactamente una entrega autorizada SENT. En 173 hubo además entrega preliminar SENT y en 327 solo la autorizada. Ninguna indicó possibleDuplicate.

### Consumo observado en CloudWatch

Sumas por minuto en ventanas UTC de 20 minutos con extremo final excluido. Se incluyen el sondeo, las verificaciones y el tráfico de caja. La segunda ventana termina antes del drenaje del importador.

| Medida | Referencia 07:28–07:48 | Carga 07:54–08:14 |
|---|---:|---:|
| Lectura y escritura de la tabla | 10.164 / 116 | 99.692 / 158.572 |
| Lectura y escritura de GSI_DUE | 320 / 10 | 336 / 34.332 |
| Invocaciones Lambda | 306 | 21.542 |
| Duración acumulada en segundos, redondeada | 22 | 3.967 |
| Errores y limitaciones de Lambda | 0 / 0 | 0 / 0 |
| Bytes entrantes en logs | 133.471 | 11.130.570 |
| Mensajes enviados, recibidos y eliminados en las colas | 0 / 0 / 0 | 4.328 / 4.365 / 4.327 |
| Recepciones vacías | 840 | 1.756 |

Los errores de procesamiento por registro se observan por separado de los errores de invocación. Los contadores de mensajes no miden solicitudes facturables. Falta conciliar consumo facturado, precios contratados, costos fijos y base ociosa según [T4.27](T4.27.md).

### Drenaje y estado final

ExpiredIntent estuvo en ALARM de 07:59:55 a 08:15:55 e ImportBacklog de 08:03:03 a 08:28:03. Después del cierre quedó un mensaje no visible del importador. Ambas alarmas volvieron a OK sin intervención. Se verificaron cero intenciones activas, las 12 colas vacías, las 65 alarmas en OK y las rutas de consumo y reconciliación habilitadas. No se purgaron colas ni se hizo redrive.

Se observaron 2.374 envíos y 2.374 eliminaciones en issue-bulk, cero missedDeliveries, cero throttles del reconciliador y 2.087 FeedWrite sin conflictos de feed. El control BulkStep.verify_pressure cumplió los umbrales frente a la base de 100. Los contadores de tráfico masivo cubrieron 500 llamadas a validarComprobante y 500 a autorizacionComprobante.

### Medición continua

Tras esperar la consolidación de CloudTrail, [la verificación de métricas](../../tests/integration/test_dev_batch_load.py) pasó con los 1.134 segundos consecutivos y solapamiento de caja y carga masiva. Se ejecutó la función _verify_metrics sobre la evidencia recogida por separado. El ensayo no fue una ejecución única de pytest. Se confirmó arranque en frío, reinicio en 250, dos inicios de lectura del manifiesto, una relectura y un máximo de tres registros masivos por segundo. Los picos observados de STS y SSM fueron de una llamada por segundo cada uno. Para ambas operaciones SOAP se observaron máximos de dos plazas de ambiente, dos de emisor y dos elegibles para masivo, con tasas máximas de dos por segundo en ambiente y emisor y una por segundo para masivo. El p95 de caja quedó por debajo de 1.000 ms.

El modelo de PUT estimaba 7.504 y la medición por versiones de origen contó 6.542, una diferencia de 962 por debajo del modelo. A la tarifa de referencia del ensayo, la partida PUT por mil documentos fue USD 0,06542 frente a USD 0,07504 modelados. Es un cálculo parcial sobre versiones observadas. No acredita el costo total ni equivale a una conciliación de facturación.
