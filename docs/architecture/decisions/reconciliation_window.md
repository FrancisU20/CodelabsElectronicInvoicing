# T4.21 · Recorrido acotado de vencimientos

Decisión actualizada por [H-R9, cuarta revisión §6](../../reviews/stage-4-dev-recovery.md#6-solución-recomendada-h-r9). Responsable del servicio de facturación. Aplican §7.1 y el índice de vencimientos del Anexo 02.

El disparador reparte los 16 shards y dos modos entre cuatro grupos. Cada posición procesa como máximo cuatro páginas por minuto. La clave RECONCILE# por ambiente conserva 32 posiciones independientes en la tabla existente sin atributos del índice. Solo el reconciliador puede leerlas y actualizarlas en transacciones. No hay índice ni disparador adicional.

Un arrendamiento de 60 segundos y una versión evitan que dos propietarios avancen la misma posición. Se guarda la posición completa solo tras procesar cada página. Tras una interrupción, los efectos se pueden repetir con las protecciones de identidad y versión existentes. Una ejecución tardía no puede confirmar por encima del propietario siguiente. Las páginas comparten el horizonte original. Al llegar al fin vuelve a abrirse el horizonte en la siguiente pasada. Un evento anterior solo identifica el modo y el shard, su cursor no reemplaza el guardado.

Los trabajos de prioridad interactiva se atienden antes de los masivos dentro de la página, sin saltarse registros. En WORK, un error de registro emite ReconcileRecordFailure y deja la clave vencida para otra pasada. El checkpoint avanza tras visitar el resto de la página. Los fallos de consulta o de persistencia siguen impidiendo avanzar. Antes de desplegar comprobar duración por página, antigüedad de admisiones y supresiones con el volumen objetivo. Revertir al consumidor anterior deja las posiciones fuera del índice. Congelar y revisar las posiciones antes de retomar una versión nueva tras una reversión.

## Grupos y presupuesto de ejecución

Cada minuto se emite un evento por grupo. La reserva de seis deja dos plazas adicionales para el programador y solapamientos. El índice de WORK va de 0 a 15 y el de WATCH de 16 a 31. El resto de dividir el índice por RECONCILE_FANOUT identifica al grupo. El tamaño permitido va de uno a 32 grupos. Dentro de cada grupo se visita WORK antes de WATCH. En cada subconjunto no vacío se rota el inicio según el minuto UTC módulo su longitud. Esta rotación avanza una posición por minuto. El presupuesto reserva a WATCH al menos 10 s por grupo y minuto. WORK deja de iniciar posiciones y páginas a los 30 s. WATCH puede empezar antes si WORK termina y mantiene el plazo de 40 s. Una página de WORK en curso al llegar al corte puede consumir parte de la reserva.

Cada grupo dispone de 40 segundos para iniciar posiciones y páginas. Si el plazo vence durante una página, se termina la página, se guarda el cursor y se libera el lease. Una excepción de posición se registra como reconcile_position_failure con ReconcileRecordFailure y permite continuar el grupo, salvo InjectedFault. El resumen reconcile_group informa grupo, posiciones visitadas, diferidas, fallidas y páginas devueltas. Las posiciones sin iniciar incrementan ReconcilePositionDeferred. Las posiciones vacías pueden no dejar checkpoint.

Se conservan los eventos anteriores de un solo shard. Para revertir, pausar la programación y drenar primero los eventos de grupo, que la versión anterior no reconoce. La edad máxima asíncrona sigue siendo 300 s. Las limitaciones, la edad asíncrona y los diferimientos se consultan como métricas. En producción avisan los trabajos fallidos, los comprobantes atascados y la detención del conciliador (arquitectura §11).

Reevaluar la alternativa C (SQS y concurrencia máxima del consumidor) ante diferimientos sostenidos en la escalera, demanda superior a 1.600 claves por minuto y modo, más de 32 shards o necesidad de reparto por emisor. La equidad entre emisores queda en H-R10.

## Reparación operativa de una versión no escalar

Si la versión es una lista o un mapa, la condición de igualdad del puerto no puede proteger una sustitución. La posición registra `ReconcileRecordFailure`, falla y deja intacto el checkpoint. El grupo sigue con las demás posiciones. Con la alarma activa, Operaciones detiene el modo afectado, espera el drenaje de sus invocaciones, identifica el ambiente y el shard y conserva evidencia sanitizada del incidente. Tras verificar la versión anómala, elimina únicamente el ítem con PK `RECONCILE#<env>` y SK `<MODE>#<nn>`. No se eliminan claves vencidas, intenciones ni mensajes. Al reanudar el modo la siguiente pasada comienza desde el principio sin perder registros. Comprobar el avance del cursor, el retorno de la alarma a OK y la cola de errores. Investigar el origen de la escritura anómala.

## Separación de carriles en dev Celcer

Para #259, el candidato de dev Celcer sigue leyendo las particiones anteriores. Las nuevas escrituras de vencimientos de lote y de sus filas usan el sufijo B00 a B15 en el mismo GSI. La tabla conserva por separado `WORK#Bnn` y `WATCH#Bnn`, con su versión, horizonte y cursor. Son hasta 64 posiciones entre los dos carriles. Se mantienen el disparador y la rotación de grupos. El evento anterior conserva su alcance original.

En una ejecución de 40 s los plazos para iniciar páginas de WORK son 15 s en el carril original y 30 s en masivo. WATCH dispone de plazos a los 35 y 40 s. Se aprovecha el tiempo sobrante del grupo anterior. Una página en curso puede consumir parte del presupuesto siguiente. Una posición con fallo conserva su etiqueta de carril y el grupo sigue con las demás.

Cada posición conserva el máximo de cuatro páginas de 25 claves. En WORK masivo, si el primer cursor tiene al menos 60 s de atraso, la segunda consulta toma una página descendente de los últimos 120 s hasta el instante actual. Se omiten claves ya vistas en esa ronda. El cursor persistente solo avanza en sentido ascendente con su horizonte original. Al alcanzar el plazo en el sondeo se libera el arrendamiento bajo la versión vigente. Los fallos conservan la repetición idempotente.

La consulta reciente permite descubrir trabajo nuevo detrás de 10.000 pendientes antiguos. Si otras 25 claves más recientes agotan la página, ese documento puede seguir esperando el recorrido ascendente. Con empates la elección depende del orden del índice. H-R10 y #197 siguen abiertos para medir y resolver la espera por emisor bajo presión continua. La reversión debe conservar ambos lectores hasta vaciar también las fechas futuras del carril B.

## Reserva por empresa en las posiciones masivas · H-R10

En dev con el mapa de [ADR 014](multi_issuer_capacity.md#recuperación-por-empresa-en-dev--197) habilitado, el escritor transforma el segmento original `nn` en `B[grupo + 4 × (nn módulo 4)]` con dos dígitos. Por ejemplo, al grupo 1 corresponden B01, B05, B09 y B13. WORK elige el grupo por el resto de dividir la posición por cuatro. WATCH añade 16 antes de dividir y conserva el mismo grupo. Dos empresas asignadas a grupos distintos dejan de competir por la primera página y por el plazo de esa invocación masiva. Cuatro bloques contiguos habrían compartido las cuatro invocaciones.

La admisión, la cabecera de lote, las intenciones de importación y de fila y los plazos de rechazo usan la identidad ya disponible al escribir. En la activación se comprueba también el emisor de la cabecera. El cálculo es local y conserva la forma de los cursores. El índice y la ruta interactiva permanecen iguales. Cada grupo todavía comparte su tiempo con las posiciones previas y de caja.

Los vencimientos existentes se leen en la partición donde se escribieron. Mantener los lectores durante el cambio y la reversión. Eliminar la asignación devuelve la distribución previa a las escrituras futuras. No reutilizar una posición mientras existan fechas futuras, correcciones pendientes o recuperaciones abiertas del titular anterior. La medición de dos minutos requiere ausencia de mezcla previa, invocaciones disponibles y capacidad suficiente del propio emisor. Ver [ensayo de #197](../../reports/issue-259-dev-isolation.md#recuperación-con-grupos-reservados).

## Lectura de controles por grupo en dev Celcer

Cada invocación de grupo consulta una vez la partición de controles del ambiente con lectura fuerte. El intervalo abarca desde `WATCH#00` hasta `WORK#B15` y admite 64 posiciones. El lector se crea dentro de la invocación y se usa solo durante el mismo minuto. Una página incompleta o un error genera `ReconcileRecordFailure` y conserva las lecturas individuales. Los eventos anteriores de una posición siguen leyendo su propia clave.

Una posición con arrendamiento registrado se vuelve a leer antes de decidir si está disponible. Las escrituras siguen condicionadas por versión. Ante un conflicto al adquirir, se comprueba la posición individualmente una sola vez dentro del minuto y del plazo, descontando la consulta inicial del presupuesto de cuatro páginas. La visita comienza tras la adquisición. Si un competidor ya completó ese minuto, la segunda lectura evita repetirlo.

WORK y WATCH conservan consultas independientes a `GSI_DUE`. Una posición sin trabajo vencido puede tener admisiones futuras que requieren vigilancia. El optimizador no cambia los plazos de 15, 30, 35 y 40 segundos, los grupos ni la cadencia de ejecución. Otorgar primero al conciliador de dev Celcer la consulta de `RECONCILE#CERTIFICATION` y después actualizar el código. Para revertir, restaurar el paquete anterior antes de retirar el permiso.
