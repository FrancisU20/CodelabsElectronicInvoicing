# A5 · Publicación del historial por emisor en dev

La medición de [#175](../../reports/stage-4-dev-evidence.md) superó 300 conflictos por mil escrituras. Para el simulador retirado de dev con `invoicing:deferredFeed=dev`, esta decisión modifica la simultaneidad de publicación de [§4.1, §6.1 y §7.3](../ARCHITECTURE_v3_4.md). Celcer y producción mantienen la escritura síncrona. No activar este contexto en AWS.

Cada transición guarda el estado, los contadores aplicables, un grupo inmutable de uno o dos eventos y el puntero por documento en una transacción. La activación mantiene la frontera COMMITTED. El puntero se compara al escribir y ordena el grupo después de ambos predecesores aunque retroceda el reloj. Los pendientes carecen de TTL. Los punteros permanecen con el documento. No se copian XML ni datos del comprador.

GET de documento puede anticiparse a /changes y al snapshot. El orden entre documentos independientes es el de publicación. Se mantienen la causalidad de cada documento, la adyacencia de los pares y el cursor contiguo por emisor y ambiente. El snapshot refleja el último estado fiscal publicado. Los avisos de entrega no lo sustituyen.

El publicador de Streams intenta un bloque por partición. GSI_DUE permite recuperar pendientes desde un minuto después, sujeto a la frecuencia del reconciliador y a la propagación del índice. No se garantiza un máximo de latencia. WRITER se adquiere por 15 segundos antes de leer HEAD. La consulta fuerte puede omitir un predecesor concurrente. En tal caso se verifica por clave y se corta el bloque si sigue pendiente. La transacción comprueba propietario, vencimiento registrado, generación y secuencia, asigna SEQ, actualiza snapshots, retira grupos y libera WRITER. Una sustitución del propietario invalida al anterior. El TTL de eventos empieza al publicar.

Se reservan dos acciones para HEAD y WRITER y hasta tres por grupo simple o cinco por par. Con 100 acciones caben 32 grupos simples. El límite de 4 MiB se mantiene con los campos acotados del evento. El coste incluye escrituras de punteros y grupos, consultas, índice y avisos de Streams. Los conflictos de adquisición de WRITER no cuentan como conflictos de HEAD. Hay que medir también pendientes, antigüedad y convergencia.

## Cambio de modo y recuperación

Congelar la entrada y los productores, comprobar que no hay invocaciones antiguas en curso y verificar el aislamiento del ensayo cancelado. Instalar con productores detenidos. Verificar permisos, proyección y reparación antes de abrir tráfico. Evitar versiones mixtas aun durante la reversión. Ante error bloquear nuevas escrituras y drenar con el proyector vigente. Verificar por lectura fuerte que no quedan grupos ni escritores y cotejar el historial antes de volver al modo síncrono. Si falla el drenaje mantener el aislamiento.

Una restauración con grupos pendientes en destino se bloquea antes de rotar la generación. Proyectar en aislamiento y repetir la validación antes del replay. Nunca apuntar productores al destino pendiente. Este procedimiento no autoriza una restauración ni un despliegue.
