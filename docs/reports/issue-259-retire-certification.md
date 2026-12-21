# T5.17 · Retiro de certificación en producción

## Causa y decisión

El [ADR 013](../architecture/decisions/dev_celcer.md) trasladó las pruebas fiscales a dev y reservó la baja física para una intervención posterior. El ensamblado aún construía dos pilas de certificación, el procedimiento SSO seguía admitiéndolas y el despachador seleccionaba las dos bases. El paquete actual excluye la aplicación retirada y rechaza su audiencia. La cuenta de evidencia conserva los destinos protegidos.

## Cambios e invariantes

La composición histórica queda en pruebas limitadas a tres cuentas ficticias. La política de bootstrap de producción excluye el almacenamiento, la réplica y la tabla de certificación. El rol de GitHub generado solo consulta la versión del bootstrap. El despachador comprueba identidad o procedencia del build. Se retiraron la delegación y la ejecución automática. El nombre fiscal CERTIFICATION sigue siendo necesario para Celcer. Se conserva el aislamiento del invariante 7.

## Verificación

La pila de ejecución preexistente tenía 53 alarmas y acumuló 14.400 invocaciones del conciliador en la ventana de 48 horas con cero solicitudes a la API. Se comprobaron 12 colas vacías, cero filas y cero versiones o marcadores en cuatro depósitos de origen y dos de evidencia. La pila de ejecución llegó a DELETE_COMPLETE. CloudFormation perdió visibilidad de seis conexiones ya eliminadas. Se verificó ResourceNotFound por identificador antes de excluirlas del reintento. La base quedó sin importadores y llegó a DELETE_COMPLETE. Se retiraron el pool sin usuarios, la tabla vacía, los depósitos de origen vacíos, tres parámetros sin consumidores y siete políticas exclusivas. El rol compartido conserva su relación de confianza. Los detalles de la baja se mantienen en el expediente privado.

Las pruebas de delegación y despliegue se sustituyeron por controles de solo lectura y ausencia de despliegue por decisión del titular. La prueba de producción exige ausencia de ambas pilas. La cobertura histórica de permisos se ejecuta en el montaje sintético.

```text
All checks passed!
1017 files already formatted
Success: no issues found in 497 source files
Success: no issues found in 784 source files
pytest (unit): 1903 pruebas
```

La síntesis de entrega genera seis plantillas y ninguna pila de certificación en ProdStage. El filtro de manifiesto del procedimiento aceptó el paquete nuevo y rechazó el mixto anterior antes de preparar un cambio. Las integraciones de AWS se excluyen de la suite. El inventario de operación es independiente.

## Segunda comprobación de residuos

En la región operativa, las 17 funciones de dev correspondían a Celcer y las 19 de producción a ambiente 2. Se comprobaron 41 alarmas en OK en dev y 63 en producción. Son recuentos de esa revisión, no cantidades que haya que aprovisionar. La antigua pila de dev conservaba únicamente la auditoría regional. En producción se retiraron los cuatro grupos de registros de certificación, cinco plantillas y un paquete de despliegue. Se preservaron los recursos compartidos y los destinos de evidencia. El servicio rechazó la eliminación manual de la copia automática vacía. Las claves en baja y el vencimiento de esa copia siguen sus plazos administrados.

## Retorno y preguntas

No reinstalar la aplicación duplicada desde paquetes anteriores. Ante una discrepancia detener la publicación y revisar el ensamblado de ambiente 2. Sin preguntas de arquitectura abiertas para este retiro.
