# ADR 013 · Certificación del SRI en dev

Decisión de Francisco para #77. Sustituye la distribución de ambientes de §1.1, el piloto de certificación de T3.12 y las restricciones de material anteriores en lo que afectan a dev. Mantiene los ADR 007 y 011 y la [custodia exclusiva](signing_custody.md).

El destino funcional de dev usa la misma API REST, admisión, numeración, firma, despacho, consulta, conciliación y entrega física que el servicio fiscal. El servidor fija CERTIFICATION, ambiente 1 y Celcer. Producción queda reservada a PRODUCTION, ambiente 2. La promoción de un emisor requiere un alta independiente y nueva generación. No transfiere secretos, documentos ni turnos.

## Separación

El ensamblado explícito con contexto CDK `invoicing:devSri=celcer` contiene únicamente las dos pilas de dev-celcer. Es la única aplicación de facturación de AWS dev. Los simuladores quedan restringidos a pruebas locales o de CI con material sintético. El montaje de pruebas exige la cuenta ficticia. La inyección de fallos queda excluida de la aplicación CDK desplegable. Validar la procedencia de eventos antes de abrir el trabajo.

Se retiran definitivamente las instalaciones de simulación y recuperación, incluidas sus alarmas, datos de ensayo, copias y credenciales. La autorización excepcional de eliminación alcanza solo ese material y sus protecciones exclusivas. El lote cancelado #208 no se migra ni se reactiva. La retención de los comprobantes de Celcer permanece intacta.

El ensamblado general administra la auditoría regional y la identidad de despliegue. La pila `invoicing-dev-stage2` conserva el identificador físico para mantener sin interrupciones el único CloudTrail, su depósito y su política. Si el trail se administra externamente, `managementTrail=existing` evita crear otro. El rol GitHub de dev conserva únicamente la consulta de la versión del bootstrap. Celcer utiliza el trail existente y el acceso de operación autorizado por SSO.

Codelabs administra la credencial mediante un cliente distinto del ERP. Guardar PKCS#12 en S3 privado con SSE-KMS y contraseña en SecureString estándar bajo /invoicing/dev-celcer/CERTIFICATION/certificates/. Restringir lectura y descifrado al rol del firmante mediante etiquetas de sesión y contexto KMS. Exigir aprobación independiente por huella antes del alta y al activar. El ERP solo consume REST y nunca selecciona certificado ni destino. El correo externo queda fuera de esta campaña.

## Consecuencias y reversión

Conservar CERTIFICATION como valor fiscal. El piloto adicional en la cuenta de producción duplicaría clientes, alarmas, claves y limitadores independientes frente al mismo SRI. Se retira del procedimiento operativo. No desplegar ni operar ambos en paralelo. La evaluación de recursos preexistentes y su eventual baja requieren otra intervención autorizada, preservando la evidencia. Este cambio no interviene esa cuenta.

El costo actual de dev incluye Celcer y los controles compartidos. La baja del histórico de simulación es irreversible. Ante falla cerrar la concesión de ingreso, conservar intentos y consultar por la misma clave. No revertir cambiando el destino de pendientes. El [procedimiento](../../runbooks/dev_celcer.md) detalla los controles de operación.
