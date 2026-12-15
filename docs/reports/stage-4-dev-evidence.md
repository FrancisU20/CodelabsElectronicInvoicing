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
