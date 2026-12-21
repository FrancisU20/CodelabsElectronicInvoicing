# Autopublicación de consumidores de Stage 2

Propuesta para #202 · [Arquitectura §§7.3 y 8](../ARCHITECTURE_v3_4.md) · [Quinta revisión §6](../../reviews/stage-4-dev-recovery.md#6-correcciones-antes-de-otra-ventana)

## Decisión

Declarar en SELF_REDRIVING las únicas funciones con RecursiveLoop Allow. Se conservan reconciler, batch-importer y admission-sweeper. Se incluyen issue-interactive, issue-bulk y authorization-poller. Todo consumidor nuevo que publique en su propia cola debe entrar en la constante y en la prueba del conjunto exacto, con justificación de sus límites y su condición de salida. Las demás funciones mantienen la protección predeterminada.

## Motivo y límites

El despacho puede esperar cupo más tiempo que el permitido por la detección de recursión. Un diferimiento persistido cambia la versión y publica otro mensaje para la misma intención. El consumidor confirma el anterior. El sondeo también programa su siguiente ejecución. El identificador y la revisión protegen el efecto ante entregas repetidas.

El intento sin cupo espera 1–2 s con variación aleatoria. Las reservas de concurrencia son 4 para caja, 2 para masivo y 4 para autorización. El limitador conserva los cupos por ambiente y emisor. Una única intención de despacho activa por documento limita el trabajo simultáneo. Estos controles limitan el ritmo, pero una espera persistente puede seguir generando costo. Vigilar edad, profundidad, fallos y progreso por serie.

## Reentrega del mismo mensaje

Cuando falta el acuse, el consumidor reduce la visibilidad a 1–2 s para RETRY en las recepciones 1 y 2 y para PUBLICATION_PENDING solo en la 1. El límite de dos permite recuperar un conflicto tras SOAP aunque la publicación estuviera pendiente en la primera entrega. Si ya existe resultado, la finalización lo aplica sin repetir SOAP y libera ambos espacios por propietario.

Sin contador de recepción, ante una excepción o al superar el límite aplicable, se conserva la visibilidad de la cola. Al recibir `RETRY`, distinguir el progreso del consumidor de la confirmación de envío a la cola. Si `CLAIMED` pasa a `PUBLISHED` en la versión siguiente, conservar el mensaje. En una republicación, comprobar también que haya aumentado `publishCount` para identificar esa misma carrera. Un diferimiento persistido después de que venza la reserva de publicación puede avanzar la versión sin aumentar el contador y permite confirmar. No repetir el efecto dentro del mismo manejo de `RETRY`. La política de DLQ se mantiene.

## Alternativas y reversión

Usar visibilidad para cada espera de cupo agotaría las recepciones. Depender del reconciliador demoraría minutos la espera de §8. La modificación manual de Lambda produciría deriva. La reversión conserva el esquema y requiere mantener detenidas las entradas de recuperación según la quinta revisión §7. La eficacia en dev requiere medir los descartes antes y después.
