# Certificación funcional en dev

**Destino único.** En AWS dev solo se permite la aplicación Celcer. El ensamblado general conserva la identidad OIDC de dev y la auditoría regional de `invoicing-dev-stage2`. Conservar el trail, su bucket y su política. Verificar que la síntesis solo contenga esos tres recursos en esa pila. Usar un directorio de salida limpio. Nunca desplegar plantillas anteriores que contengan simuladores, restaurar #208 ni reutilizar pruebas de integración que esperaban la API anterior.

Aplicar el [ADR 013](../architecture/decisions/dev_celcer.md). Operar exclusivamente con `codelabs-invoicing-dev` en la región escritora. Comparar STS con el inventario privado antes de cada operación. Detenerse si falla una condición.

## Preparación

En un entorno instalado, contrastar inventario y diferencial antes de una actualización. Omitir las altas existentes, conservar el mapa de recuperación y el perfil de entrega vigente. No repetir el alta de credenciales, series ni suscripciones.

1. Verificar el SHA de referencia, el delta revisado, la síntesis y el inventario privado. Usar `cdk synth --no-lookups -c invoicing:devSri=celcer` y conservar el ensamblado. Exigir solo `DevStage/invoicing-dev-celcer-foundation` y `DevStage/invoicing-dev-celcer-stage2`. Revisar el diff frente a AWS, el trail regional activo, la cuota libre para 21 reservas adicionales y 100 ejecuciones sin reservar. Comprobar ausencia de recursos homónimos antes del primer alta. Nunca mezclar pilas con el ensamblado general.
2. Desplegar exclusivamente la fundación. Al estrenar el entorno comprobar tabla vacía con lectura fuerte y ausencia de objetos en los cuatro buckets. No restaurar históricos. Comprobar versionado, bloqueo del bucket fiscal y clave independiente del bucket de certificados.
3. Antes de Stage 2 crear bajo `/invoicing/dev-celcer/` los parámetros estándar `feed/hmac` y `email/recipient-hmac` como SecureString con la clave de datos. Usar valores independientes generados en memoria por un generador criptográfico. El primero exige al menos 32 bytes y el segundo exactamente 32 bytes UTF-8. Verificar tipo, clave y longitud sin imprimir valores. Conservar los existentes en actualizaciones. Crear `email/control` según [cuentas](accounts.md#crear-el-control-de-correo), con ambos proveedores deshabilitados.
4. Desplegar exclusivamente Stage 2 desde el mismo ensamblado, con AlarmEmail protegido. Confirmar la suscripción de operaciones. Revisar las fuentes reales de eventos, seis mapeos, colas y DLQ sin trabajo previo, funciones con entorno CERTIFICATION y recursos exclusivos de dev-celcer. Exigir conciliación sin errores y verificar separación de permisos de los dos clientes Cognito. Mantener cerrado el ingreso fiscal hasta completar el alta.

## Alta y emisión

1. Comparar la identidad del emisor con el inventario privado. Validar fecha, uso, cadena, revocación y huella pública antes del alta. Confirmar titularidad y facultad de forma independiente. Ingresar la contraseña únicamente en diálogo local oculto. No incluir secretos en argumentos, registros, archivos ni variables de entorno.
2. Aplicar la [administración de #215](../architecture/decisions/signing_custody.md) sobre el cliente de custodia, con concesión y aprobación temporal ligadas al emisor y huella. Comprobar la coincidencia local PKCS#12 antes de subirlo y la activación por el firmante. Cerrar el permiso administrativo tras el alta. El cliente ERP carece de acceso al material.
3. Inicializar solo la serie confirmada del ambiente 1 mediante `initialize-series`. Exigir corte 0 con fecha nula para una serie nueva. Para una nueva serie automática comprobar la ausencia de trabajo pendiente, cabeceras, índices, contador y claims históricos. Detener el alta si se encuentra alguno. Indicar `numberingMode=AUTOMATIC` solo para 01. Omitir `secuencial` y consultar el número en el GET posterior a la adjudicación. En `EXTERNAL` enviar el número de nueve dígitos. Nunca cambiar de modalidad con el alta. Para una serie sin uso seguir el [cambio de modalidad](deploy_prod.md#cambiar-la-modalidad-de-una-serie). Si se revoca el cliente entre la reserva y la adjudicación, revisar la alerta de cliente bloqueado, propietario, permisos y claim. Mantener el número reservado hasta que el titular autorice restablecer ese cliente y reanudar la misma intención. Nunca borrar la reserva ni crear una venta sustituta. Habilitar el cliente ERP solo para el emisor autorizado y usar entrega física sin destinatarios salvo en la [ventana autorizada de SES](dev_ses.md).
4. Admitir una factura sintética por REST. Repetir con la misma clave de idempotencia y mismo cuerpo. Exigir un único documento, un intento recibido, autorización del SRI, XML firmado válido, RIDE y ausencia de pendientes. Mantener los límites internos de §8 por operación. No iniciar emisiones paralelas. Cerrar la validación funcional tras comprobar el estado terminal y el avance del turno.
5. Para comprobantes ya admitidos, seguir cada fila hasta estado final mediante consultas y contrastar con la evidencia inmutable. Registrar conteos y tiempos sin identificadores completos. Verificar series, cola, DLQ, reintentos y métricas del período. Distinguir recuperación observada de cobertura automática y estimación de factura efectiva. No provocar fallos contra Celcer.

Con un 70 verificado, comprobar el sondeo del documento y el avance único de la serie según §7.2. Mantener las alertas y consultar la misma clave sin reenviar. Ante incertidumbre de transporte cerrar nuevos ingresos, consultar la misma clave y conservar el turno según §5.1. No reasignar secuenciales, redirigir, vaciar colas ni reactivar #208. Conservar evidencia y revisar el diff de cualquier reversión. El cierre de #77 requiere la matriz de T3.13.

## Pruebas de volumen

La [ficha técnica del SRI 2.34, §4, páginas 9 y 10](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/f8d9bb36-5632-4f96-b463-b9265b55338c/FICHA%20TE%CC%81CNICA%20COMPROBANTES%20ELECTRO%CC%81NICOS%20ESQUEMA%20OFFLINE%20Versio%CC%81n%202.34.pdf#page=9) reserva el ambiente de pruebas para validación funcional y excluye las pruebas masivas y de estrés. No enviar un lote de carga a Celcer, aunque la API acepte 500 filas y el limitador respete la tasa configurada. Tampoco dividir la prueba entre peticiones individuales.

Ejecutar las [pruebas de capacidad](../reports/issue-259-extreme-load.md) en local, con almacenes nuevos, identidades sintéticas y SOAP controlado, sin credenciales de AWS ni conexión al SRI. Verificar el reparto entre emisores, el avance tras el código 70 y el cierre de los lotes. Mantener separadas las mediciones locales, las validaciones fiscales y la [facturación de dev](../reports/issue-259-volume-cost.md). Verificar la ficha vigente antes de cambiar el procedimiento.

## Seguimiento y costo en dev

Consultar el estado agregado de la campaña antes de pedir detalles por fila. Para la verificación REST, mantener un único proceso y una instancia de `CelcerReadAuth` por cliente y origen. Obtener la URL de la API del despliegue verificado, la cuenta de STS contrastada con el inventario y las credenciales del cliente ERP solo en memoria. Separar la administración de custodia y las escrituras. El cliente de diagnóstico pide únicamente el alcance de lectura.

```python
import httpx

from tools.celcer_read_auth import CelcerReadAuth

auth = CelcerReadAuth(api, account, httpx.BasicAuth(client_id, client_secret))
with httpx.Client(
    base_url=api, auth=auth, timeout=35, trust_env=False, follow_redirects=False
) as client:
    batch = client.get(f"/v1/batches/{batch_id}").raise_for_status().json()
```

Reutilizar el cliente dentro de la sesión. Al llegar al 75 % de la vigencia, la siguiente consulta renueva el token. Un 401 permite un único reintento de lectura. Reiniciar el proceso requiere otro token. No guardar respuestas, encabezados ni credenciales en archivos o logs. Ante una alarma de emisiones, revisar procesos paralelos y renovaciones antes de cambiar el umbral. El ERP accede exclusivamente por REST.

La alarma regional de Lambda cubre también el RIDE. Si se activa, revisar `AWS/Lambda → Throttles` por `FunctionName` con suma de cinco minutos para todas las funciones del intervalo. Mientras permanezca en alarma, una segunda función afectada puede pasar sin un aviso adicional. Mantener los controles de DLQ, conciliación y custodia. Para la entrega física no se exige habilitar SES. Con el perfil de correo verificar los eventos y las alarmas de entrega y reputación. Comprobar por separado las invocaciones y los errores del conciliador.

## Indisponibilidad de Celcer

1. Distinguir la operación afectada en `SOAP_LIMIT#CERTIFICATION#<operation>` mediante lectura fuerte de `BREAKER`. Revisar `validarComprobante` y `autorizacionComprobante` por separado. La ausencia de `openUntil` indica régimen normal. Revisar vencimiento, versión y fase sin exportar identificadores.
2. Confirmar que continúan la admisión, las demás series aptas y el servicio sano. Comparar los contadores del lote, el cursor, los intentos, la antigüedad de pendientes, las colas de fallos y las alertas. Un documento con 70 exclusivo verificado queda en consulta con turno liberado. Un envío incierto conserva su propio turno. No reenviar ni cambiar la clave.
3. Esperar la sonda automática con trabajo real. Si falla, el plazo sube de 30 a 60, 120, 240 y 300 s. Verificar dos respuestas válidas sucesivas y el retorno a la tasa configurada. Una sonda abandonada se puede reemplazar al vencer su reserva de 90 s. Sin trabajo pendiente no hay llamadas de sondeo. No manipular el circuito en DynamoDB.
4. Para revertir, recuperar los tres paquetes anteriores de `issue-interactive`, `issue-bulk` y `authorization-poller` en una sola actualización de dev. Verificar sus hashes, revisar las intenciones pendientes y conservar las versiones y los diarios. La versión anterior respeta `openUntil` pero carece de recuperación gradual. No inyectar caídas contra el SRI.

## Activación multiempresa de dev

[ADR 014](../architecture/decisions/multi_issuer_capacity.md) define dos etapas de código y configuración para la misma aplicación de dev. La operación se realiza únicamente con autorización de dev y con una revisión verificada. Mantener activos los consumidores, el reconciliador, las consultas pendientes y caja. Mientras los dos límites valen cero, la API que ya recibió el mapa responde 429 con `Retry-After` de 60 segundos a nuevos lotes. El ERP conserva su clave y referencia. Las repeticiones válidas siguen resolviéndose.

#### Preparación

En un entorno instalado, contrastar inventario y diferencial antes de una actualización. Omitir las altas existentes, conservar el mapa de recuperación y el perfil de entrega vigente. No repetir el alta de credenciales, series ni suscripciones.

1. Verificar identidad del perfil de dev, destino Celcer, ambiente 1, tabla, journal, clientes y alcance del cambio. Revisar la plantilla, roles, versiones, alias, eventos, alarmas, fechas futuras y cualquier restauración o herramienta administrativa que escriba. Asegurar que cada emisor con trabajo tenga reserva estable de grupo. Incluir referencias recuperables y correcciones. El mapa de ensayo nunca se publica.
2. Solo para el primer cambio desde una instalación sin mapa, publicar la versión sin `stage2.devBulkRecoveryGroups`. Si el mapa ya está configurado, conservarlo y verificar directamente la asignación vigente. Verificar que el reconciliador lea tanto las particiones originales como B y que los productores anteriores conserven el comportamiento de admisión. Mantener ambos lectores también al revertir.
3. Obtener una lectura de referencia mediante `BatchCapacityCutover.inventory()`. Usar un almacén verificado de dev, el diario de admisión de la misma cuenta, el emisor de ambiente 1 y un reloj UTC. Contrastar cada propietario con su cabecera y decisión, verificar todas las páginas de filas y comparar con los contadores. Las referencias RESERVED aún sin decisión requieren una admisión pendiente coherente. La ausencia de una decisión ACTIVE requiere cierre verificado, vencimiento de 90 días y admisión persistente coherente. Si una lectura cambia durante el recuento, repetirlo. Ante divergencia persistente, investigar antes de activar.
4. Antes del primer escritor con mapa, crear el saldo de cada emisor con `seed()` condicionado a ausencia. Nunca sobrescribir. Si ya existe verificar estado, revisión, emisor y motivo, después utilizar `suspend()` para poner límites a cero e invalidar instrucciones anteriores. Ante un fallo parcial de preparación, mantener todos los productores sin mapa hasta verificar todos los saldos.

#### Transición

1. Desplegar el mismo código con el mapa autorizado de dev. Confirmar digest uniforme del mapa y versión exitosa de todos los escritores. Incluye API, activación, importación, abandono, despacho, correcciones, autorización, entrega, restauración y conciliación. Verificar que los clientes y fuentes de eventos solo utilicen versiones actuales. La API sin mapa puede seguir admitiendo lotes hasta acabar sus últimas invocaciones. No interpretar los ceros provisionales como capacidad disponible.
2. Confirmar el fin de las invocaciones anteriores y de cualquier operación manual previa. Si las métricas no permiten distinguir versiones, verificar rutas y esperar al menos el máximo timeout de los escritores desde la última actualización completada, cubriendo también invocaciones diferidas con versión fijada. Volver a comprobar las rutas. No interrumpir las colas durante la espera. Si queda un escritor antiguo, aplazar la activación.
3. Con un solo responsable de las operaciones de control, renovar la suspensión aun si los límites ya valen cero. A continuación, para cada emisor preparar `activate(row_limit=…, batch_limit=…)` con valores explícitos. El método exige un grupo asignado y una revisión válida. El inventario cuenta las filas pendientes, incluidas las aún sin importar y las reabiertas, y los lotes sin primer cierre. Nunca derivar los saldos de SQS.
4. Los métodos `seed`, `suspend` y `activate` devuelven operaciones del puerto de estado. Cada operación se confirma individualmente mediante `store.transact((operation,))` sobre la tabla de dev validada. No conservar operaciones para otra ejecución. Un conflicto de revisión invalida el cálculo completo. Releer la fase, recalcular y volver a intentar con límite operativo. Si se perdió la respuesta, leer primero el saldo y cotejarlo con inventario y límites. Evitar aplicar una segunda activación sobre un saldo activo.
5. Verificar el saldo activo contra el inventario con la misma revisión antes y después. Confirmar repetición, 429 al exceder límites, caja, consultas, avance independiente por operación, cierre y retorno de saldo. Medir reintentos, antigüedad, DLQ, escrituras y costo por mil terminales. No reutilizar series ni solicitudes anteriores en una nueva emisión.

#### Reversión y restauración

1. Cerrar las operaciones administrativas, desechar cualquier activación en preparación y renovar `suspend()` en **todos** los emisores antes de retirar el mapa, incluso si los límites ya son cero. La nueva revisión impide que una activación preparada antes de la reversión reaparezca después. Confirmar el cambio y drenar las operaciones de control.
2. Conservar los lectores duales y retirar el mapa de los escritores. La API sin mapa permite de nuevo la admisión anterior sin límite agregado. Si se requiere mantener cerrado el ingreso masivo, conservar el mapa en la API hasta completar la transición. Mantener saldos y revisiones. Antes de otra activación repetir el inventario absoluto bajo revisión nueva. Para retirar lectores B verificar previamente todas las particiones incluidas fechas futuras, productores y reintentos.
3. En PITR de dev, el escritor aislado de reconstrucción conserva el control de capacidad por tabla. Antes de reconstruir una copia previa al saldo, inicializarlo en el destino aislado. Si existe, conservar la revisión y renovar la suspensión. Vincular el mapa ordenado a la solicitud PITR. Tras restaurar y validar las decisiones, volver a inventariar antes de permitir altas. Nunca modificar la tabla de origen ni emitir durante esta operación.

`ReconcileOverdue` al cumplirse una hora exige revisar la antigüedad, el siguiente sondeo y si se retiene el turno. Un 70 exclusivo y cotejado mantiene la consulta sobre la misma clave. A las 24 horas se escala el caso y se continúa consultando. El retorno de la alarma a OK solo indica que la métrica dejó de superar el umbral.

### Verificación de grupos de #197

1. Conciliar el inventario de emisores con los lotes abiertos, correcciones posibles, recuperaciones y vencimientos, incluidos los futuros. Reservar posiciones estables de 0 a 3 según [ADR 014](../architecture/decisions/multi_issuer_capacity.md). Dejar libres las posiciones restantes. Evitar ordenar de nuevo al dar de alta una empresa.
2. Revisar en la síntesis de dev que el reconciliador tenga `RECONCILE_FANOUT=4` y que cada escritor reciba la misma asignación. Comparar las huellas sin imprimirlas. Rechazar activación ante mezcla con las particiones anteriores, divergencias o empresas pendientes fuera del inventario. El registro de una empresa requiere además saldo, autorización, vínculo de cliente y custodia válidos.
3. Antes de restaurar, pasar la asignación verificada al parámetro `bulk_groups` de `DynamoTableRecovery`. Comprobar la coincidencia de la solicitud PITR antes de habilitar escrituras. Una asignación modificada exige resolver la divergencia con el inventario inicial.
4. Medir desde el vencimiento hasta la primera visita efectiva por emisor con 10.000 pendientes de otra empresa. Confirmar ambos modos por debajo de 120 s, cero cruces y avance de la cola antigua. Medir por separado la finalización fiscal y el costo real. Para revertir conservar todos los lectores y suspender la garantía de reparto hasta verificar de nuevo la distribución.
