# #115 · Admisión masiva en dev

## Alcance

[Decisión y reversión](../architecture/decisions/batch_limit.md). El servicio distingue una admisión nueva de una repetición histórica antes de aplicar el máximo. P-15 en dev exige un predecesor cerrado de 100 y reinicio en 250 sobre 500. Dos pruebas cambian únicamente el valor esperado de la configuración del corte. Se conserva la prueba del generador de 10.000.

## Evidencia

El ensayo sintético de frontera acepta 500, rechaza 501 sin nuevas escrituras con y sin anclaje previo, y recupera la respuesta de un manifiesto histórico de 501 por ambas claves tras reconstruir el estado. La prueba en memoria no demuestra capacidad en AWS. La aceptación operativa queda pendiente de evidencia separada.
