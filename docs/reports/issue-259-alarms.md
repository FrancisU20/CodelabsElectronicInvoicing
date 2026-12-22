# Alarmas con valor operativo

## Resultado

Las alarmas quedan solo en producción. Pasan de 65 a 12 en producción y de 41 a 0 en dev. La definición está en la arquitectura §11.

## Cambios

- Se agrupan las señales que piden la misma respuesta. Una suma con `FILL` avisa con la primera señal, aunque las demás nunca hayan publicado datos. Se comprobó con una consulta de lectura en CloudWatch de producción.
- Se añade el aviso por comprobante rechazado. El filtro del stream del publicador incluye `NOT_AUTHORIZED`. Solo cuenta la cabecera del documento, para no avisar de nuevo por las filas del feed ni al corregir.
- El aviso de correo pausado también cubre la detención del conciliador, porque la falta de muestras cuenta como incumplimiento.
- Los 5xx se miden en API Gateway en lugar de los errores de la función.
- Se retiran las alarmas por función, volumen, almacenamiento, barrido, emisión de tokens y Brevo. Las métricas se conservan.
- La prueba de carga comprueba las DLQ con la métrica de SQS.
- La base conserva la exportación del nombre del depósito temporal. La pila instalada la usa hasta actualizarse.
- `alarm-notifier` traduce cada alarma a un aviso en español. Publica solo en el tema de operaciones. Si falla, el tema recibe el evento original. El paquete de recuperación la reconoce como función sin estado.

## Diferencia con lo instalado

Producción: 61 alarmas eliminadas, 8 creadas, 4 conservadas con texto y destino nuevos, filtro del publicador, código de las funciones y la función `alarm-notifier` con su rol, registro y permisos. Dev: 41 alarmas eliminadas, filtro del publicador y código. El único IAM nuevo es el rol de `alarm-notifier`. Sin cambios de colas, tablas, rutas ni secretos.

## Riesgos

- Mientras una alarma agrupada siga activa, otra señal del mismo grupo no envía un aviso nuevo.
- Con el correo pausado a propósito, una detención del conciliador no genera otro aviso.
- Antes de abrir Brevo se deben definir sus alarmas.
- `CustodyMonitorOverdue` y el conciliador dependen del mismo servicio de métricas.

## Reversión

Desplegar el ensamblado anterior de Stage 2 recrea las alarmas y restaura el filtro. El grupo de registros `/aws/lambda/invoicing-production-alarm-notifier` se conserva; hay que importarlo o borrarlo antes de volver a desplegar.
