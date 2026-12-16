# Etapa 4 · Verificación en dev del 15 de diciembre de 2026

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
