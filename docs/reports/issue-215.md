# #215 · Primera implementación de custodia de firma

## Alcance

[Decisión de custodia](../architecture/decisions/signing_custody.md) y [trazabilidad](../architecture/TRACEABILITY.md). Se conserva la modalidad y versión elegida por el emisor al admitir, recuperar y materializar filas. Las anulaciones y reentregas comparten el registro de admisión sin recibir privilegios de firma. El firmante gestionado rechaza políticas desconocidas, incompletas, delegadas o distintas de la fijada. El XML verificado se compara con el contenido original canonicalizado. El archivo firmado existente conserva su semántica de recuperación.

## Verificación local

- Guard sin hallazgos. Ruff sin errores y 877 archivos con formato correcto.
- Mypy sin errores en 458 archivos de src y 698 archivos con el control estricto sobre src, infra, simulators y tests.
- 1.337 pruebas aprobadas con el perfil local que excluye integración.
- Tres mutaciones detectadas en copias independientes con ejecución base y excepción de control. Se retiró por separado la comprobación de política vigente antes de acceder al certificado, la igualdad de contenido firmado y el cotejo de custodia en restauración.
- La revisión independiente reprodujo la activación de una reserva restaurada con política diferente. Las pruebas de factura y lote fallaron antes de la corrección y pasaron al cotejar el encabezado contra la evidencia original.

## Límites y seguimiento

La firma del cliente permanece cerrada a nuevas admisiones. Faltan el alta y renovación por API, el conector, los permisos y el proceso para cambiar de custodio. Una solicitud que ya leyó el perfil anterior puede quedar bloqueada en firma si se modifica la política durante la admisión. Impedir esa carrera y probarla antes de habilitar cambios en perfiles. No editar perfiles en caliente.

Sin despliegue, prueba de capacidad, certificación fiscal ni medición de costos en AWS. Sin certificados reales. El cierre de #215 queda pendiente.
