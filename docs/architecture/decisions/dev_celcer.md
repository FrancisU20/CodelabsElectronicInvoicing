# ADR 013 · Certificación del SRI en dev

Decisión de Francisco para #77. Sustituye la distribución de ambientes de §1.1, el piloto de certificación de T3.12 y las restricciones de material anteriores en lo que afectan a dev. Mantiene los ADR 007 y 011 y la [custodia exclusiva](signing_custody.md).

El destino funcional de dev usa la misma API REST, admisión, numeración, firma, despacho, consulta, conciliación y entrega física que el servicio fiscal. El servidor fija CERTIFICATION, ambiente 1 y Celcer. Producción queda reservada a PRODUCTION, ambiente 2. La promoción de un emisor requiere un alta independiente y nueva generación. No transfiere secretos, documentos ni turnos.

## Mapa operativo

Antes de crear, restaurar o actualizar recursos, identificar el destino por cuenta, región, pila y función. Si un ejemplo anterior contradice este mapa, detener la operación. Los informes y revisiones documentan resultados de una versión concreta. Sus comandos, permisos temporales y excepciones no se reutilizan.

| Destino | Uso permitido | Comprobación previa |
|---|---|---|
| Local y CI aislada | Simuladores de SRI y correo, carga, reinicio, códigos 70 y fallos inducidos | Material sintético, sin credenciales reales ni llamadas externas. [P-15](batch_limit.md) |
| AWS dev | Una aplicación fiscal `dev-celcer` en ambiente 1, con SRI real de pruebas | [Validación funcional](../../runbooks/dev_celcer.md). Sin estrés, lotes de carga ni reproducción de campañas anteriores |
| AWS producción | Una aplicación fiscal `production` en ambiente 2, con SRI real de producción | [Base](../../runbooks/production_foundation.md) y [piloto](production_pilot.md). El primer ERP se valida aquí solo tras la apertura expresa de T5.17 |
| AWS evidencia | Destinos de réplica y claves separados de la operación | Preservar los destinos existentes. Una referencia de certificación en el inventario de evidencia no autoriza crear una aplicación |
| Administración | Identidad, organización y facturación | Sin cargas fiscales |

El nombre de la rama `dev` en un informe local identifica el código probado. No implica que la carga se haya ejecutado en AWS. Medir el comportamiento multiempresa real con tráfico autorizado y alarmas conforme se incorporen clientes. No generar carga artificial contra el SRI.

## Separación

El ensamblado explícito con contexto CDK `invoicing:devSri=celcer` contiene únicamente las dos pilas de dev-celcer. Es la única aplicación de facturación de AWS dev. Los simuladores quedan restringidos a pruebas locales o de CI con material sintético. El montaje de pruebas exige la cuenta ficticia. La inyección de fallos queda excluida de la aplicación CDK desplegable. Validar la procedencia de eventos antes de abrir el trabajo.

Se retiran definitivamente las instalaciones de simulación y recuperación, incluidas sus alarmas, datos de ensayo, copias y credenciales. La autorización excepcional de eliminación alcanza solo ese material y sus protecciones exclusivas. El lote cancelado #208 no se migra ni se reactiva. La retención de los comprobantes de Celcer permanece intacta.

El ensamblado general administra la auditoría regional y la identidad de despliegue. La pila `invoicing-dev-stage2` conserva el identificador físico para mantener sin interrupciones el único CloudTrail, su depósito y su política. Si el trail se administra externamente, `managementTrail=existing` evita crear otro. El rol GitHub de dev conserva únicamente la consulta de la versión del bootstrap. Celcer utiliza el trail existente y el acceso de operación autorizado por SSO.

Codelabs administra la credencial mediante un cliente distinto del ERP. Guardar PKCS#12 en S3 privado con SSE-KMS y contraseña en SecureString estándar bajo /invoicing/dev-celcer/CERTIFICATION/certificates/. Restringir lectura y descifrado al rol del firmante mediante etiquetas de sesión y contexto KMS. Exigir aprobación independiente por huella antes del alta y al activar. El ERP solo consume REST y nunca selecciona certificado ni destino.

## Entrega controlada de #259

La entrega física sigue siendo la opción predeterminada de dev. Como excepción a §1.1 y §10, Operaciones puede habilitar SES para una validación funcional autorizada de un único emisor con grupo asignado y un único buzón bajo control del titular. El perfil privado `stage2.devCelcerDelivery` es independiente de `devSes`. No activa simuladores ni Brevo. Los demás pares mantienen entrega física y se respetan las supresiones. El control de SSM permite cerrar la salida sin interrumpir el ingreso de eventos de SES por SNS ni la emisión fiscal.

El [catálogo](template_catalog.md) opera por emisor y ambiente. El permiso para publicar corresponde al rol dedicado. La lista de destinos limita al par, no al documento. Para una sola factura, exigir una ventana exclusiva sin pendientes de ese par ni reentregas y [cerrar la salida](../../runbooks/dev_ses.md) al concluir. Cerrar la salida puede aplazar avisos del par hasta otra apertura. Conciliarlos antes de reabrir.

## Consecuencias y reversión

El valor fiscal `CERTIFICATION` corresponde exclusivamente a `dev-celcer`. El ensamblado de producción excluye las pilas `invoicing-certification-foundation` e `invoicing-certification-stage2` y rechaza la audiencia del piloto retirado. La certificación histórica solo se reconstruye con cuentas ficticias en las pruebas. La cuenta de evidencia conserva sus destinos, políticas y claves. Su presencia no habilita un origen en producción.

Operaciones de Codelabs [retiró la instalación anterior](../../reports/issue-259-retire-certification.md) por identidad física tras comprobar dependencias, actividad, colas, tabla, versiones, réplicas y permisos. Conservar los registros de auditoría según su retención. No recrear el destino con paquetes anteriores ni redirigir pendientes al otro ambiente. OIDC solo comprueba identidad o procedencia del ensamblado. La operación autorizada en producción sigue la ruta SSO.

El costo actual de dev incluye Celcer y los controles compartidos. La baja del histórico de simulación es irreversible. Ante falla cerrar la concesión de ingreso, conservar intentos y consultar por la misma clave. No revertir cambiando el destino de pendientes. El [procedimiento](../../runbooks/dev_celcer.md) detalla los controles de operación.
