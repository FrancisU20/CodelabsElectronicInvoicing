# #215 · Firma exclusiva de Codelabs

## Resultado y alcance

La [decisión de custodia](../architecture/decisions/signing_custody.md) establece una sola vía de emisión. El ERP envía datos y consulta resultados por API. Codelabs administra la credencial por emisor y ambiente, genera el XML, firma y conserva la evidencia antes de transmitir. Se mantienen las restricciones de ambiente. Este cambio está verificado localmente y pendiente de publicación y despliegue.

Se retiraron el programa de intercambio, las tres rutas de solicitud, el cliente de acceso, su ámbito y audiencia, la prueba de posesión remota, la reasignación y la vigilancia de solicitudes vencidas. Se mantienen la administración independiente, la constancia CERT, las alertas de vencimiento y el control de revocación. Las versiones históricas conservan su identidad. La única lectura de la política retirada en el servicio permite reconocer la evidencia original sin convertirla en una autorización de firma.

## Evidencia en dev y condición de corte

El [informe previo](https://github.com/FrancisU20/CodelabsElectronicInvoicing/blob/3640b654e39ddff85816aec46c85255a8f32d2e6/docs/reports/issue-215.md) conserva las pruebas originales. En la vía de Codelabs hubo alta, renovación y una factura sintética con HTTP 202, XML y firma verificados, una recepción y una consulta al simulador, resultado AUTHORIZED. Ese ensayo corresponde al despliegue anterior.

La inspección de solo lectura en dev encontró las tres rutas aún desplegadas. En el inventario de la política retirada constaban dos versiones, un encabezado AUTHORIZED, una solicitud COMPLETE y una concesión deshabilitada. No figuraban solicitudes abiertas ni perfiles o lotes con esa política. No se cambiaron recursos ni se eliminaron registros. El inventario puntual no constituye garantía de drenaje concurrente.

1. Antes de cortar, impedir nuevas entradas afectadas, aislar el cliente retirado, revisar sus consumidores y comprobar las concesiones y sesiones. Repetir el inventario con el ingreso detenido.
2. Exigir cero pendientes de esa política en el diario, reservas, importaciones, correcciones, intenciones y turnos. Incluir ADMISSION_PENDING, ACCEPTED, ORDER_HOLD, GAP_DECISION_REQUIRED, NUMBER_CLAIMED, SIGNED, SUBMITTING y resultados inciertos, aun sin solicitud abierta. Un documento antiguo en ACCEPTED puede ocupar la serie antes de alcanzar el rechazo de firma. La revisión independiente reprodujo esta condición en memoria. Cualquier pendiente bloquea el despliegue.
3. Revisar el diff contra AWS y el orden de retirada de los recursos. Tras el corte verificar ausencia de rutas, cliente y permisos, denegación con credenciales anteriores, alta y renovación gestionadas, una admisión y su repetición sin doble recepción. La validación del ambiente fiscal corresponde a su propio procedimiento.
4. Ante una regresión detener el ingreso afectado. Revertir código conservando el bloqueo de accesos retirados. Preservar turnos, documentos, evidencia, retención y versiones. Nunca cambiar la política de un documento en vuelo ni reenviarlo para resolver una incertidumbre.

## Comprobaciones locales

Base `3640b65`. El control de alcance señaló reducciones de pruebas. Se revisaron las diferencias de lote, renovación, corrección, firma por familia y plantilla. Los casos exclusivos de cambio de custodio, disponibilidad del conector, recepción de firma y reasignación se retiraron con esas operaciones. Se preservan las garantías sobre los canales vigentes mediante [trazabilidad](../architecture/TRACEABILITY.md), incluida la repetición histórica sin escrituras y el rechazo del encabezado antes de recuperar una firma archivada.

Pasaron Ruff, formato, mypy estricto para src, infra, simulators, tests y tools.recovery. Pytest con `-m "not integration"` obtuvo 1618 pruebas correctas y 37 excluidas. La primera pasada detectó la alteración del orden de control de la transición de reserva. Se restableció su validación antes de leer el encabezado y se conservó la prueba original.

Cada mutación partió de una copia temporal independiente del árbol modificado con control positivo previo.

| Mutación | Control positivo | Fallos provocados |
|---|---:|---:|
| Permitir elegir una política retirada al preparar la credencial | 1 | 1 |
| Aceptar un identificador de solicitud antigua en el encabezado | 2 | 1 |
| Admitir una política archivada para reutilizar una firma | 2 | 1 |
| Reiniciar la versión de política durante la renovación | 1 | 1 |
| Alterar la revisión enviada al firmante interno | 6 | 6 |
| Restaurar el ámbito de firma eliminado | 1 | 1 |

## Síntesis de infraestructura

Comparación local de las cuatro pilas de dev con inventario sintético y sin consultas a AWS. Sin administración habilitada solo varía el código de 17 funciones. Al habilitarla en ambos árboles, Stage 2 pierde tres rutas, un cliente Cognito y dos alarmas asociadas. Cambian 18 funciones, tres políticas IAM, dos reglas de eventos, el servidor de recursos y el autorizador JWT. Las políticas retiran accesos a intercambio y a estado de documentos. No hay recursos nuevos. Foundation, simuladores y OIDC se conservan. El prefijo de retención histórica permanece protegido. Esta síntesis no acredita capacidad en AWS ni conexión a Celcer.

## Preguntas para el arquitecto

Verificar las condiciones de drenaje y la retirada ordenada del cliente de acceso antes de autorizar el corte. La política de ambientes y la habilitación de Celcer quedan fuera de este cambio.

## Medición sintética y estimación de costos

Una ejecución local de la factura sintética midió 2550 bytes de PKCS#12, 11 bytes de contraseña, 1807 de XML original y 6016 de XML firmado. El firmante gestionado tardó 27,57 ms en frío y una mediana de 1,32 ms en 20 repeticiones calientes. Hubo 63 lecturas fuertes y una carga de material en las 21 llamadas. Son mediciones del proceso local con almacenes en memoria. La caché tiene 16 entradas y 15 minutos de vigencia. La identidad se vuelve a comprobar antes de firmar.

Supuestos para el componente de custodia gestionada en USD, sin descuentos ni capa gratuita. [Lista regional de S3](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/us-east-1/index.csv) a 0,023 por GB-mes, 0,005 por mil PUT y 0,0004 por mil GET. [Parameter Store](https://aws.amazon.com/systems-manager/pricing/) estándar con volumen normal sin cargo adicional. [KMS](https://aws.amazon.com/kms/pricing/) a 1 por clave-mes antes de rotaciones y 0,03 por diez mil operaciones simétricas. Se comparte la clave del ambiente ya existente. No se crea una clave por emisor.

| Emisores | S3 por mes inactivo, una versión por emisor | Lecturas de material con mil firmas por emisor y una carga fría por emisor | Con todas las cargas frías |
|---:|---:|---:|---:|
| 1 | 0,000000055 | 0,0000064 | 0,0064 |
| 100 | 0,0000055 | 0,00064 | 0,64 |
| 1000 | 0,000055 | 0,0064 | 6,40 |

Cada carga supone un GET y dos descifrados. Una nueva versión suma un PUT y dos operaciones de cifrado antes de validarla. Son supuestos históricos del componente, excluyen el resto del servicio y requieren contraste con la facturación efectiva.
