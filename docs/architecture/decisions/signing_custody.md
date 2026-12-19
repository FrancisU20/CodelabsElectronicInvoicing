# Custodia de firma por emisor y ambiente

Ampliación de los ADR 007 y 011 para #215. La implementación se puede habilitar en dev con material sintético mediante el contexto CDK `invoicing:signingCustody=dev`. Por defecto las rutas están ausentes. La síntesis rechaza la activación en certificación o producción. El piloto fiscal actual exige un cliente exclusivo y sus límites de permisos no contemplan al aprovisionador.

## Responsabilidades y compatibilidad

El emisor decide quién custodia su certificado. Codelabs mantiene el turno, adjudicación, archivo y envío. El cliente que conserva la clave opera el conector y autoriza cada contenido en su sistema. El administrador elige la modalidad fuera de la solicitud fiscal. El anchor y el encabezado fijan `signingCustody` y `custodyVersion`. Las filas heredan el par del lote. La restauración coteja el original. La ausencia de ambos campos identifica la política histórica gestionada de versión 1. Un par incompleto o desconocido se rechaza.

La renovación cambia la versión del certificado. Solo el cambio de modalidad incrementa la versión de política. La admisión M2M lee el perfil vigente y verifica en la transacción de reserva la modalidad, versión, estado, huella, RUC, generación y ausencia de pausa. Se preservan las decisiones previas. El cierre impide nuevas reservas y permite drenar el trabajo comprometido. Una solicitud interrumpida sin reserva que atraviese un cambio de modalidad queda bloqueada con su clave original. Verificar la ausencia de reserva y decisión antes de reintentar con otra clave de transporte, conservando la referencia de negocio.

## Autorización

Se añaden dos clientes exclusivos. El de emisión conserva sus permisos. Cada petición verifica el token, el perfil del cliente y la concesión vigente mediante lectura fuerte. Un registro de administración o firma no habilita emisión. El otorgamiento requiere el perfil técnico del cliente y una entrada en `CLIENT#{clientId}` con clave de ordenación `CUSTODY#{environment}#{issuerId}`, campo `permission` con un único scope y sin `disabledAt`.

Una autoridad independiente acredita titularidad o representación, emisor, vigencia y estado de la cadena. La aplicación exige una constancia externa en `APPROVAL#{environment}#{issuerId}` con clave `CERT#{sha256Der}`, RUC del perfil, `mode`, `approved=true` y `validUntil` en segundos Unix. El rol de custodia solo consulta y condiciona estas constancias. Verificar el certificado o su firma sin esta aprobación resulta insuficiente. El sistema no consulta un registro de representación ni un servicio de revocación externo. La autoridad debe comunicar revocaciones de certificados activos.

Para cambiar de modalidad, ejecutar `pause`, confirmar que ya no hay reservas, lotes, solicitudes de firma ni correcciones pendientes y emitir una constancia independiente `DRAIN#{pauseId}` con los mismos campos para la modalidad destino. La activación condiciona el perfil y ambas constancias en una sola transacción. Una renovación dentro de la misma modalidad puede trabajar con pendientes. Las solicitudes de cliente ya abiertas requieren reasignación explícita. La revocación bloquea la huella y respuestas nuevas, también con caché caliente. Una respuesta ya adjudicada se recupera con los mismos bytes.

## API

Rutas relativas a `/v1/issuers/{issuerId}`. Transporte HTTPS, OAuth de máquina, JSON, binarios en Base64 estándar y huellas SHA-256 hexadecimales en minúsculas. Las respuestas indican `no-store`. La administración requiere `invoicing/custody.manage` en `POST signing-credentials/{operation}`.

