# #259 · Eventos de Brevo y piloto cerrado

## Alcance y decisión

El titular mantiene Brevo como requisito de contingencia. La cuenta compartida impide suscribir eventos de la web. El [ADR 015](../architecture/decisions/production_pilot.md) define una consulta por identificador y un calendario independiente del saldo. No cambia la admisión fiscal. Los permisos de seguimiento corresponden al emisor del piloto. El conciliador lee evidencias de solicitud, intento, bloqueo y resultado, el control y la clave de comparación. Aplica las escrituras del receptor con la protección de generación. No recibe acceso a XML, descifrado del destinatario ni envío por SES.

## Evidencia

- C103. El adaptador local consultó por separado los dos identificadores sintéticos autorizados y confirmó ambas entregas y destinatarios. No se enviaron mensajes. Las pruebas de transporte aisladas cubren paginación, fallos del proveedor y respuestas ajenas. Las pruebas de aplicación cubren reconstrucción del índice, incertidumbre, interrupción de barrera, supresión por rebote y queja posterior a entrega.
- C105. Los 223 recursos instalados coincidieron con el perfil original. Se verificaron las 19 funciones, 63 alarmas en OK, 12 colas vacías y recuperación continua. El perfil privado se sintetizó con las generaciones 1, 2 y 3. Las 18 vinculaciones volvieron al origen y se rechazó la mezcla. El titular acepta esta evidencia junto con las dos recuperaciones en desarrollo. Sin cambio de tabla en producción.

## Límites y operación

El calendario admite como máximo 17.280 referencias diarias antes de considerar latencia y reintentos. Un mensaje entregado puede requerir unas 364 consultas durante su vigilancia. La capacidad sostenida teórica es inferior a 48 mensajes nuevos diarios bajo ese patrón. Medir el pico conjunto con la web antes de abrir. Vigilar fallos de consulta y atraso. No extrapolar esta configuración a carga multiempresa. Las pruebas técnicas anteriores carecen de autorización para crear registros fiscales y se verifican por sus recibos. No se importan por coincidencia de dirección.

## Preguntas para el arquitecto

Antes de habilitar la contingencia deben verificarse el despliegue, los permisos efectivos y el calendario, y resolverse la disponibilidad de listas aisladas para reapertura tras restauración. La consulta por mensaje solo acredita los eventos vinculados. El titular conserva la decisión sobre la apertura.
