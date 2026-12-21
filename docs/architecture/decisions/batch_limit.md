# Límite de admisión por lote

El límite del producto para cada lote nuevo es de 500 comprobantes tanto en línea como por archivo. Rigen también los límites menores, incluidos 5 MiB en línea, 256 MiB por archivo y 1 MiB por línea. El cliente debe dividir cargas mayores en lotes con identificadores propios.

Admisión devuelve `400 INVALID_REQUEST` antes de copiar el manifiesto, crear el anclaje o tomar una reserva nueva. Un anclaje sin decisión no prueba aceptación. Una repetición conserva las reglas de identidad, conflicto y decisión originales. La lectura para reconstruir la huella de manifiestos históricos y restaurarlos conserva el máximo de 10.000. El importador usa la versión y el total persistidos. La reversión del código permitiría otra vez admisiones mayores y requiere controlar el ingreso.

En local o CI aislada, P-15 requiere primero un lote distinto de 100 cerrado, con conteos finales y colas drenadas. Después se ensayan 500 con cuatro series nuevas, caja independiente y corte en 250. Se mantienen las demás mediciones de T4.17. Los umbrales de alarmas y el tamaño de las pruebas de solicitudes individuales concurrentes permanecen independientes del contrato. La aceptación no acredita capacidad para 10.000 ni habilita producción.

El ensayo anterior de 10.000 se canceló y retiró. No recuperar sus datos ni enviarlos a Celcer. El límite de admisión no autoriza pruebas de volumen contra el SRI, ni siquiera fraccionadas. No puede servir de predecesor ni reanudarse.
