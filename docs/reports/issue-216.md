# #216 · Barrido diario de admisiones en dev

## Diagnóstico

CloudWatch registró seis errores en dos ciclos del barrido de dev. El adaptador S3 del paquete desplegado coincide con el de la base 9c09965. En Python 3.12, la definición de `read_page` evaluaba `ListObjectVersionsOutputTypeDef` aunque el tipo solo se importa bajo `TYPE_CHECKING`. La excepción interrumpía la lectura antes de solicitar la primera página.

## Cambio

En `S3ObjectStore.versions` se aplaza la evaluación de la anotación de retorno con comillas, siguiendo el contrato del constructor. Se mantienen los marcadores, permisos y reglas de retención. La corrección no modifica el contenido de las colas.

## Evidencia local

- Python 3.12.16 reprodujo el `NameError` en la línea 161 con la prueba nueva antes del cambio. Después pasó con dos versiones de la misma clave repartidas entre dos páginas, cursor inicial y continuación por clave y versión.
- Guard sin hallazgos. Ruff sin errores y 874 archivos con formato correcto. Mypy sin errores en 456 archivos de src y 696 con el perfil estricto completo.
- QA local con exclusión de integración aprobó 1.327 pruebas. La revisión independiente confirmó la reproducción y la corrección.
- Sin despliegue ni ejecución del barrido real. La validación operativa queda pendiente de un ciclo diario de dev con la revisión corregida. Verificar invocaciones, errores y métricas de retención antes de cerrar el incidente.
