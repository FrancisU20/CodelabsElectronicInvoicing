# #175 · Secuenciación por emisor y ambiente en dev

## Resumen

El [corte de 500](stage-4-dev-evidence.md) activó A5 con 391,38 conflictos por mil escrituras. Los productores conservan el cambio de estado y su evento en la misma transacción. El publicador del stream o el reconciliador asigna la secuencia pública después. La opción está apagada por defecto.

## Archivos

| Área | Cambio |
|---|---|
| document_effects, feed, StateStore | Grupos pendientes, punteros por documento y publicación común |
| outbox, due_reconciler, runtime | Proyección inmediata y reparación de avisos perdidos |
| table_restore | Detención con pendientes antes de validar el destino |
| stage2_permissions, state_access | Activación y permisos por partición solo en dev |

## Invariantes de AGENTS.md tocados

| # | Garantía | Prueba |
|---|---|---|
| 1, 13 | El cambio comparte transacción con el pendiente. El puntero rechaza escrituras obsoletas y la eliminación condicional evita republicar | test_feed_sequencer |
| 7, 10 | Ambiente y emisor en la partición. Los campos se limitan a los del historial y sus referencias | test_stage2, test_feed_sequencer |
| 9, 11 | HEAD condicionado por secuencia y generación. Sin TTL para grupos ni punteros. Bloqueo de restauración con pendientes | test_feed_sequencer, test_restore_table |

## Pruebas

P-11 parcial. Sin ejecución de P-15 sobre esta revisión. Guard sin hallazgos. Ruff check pasó, Ruff format verificó 911 archivos y mypy estricto pasó en 724 archivos de src, infra, simulators y tests. El perfil local con pytest sin integración pasó 1.377 pruebas. Se corrigieron y volvieron a comprobar dos hallazgos de revisión, lectura de HEAD antes del bloqueo y restauración con pendientes.

Cada mutación partió de una copia limpia del árbol preparado. El caso seleccionado pasó antes del cambio y falló después.

| Mutación | Detección |
|---|---|
| Omitir lectura de predecesor fuera de página | Orden de publicación |
| Subir el presupuesto a 102 acciones | Par indivisible al final del bloque |
| Omitir propietario en la liberación | Sustitución de escritor |
| Omitir generación en HEAD | Rotación concurrente |
| Desactivar reparación por índice | Recuperación sin aviso |
| Validar destino con pendientes | Bloqueo de restauración |
| Eliminar condición sobre el puntero | Rechazo del competidor obsoleto |

En memoria se prepararon 500 transacciones para documentos independientes antes de confirmar cualquiera. Sin reintentos, el modo síncrono confirmó una y A5 confirmó 500. La proyección produjo 15 bloques de 32 y uno de 20, con 500 documentos distintos y secuencias de 1 a 500. Esta intercalación artificial comprueba la dependencia de HEAD. No estima capacidad de AWS.

## Desviaciones de la arquitectura

El [ADR](../architecture/decisions/feed_sequencing.md) precisa el desfase observable y el orden. El bloque reserva espacio para snapshots, retirada de grupos y control del escritor. Se conservan los límites transaccionales.

La síntesis local con custodia y A5 frente a la plantilla verificada de dev cambia en Stage 2 el código de 20 funciones, nueve configuraciones DEFERRED_FEED y nueve políticas de tabla. Los productores escriben pendientes y los dos proyectores pueden publicar y retirar grupos. Se reemplaza la versión del mapper y cambia el destino de su alias. Sin cambios en Foundation, OIDC, simuladores, colas ni mappings.

## Preguntas para el arquitecto

Ninguna pendiente para el código. Validar en dev el retraso de publicación, la convergencia y el coste de reparación.

## Pendiente para Francisco

Autorizar por separado la activación con los permisos descritos y el cambio de modo en aislamiento. El ensayo de 500 permanece pausado. Validar el diff vivo antes de cualquier operación.