| Operación | Entrada | Efecto |
|---|---|---|
| prepare | mode, certificateDer | Devuelve version y challenge de un uso por diez minutos. DER de hasta 16 KiB. |
| upload | version, pkcs12 | Solo CODELABS_MANAGED. Escritura única de hasta 64 KiB en S3 privado con KMS. |
| password | version, password | Solo CODELABS_MANAGED. Escritura independiente en SecureString estándar de hasta 4096 bytes UTF-8. |
| activate | version, proof | En CLIENT_MANAGED, firma RSA PKCS#1 v1.5 con SHA-256 del desafío decodificado. En CODELABS_MANAGED, cadena vacía y verificación del par por el firmante. |
| pause, revoke | version | Cierra admisiones y devuelve pauseId. La revocación también bloquea firmas. Usar cadena vacía para pausar un perfil sin versión. |
| reassign | requestId | Sustituye una solicitud pendiente por otra vinculada al certificado vigente sin modificar el XML. |

El aprovisionador puede escribir material nuevo. Solo el firmante lee el contenedor y la contraseña persistidos mediante sesión restringida por emisor, ambiente y versión. La separación de almacenes no protege ante compromiso simultáneo del proceso de alta o del firmante. No registrar cuerpos de petición, certificados, contraseñas, XML ni cabeceras de autorización.

El conector requiere `invoicing/signatures.write`. El [cliente de referencia](../../../tools/signing_connector.py) recibe un cliente HTTP autenticado y una función local que debe contrastar el documento con el ERP, autorizarlo y conservar los bytes firmados antes de responder. No expone servicio entrante.

| Operación | Contrato |
|---|---|
| GET signing-requests | Hasta 25 solicitudes ordenadas por antigüedad. Reenviar el cursor devuelto como parámetro cursor hasta recibir null. Cada fila incluye signingRequestId, revision, sha256, fingerprint y ageSeconds. |
| GET signing-requests/{requestId} | Recupera unsignedXml y sha256 por referencia autorizada. |
| POST signing-requests/{requestId}/complete | Recibe signedXml y sha256. El servidor comprueba tamaño, XAdES, huella, esquema, clave y contenido fiscal por C14N inclusiva sin comentarios. Guarda un objeto inmutable por huella y adjudica su versión mediante transacción. Repetir bytes idénticos recupera el acuse. Una respuesta diferente tras completar da 409. |

El intercambio viaja en la API autenticada y evita entregar credenciales de almacenamiento. El original admite hasta 3 MiB y la firma añade hasta 64 KiB. Una respuesta inválida da 400, falta de autorización 401 o 403, conflicto 409 y transporte de almacenamiento indisponible 503. Tras una respuesta incierta, reenviar exactamente los bytes conservados.

## Continuidad, vigilancia y reversión

La solicitud pendiente se crea junto con la referencia en el documento y el consumo del intento. La serie conserva el turno sin una ejecución en espera. Solo una respuesta válida adjudicada genera el intento de continuación. Si falla el archivo posterior, se recupera la misma versión sin firmar otra vez. La revisión ya archivada prevalece. La retransmisión al SRI sigue las reglas fiscales vigentes.

El conector consulta la primera página al menos cada 15 minutos. Una espera de 15 minutos o la falta de consultas cierra admisiones nuevas del emisor. El monitor revisa cada cinco minutos dos índices ordenados, con una lectura acotada por índice. Alerta por solicitudes vencidas, certificados registrados a 30 días del vencimiento y ausencia de tres ciclos de vigilancia. La evidencia de intercambio sigue la retención fiscal de siete años con expiración a los 2557 días. El material privado antiguo requiere baja controlada independiente.

Primero instalar los lectores compatibles y los permisos de reserva. Antes de retirar el conector, pausar admisiones, drenar, volver a la modalidad gestionada con una versión válida y comprobar que no queden documentos pendientes. Nunca retirar lectores de políticas explícitas mientras existan referencias activas. Conservar la evidencia y los bloqueos de revocación.

Antes del uso real se requiere definir quién acredita la representación y el drenaje, el tratamiento de material caducado, los límites de permisos y las audiencias de certificación, las responsabilidades contractuales y pruebas por familia en el ambiente fiscal correspondiente.
