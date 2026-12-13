# Generador privado de RIDE

## Decisión

La Lambda de correo conserva la selección de variante y el diario. Invoca de forma síncrona a un generador privado por ambiente con el identificador, emisor, revisión y referencia versionada al XML firmado. El generador comprueba el ámbito de la referencia y el digest. Deriva la clave original del RIDE, archiva con escritura condicional y devuelve el objeto y su versión.

El generador lee `signed/` y lee o escribe en `delivered/` del bucket fiscal propio. El rol del worker invoca el ARN exacto. El generador carece de permisos de DynamoDB, cola y proveedores de correo. La entrega y la descarga conservan sus referencias y variantes existentes.

## Despliegue

Crear el generador y su permiso de invocación antes de cambiar el worker. La escritura histórica del worker en `delivered/` queda disponible para revertir el despliegue hasta confirmar la prueba en dev. Retirar ese permiso después de comprobar ambas variantes y la entrega física. La reversión utiliza la misma clave y los mismos objetos archivados.

[Issue 27](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/27)

Con el catálogo habilitado, el worker primero intenta recuperar el RIDE por el mismo contrato privado. El generador devuelve el PDF verificado o completa un RIDE con una selección válida previa. Únicamente la ausencia confirmada de PDF y selección permite consultar el catálogo y generar mediante la versión 1. La recuperación distingue la versión 2 para que el generador anterior la rechace. La primera generación requiere una invocación adicional. Desplegar primero el generador y revertir primero el worker.
