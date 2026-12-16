# WATCH · Aislamiento por admisión

Seguimiento de [N1](../reviews/block-4d.md#hallazgos-y-observaciones-nuevos) y #153. Puerta antes de producción multicliente. La rama depende de #182. El cambio propio se revisa desde `c1c7464`.

La composición de WATCH usa la misma función de aislamiento que WORK y el barrido. Un fallo de lectura no cancela la página ni elimina el registro pendiente. El siguiente ciclo vuelve a considerar las claves vencidas. No cambia la consulta del shard, el checkpoint ni la propagación de interrupciones simuladas. Se conserva el invariante 10 mediante la huella de clave y la clase de excepción sin mensaje ni datos de admisión.

## Evidencia

`test_watch_page_isolates_a_failing_admission` falla antes de la corrección al leer la segunda admisión. Con el aislamiento se consultan las tres en orden y se registra una única `ReconcileRecordFailure`. Las doce pruebas del módulo pasaron como control positivo en una copia aislada, sin caché ni bytecode, con importación comprobada. Sustituir el aislamiento por una llamada directa hizo fallar la prueba nueva.

## Preguntas para el arquitecto

¿El uso del mismo aislamiento en WATCH, WORK y el barrido cubre N1 sin alterar los límites de una pasada?
