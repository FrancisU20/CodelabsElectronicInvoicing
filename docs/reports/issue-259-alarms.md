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
- `alarm-notifier` traduce cada alarma a un aviso en español. Lo envía por SES con diseño desde `alerts@`. Publica el texto en el tema de operaciones si el envío falla o no se confirma. Si la función falla, el tema recibe el evento original. El paquete de recuperación la reconoce como función sin estado.

## Diferencia con lo instalado

Primera entrega, ya instalada en dev y producción: 65 alarmas pasan a 12 en producción y 41 a 0 en dev, con la función `alarm-notifier`.

El correo carga el logotipo desde `codelabsecuador.com`, porque el reenvío del buzón rompe las imágenes incrustadas. Lleva el sistema y el ambiente, y dos botones: la alarma y los registros de todas las funciones desde una hora antes hasta diez minutos después. Los botones usan `stage2.alarmPortal` y requieren iniciar sesión en AWS.

Correo con diseño, pendiente de instalar en producción. Producción: código de las 20 funciones y, en `alarm-notifier`, las variables del correo y de los enlaces, el plazo y `ses:SendEmail` limitado al remitente y al destinatario de operaciones. Dev: solo código. Sin cambios de alarmas, colas, tablas, rutas ni secretos.

## Riesgos

- Mientras una alarma agrupada siga activa, otra señal del mismo grupo no envía un aviso nuevo.
- Con el correo pausado a propósito, una detención del conciliador no genera otro aviso.
- Antes de abrir Brevo se deben definir sus alarmas.
- `CustodyMonitorOverdue` y el conciliador dependen del mismo servicio de métricas.

- Si SES acepta el correo y no lo entrega, no hay respaldo, salvo en las dos alarmas de reputación.

## Reversión

Desplegar el ensamblado anterior de Stage 2 restaura el aviso en texto por el tema de operaciones y conserva las 12 alarmas.
