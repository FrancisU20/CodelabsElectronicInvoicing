# Recuperación aislada del ensayo retirado

El [ADR 013](dev_celcer.md#mapa-operativo) retiró el origen, las copias, los simuladores y el transporte de ensayo en dev. Las pruebas sintéticas se ejecutan en local o CI aislada. El perfil de pruebas no es una plantilla de despliegue.

Para una recuperación real rige el [procedimiento de Operaciones](../../runbooks/restore.md). Mantener la identificación física del origen y del destino, la generación nueva incluso al volver, el drenaje de efectos y la verificación transaccional de los escritores. No dirigir el ensayo a la API, colas, tabla ni proveedores activos.

## Aprobaciones exclusivas del titular

El custodio externo pertenecía al ensayo retirado. El [ADR 015](production_pilot.md) asigna la custodia del piloto a Codelabs. Mantener las aprobaciones por ejecución, la separación de funciones y los controles de procedencia.
