# T4.21 · Recorrido acotado de vencimientos

Propuesta para revisión. Responsable del servicio de facturación. Aplican §7.1 y el índice de vencimientos del Anexo 02.

El disparador conserva los 16 shards y dos modos. Se sustituye la cadena de invocaciones de continuación por un máximo de cuatro páginas por invocación. La clave RECONCILE# por ambiente conserva 32 posiciones independientes en la tabla existente sin atributos del índice. Solo el reconciliador puede leerlas y actualizarlas en transacciones. No hay índice ni disparador adicional.

Un arrendamiento de 60 segundos y una versión evitan que dos propietarios avancen la misma posición. Se guarda la posición completa solo tras procesar cada página. Tras una interrupción, los efectos se pueden repetir con las protecciones de identidad y versión existentes. Una ejecución tardía no puede confirmar por encima del propietario siguiente. Las páginas comparten el horizonte original. Al llegar al fin vuelve a abrirse el horizonte en la siguiente pasada. Un evento anterior solo identifica el modo y el shard, su cursor no reemplaza el guardado.

Los trabajos de prioridad interactiva se atienden antes de los masivos dentro de la página, sin saltarse registros. En WORK, un error de registro emite ReconcileRecordFailure y deja la clave vencida para otra pasada. El checkpoint avanza tras visitar el resto de la página. Los fallos de consulta o de persistencia siguen impidiendo avanzar. Antes de desplegar comprobar duración por página, antigüedad de admisiones y supresiones con el volumen objetivo. Revertir al consumidor anterior deja las posiciones fuera del índice. Congelar y revisar las posiciones antes de retomar una versión nueva tras una reversión.

## Reparación operativa de una versión no escalar

Si la versión es una lista o un mapa, la condición de igualdad del puerto no puede proteger una sustitución. La ejecución registra `ReconcileRecordFailure`, falla y deja intacto el checkpoint. Con la alarma activa, Operaciones detiene el modo afectado, espera el drenaje de sus invocaciones, identifica el ambiente y el shard y conserva evidencia sanitizada del incidente. Tras verificar la versión anómala, elimina únicamente el ítem con PK `RECONCILE#<env>` y SK `<MODE>#<nn>`. No se eliminan claves vencidas, intenciones ni mensajes. Al reanudar el modo la siguiente pasada comienza desde el principio sin perder registros. Comprobar el avance del cursor, el retorno de la alarma a OK y la cola de errores. Investigar el origen de la escritura anómala.
