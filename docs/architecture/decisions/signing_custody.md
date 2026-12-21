# Custodia exclusiva de Codelabs por emisor y ambiente

Decisión para #215 que precisa los ADR 007 y 011. El ERP envía comprobantes por API y consulta su estado. Codelabs construye el XML, firma con la credencial del emisor, conserva la evidencia antes del envío y gestiona la comunicación con el SRI. La solicitud fiscal nunca selecciona el firmante ni contiene secretos. Se mantiene el mismo flujo para las seis familias, lotes y correcciones.

## Administración

El contexto histórico `invoicing:signingCustody=dev` queda fuera del despliegue. El material sintético se reserva a pruebas aisladas. En AWS dev rige el [ADR 013](dev_celcer.md). El permiso de emisión es independiente del permiso administrativo. Cada operación exige HTTPS, token de máquina con `invoicing/custody.manage`, perfil vigente y concesión activa para el emisor y ambiente. La concesión usa `CLIENT#{clientId}`, `CUSTODY#{environment}#{issuerId}`, `permission` y ausencia de `disabledAt`.

Para el [primer piloto](production_pilot.md), Codelabs conserva la custodia exclusiva y asigna la acreditación a un rol interno separado de la función de alta. La autoridad de aprobación acredita representación, vigencia y cadena mediante `APPROVAL#{environment}#{issuerId}` y `CERT#{sha256Der}`. La constancia incluye el RUC del perfil, `mode=CODELABS_MANAGED`, `approved=true` y `validUntil` en segundos Unix. Se comprueba al preparar y al activar. La función administrativa carece de autorización para emitir esa constancia.

`POST /v1/issuers/{issuerId}/signing-credentials/{operation}` recibe JSON. Los binarios usan Base64 estándar. Las respuestas indican `no-store`.

| Operación | Entrada | Efecto |
|---|---|---|
| prepare | certificateDer | Valida hasta 16 KiB de DER. Devuelve una versión de alta válida durante diez minutos. |
| upload | version, pkcs12 | Guarda una versión de hasta 64 KiB en S3 privado con KMS. |
| password | version, password | Guarda hasta 4096 bytes UTF-8 en un SecureString estándar de Parameter Store. |
| activate | version | Comprueba que el contenedor, la clave y la huella coinciden. Activa bajo condición de perfil vigente y huella sin revocar. |
| pause, revoke | version | Impide nuevas admisiones. Revocar también impide nuevas firmas con esa huella. |

Por compatibilidad se acepta el valor fijo `CODELABS_MANAGED` si llega el campo `mode` y una cadena vacía si llega `proof` al activar. La renovación conserva la versión de política y cambia la versión de la credencial. Se conserva la alerta de vencimiento a 30 días. Solo el firmante lee ambos secretos persistidos, bajo sesión acotada por emisor, ambiente y versión. Una intrusión en el proceso de alta o de firma podría exponer ambos. No registrar cuerpos, credenciales, XML ni cabeceras de autorización.

## Continuidad y corte

El anchor y el encabezado fijan la política y la versión. Las filas heredan el par del lote. La restauración comprueba su concordancia. La ausencia de ambos campos representa la versión gestionada inicial. Se rechazan pares incompletos y desconocidos. Una política retirada solo identifica evidencia histórica y permite reproducir la respuesta de una admisión confirmada. Nunca autoriza otra reserva, activación o firma, ni la reutilización de bytes para una firma nueva.

Antes de desplegar se exige detener el ingreso afectado y acreditar que no quedan perfiles activos, solicitudes abiertas, lotes, reservas, correcciones, turnos o envíos pendientes de la política retirada. Incluir trabajos en espera y en reintento aun sin solicitud de firma. Una discrepancia bloquea el corte. La eliminación de las rutas y del cliente de acceso requiere comprobar dependencias y revocar concesiones. Conservar los documentos fiscales, auditorías y retención de objetos históricos. Consultar el [informe de transición](../../reports/issue-215.md).
