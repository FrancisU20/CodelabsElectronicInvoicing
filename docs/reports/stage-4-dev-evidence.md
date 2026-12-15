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
