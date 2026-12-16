# T4.21 · Recorrido acotado de vencimientos

Decisión actualizada por [H-R9, cuarta revisión §6](../../reviews/stage-4-dev-recovery.md#6-solución-recomendada-h-r9). Responsable del servicio de facturación. Aplican §7.1 y el índice de vencimientos del Anexo 02.

El disparador reparte los 16 shards y dos modos entre cuatro grupos. Cada posición procesa como máximo cuatro páginas por minuto. La clave RECONCILE# por ambiente conserva 32 posiciones independientes en la tabla existente sin atributos del índice. Solo el reconciliador puede leerlas y actualizarlas en transacciones. No hay índice ni disparador adicional.

Un arrendamiento de 60 segundos y una versión evitan que dos propietarios avancen la misma posición. Se guarda la posición completa solo tras procesar cada página. Tras una interrupción, los efectos se pueden repetir con las protecciones de identidad y versión existentes. Una ejecución tardía no puede confirmar por encima del propietario siguiente. Las páginas comparten el horizonte original. Al llegar al fin vuelve a abrirse el horizonte en la siguiente pasada. Un evento anterior solo identifica el modo y el shard, su cursor no reemplaza el guardado.

Los trabajos de prioridad interactiva se atienden antes de los masivos dentro de la página, sin saltarse registros. En WORK, un error de registro emite ReconcileRecordFailure y deja la clave vencida para otra pasada. El checkpoint avanza tras visitar el resto de la página. Los fallos de consulta o de persistencia siguen impidiendo avanzar. Antes de desplegar comprobar duración por página, antigüedad de admisiones y supresiones con el volumen objetivo. Revertir al consumidor anterior deja las posiciones fuera del índice. Congelar y revisar las posiciones antes de retomar una versión nueva tras una reversión.

## Grupos y presupuesto de ejecución

Cada minuto se emite un evento por grupo. La reserva de seis deja dos plazas adicionales para el programador y solapamientos. El índice de WORK va de 0 a 15 y el de WATCH de 16 a 31. El resto de dividir el índice por RECONCILE_FANOUT identifica al grupo. El tamaño permitido va de uno a 32 grupos. Dentro de cada grupo se visita WORK antes de WATCH. En cada subconjunto no vacío se rota el inicio según el minuto UTC módulo su longitud. Esta rotación avanza una posición por minuto. El presupuesto reserva a WATCH al menos 10 s por grupo y minuto. WORK deja de iniciar posiciones y páginas a los 30 s. WATCH puede empezar antes si WORK termina y mantiene el plazo de 40 s. Una página de WORK en curso al llegar al corte puede consumir parte de la reserva.

Cada grupo dispone de 40 segundos para iniciar posiciones y páginas. Si el plazo vence durante una página, se termina la página, se guarda el cursor y se libera el lease. Una excepción de posición se registra como reconcile_position_failure con ReconcileRecordFailure y permite continuar el grupo, salvo InjectedFault. El resumen reconcile_group informa grupo, posiciones visitadas, diferidas, fallidas y páginas devueltas. Las posiciones sin iniciar incrementan ReconcilePositionDeferred. Las posiciones vacías pueden no dejar checkpoint.

Se conservan los eventos anteriores de un solo shard. Para revertir, pausar la programación y drenar primero los eventos de grupo, que la versión anterior no reconoce. La edad máxima asíncrona sigue siendo 300 s. Alertar ante throttles, edad superior a 60 s durante dos periodos de un minuto o diferimientos durante tres.

Reevaluar la alternativa C (SQS y concurrencia máxima del consumidor) ante diferimientos sostenidos en la escalera, demanda superior a 1.600 claves por minuto y modo, más de 32 shards o necesidad de reparto por emisor. La equidad entre emisores queda en H-R10.

## Reparación operativa de una versión no escalar

Si la versión es una lista o un mapa, la condición de igualdad del puerto no puede proteger una sustitución. La posición registra `ReconcileRecordFailure`, falla y deja intacto el checkpoint. El grupo sigue con las demás posiciones. Con la alarma activa, Operaciones detiene el modo afectado, espera el drenaje de sus invocaciones, identifica el ambiente y el shard y conserva evidencia sanitizada del incidente. Tras verificar la versión anómala, elimina únicamente el ítem con PK `RECONCILE#<env>` y SK `<MODE>#<nn>`. No se eliminan claves vencidas, intenciones ni mensajes. Al reanudar el modo la siguiente pasada comienza desde el principio sin perder registros. Comprobar el avance del cursor, el retorno de la alarma a OK y la cola de errores. Investigar el origen de la escritura anómala.
