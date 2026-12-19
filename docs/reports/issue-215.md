# #215 · Custodia de firma por emisor y ambiente

[Decisión y contrato de API](../architecture/decisions/signing_custody.md) · [Trazabilidad](../architecture/TRACEABILITY.md)

## Entrega

Alta, renovación, pausa, revocación y reasignación por API, con identidad administrativa separada del cliente de emisión y del conector. El firmante de Codelabs conserva la lectura por sesión restringida. En custodia externa el conector opera localmente con su clave, con autorización del ERP a cargo de quien lo integra. El perfil fiscal histórico conserva la modalidad gestionada. La reserva verifica el estado vigente dentro de la transacción. El lote conserva su versión de política por fila.

La firma delegada usa una petición durable y un evento de continuación. Se compara el XML con la representación original, se comprueba la huella registrada y se fija una sola versión del objeto firmado, incluso con respuestas concurrentes. La firma aceptada antes de la revocación se recupera desde su evidencia. El monitor revisa las esperas y el vencimiento independientemente del tráfico del cliente.

La revisión independiente detectó y se corrigieron la restauración con política discordante, la falta de lectura de etiquetas por versión, la normalización de huellas revocadas, el vencimiento de la evidencia, los perfiles incompletos y el caso de un conector que solo consulta. La segunda revisión del código quedó sin bloqueantes para dev sintético. Se actualizó el contrato para describir la exposición optativa.

## Verificación local

| Control | Resultado |
|---|---|
| Guard frente a origin/dev | Sin hallazgos. El checkout principal de dev está desactualizado. |
| Ruff y formato | Sin errores, 897 archivos con formato correcto. |
| mypy estricto sobre src, infra, simulators y tests | 715 archivos sin errores. |
| pytest con filtro not integration | 1356 aprobadas, 37 excluidas. |
| CDK con destinos sintéticos y contexto de custodia en dev | Síntesis correcta. Se comprueban scopes separados y permisos de ambas vías de emisión. |
| Fallos inducidos | Conflicto tras persistir respuesta, concurrencia, interrupción del conector, rotación, revocación y pausa entre lectura y reserva. |

El perfil genérico de QA seleccionó inicialmente casos de integración sin inventario. El control de entorno los detuvo antes de abrir sesión. La prueba del repositorio excluye integración. La primera entrega detectó tres mutaciones aisladas sobre acceso al certificado, comparación del contenido y restauración. Los ensayos locales no certifican capacidad en AWS ni conformidad fiscal.

## Medición sintética y estimación de costos

Una ejecución local de la factura sintética midió 2550 bytes de PKCS#12, 11 bytes de contraseña, 1807 de XML original y 6016 de XML firmado. El firmante gestionado tardó 27,57 ms en frío y una mediana de 1,32 ms en 20 repeticiones calientes. Hubo 63 lecturas fuertes y una carga de material en las 21 llamadas. Son mediciones del proceso local con almacenes en memoria. La caché tiene 16 entradas y 15 minutos de vigencia. La identidad se vuelve a comprobar antes de firmar.

En la prueba delegada, descarga y confirmación hicieron seis lecturas fuertes y una transacción de siete operaciones, excluidas autenticación y consulta de página. El escenario de pausa, preparación, activación y confirmación produjo cuatro registros de auditoría. Una consulta inicial vacía con conector activo también consulta el índice y escribe el latido. Un sondeo por minuto implica 43 200 consultas por mes de 30 días. El costo de consulta y la continuidad dependen del intervalo que elija el cliente.

Supuestos para el componente de custodia gestionada en USD, sin descuentos ni capa gratuita. [Lista regional de S3](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/us-east-1/index.csv) a 0,023 por GB-mes, 0,005 por mil PUT y 0,0004 por mil GET. [Parameter Store](https://aws.amazon.com/systems-manager/pricing/) estándar con volumen normal sin cargo adicional. [KMS](https://aws.amazon.com/kms/pricing/) a 1 por clave-mes antes de rotaciones y 0,03 por diez mil operaciones simétricas. Se comparte la clave del ambiente ya existente. No se crea una clave por emisor.

| Emisores | S3 por mes inactivo, una versión por emisor | Lecturas de material con mil firmas por emisor y una carga fría por emisor | Con todas las cargas frías |
|---:|---:|---:|---:|
| 1 | 0,000000055 | 0,0000064 | 0,0064 |
| 100 | 0,0000055 | 0,00064 | 0,64 |
| 1000 | 0,000055 | 0,0064 | 6,40 |

Cada carga supone un GET y dos descifrados. Una nueva versión suma un PUT y dos operaciones de cifrado, aproximadamente 0,000011 antes de validarla. Para mil firmas externas como la muestra, la copia del original y de la respuesta añade unos 7,46 MiB y dos mil PUT, aproximadamente 0,01 en escrituras. La retención acumula versiones y las réplicas tienen costo adicional. El costo total requiere sumar lecturas y escrituras de estado, duración facturada, invocaciones, autenticación, observabilidad, réplica, tráfico y operación del cliente. Se deben contrastar con facturación real antes de ofrecer una tarifa.

## Límites y reversión

No se desplegó, no se cargó material real y no se efectuó una certificación contra el SRI. La plantilla optativa admite dev sintético. El piloto de certificación exige otro diseño de permisos y audiencias antes de activarlo. El alta real necesita un responsable para las constancias de representación, revocación y drenaje, y un procedimiento de baja de versiones y altas incompletas. La API no permite recuperar secretos. Para revertir, aplicar la pausa, drenaje y retorno a modalidad gestionada descritos en la decisión. Mantener #215 abierto hasta comprobar los criterios operativos.

## Prueba de aislamiento en dev · 19 de diciembre de 2026

Se preparó un emisor sintético sin permiso de emisión y sin certificado registrado. Se comprobó que los dos clientes dedicados tenían un solo alcance cada uno y carecían de perfiles y concesiones previos. La transacción de alta exigió registros ausentes y limitó cada concesión al emisor nuevo. Ningún cliente recibió permiso para emitir a su nombre.

| Solicitud | Resultado |
|---|---|
| Administración sobre el segundo emisor, fuera de la concesión | 403 ISSUER_NOT_PERMITTED |
| Conector en la operación de administración | 403 |
| Preparación con DER público sintético vigente sin constancia CERT#, custodia en la plataforma | 400 INVALID_CUSTODY_REQUEST |
| Misma prueba, custodia del cliente | 400 INVALID_CUSTODY_REQUEST |

Se comprobó la vigencia del DER localmente. El rechazo genérico es compatible con la ausencia de constancia y por sí solo no identifica la rama interna. No aparecieron versiones, auditorías ni aprobaciones en la partición correspondiente. Se verificó la deshabilitación de los dos perfiles nuevos y sus dos concesiones. Se conservó el perfil sintético aislado. No se transmitieron claves privadas ni contraseñas de firma. No se modificaron certificados de otros emisores ni IAM.

En ese primer ensayo la activación, rotación y cambio de modalidad quedaron pendientes de las constancias de representación y drenaje. El ensayo posterior se detalla a continuación. Estos rechazos no acreditan la firma en dev.

## Alta, renovación y paso al cliente · AWS dev, 19 de diciembre de 2026 UTC

Se comprobó por STS el destino de dev y se cotejaron los simuladores. El emisor aislado tenía solo su identificador fiscal sintético, sin acceso de emisión, versiones ni constancias previas. Se verificaron tres certificados de ensayo autofirmados de 90 días, sus firmas propias y vigencia. Tras la revisión independiente del responsable se registraron tres constancias CERT limitadas al emisor, modalidad y huella durante una hora. No representan una cadena de confianza fiscal.

| Operación por API | Resultado observado |
|---|---|
| Alta en custodia de Codelabs | prepare, upload, password y activate devolvieron 200. Versión activa y huella esperada, política 1 |
| Renovación en Codelabs | Las cuatro operaciones devolvieron 200. Otra versión y huella, política 1 |
| Pausa | 200. La pausa almacenada coincidió con la respuesta |
| Cambio al cliente tras acreditar el drenaje | prepare y activate devolvieron 200. Se comprobó la firma del desafío y la versión activa con la tercera huella, política 2 y pausa retirada |
| Consulta del conector | 200 y sin solicitudes pendientes |

Se verificaron antes de aprobar el drenaje y otra vez antes de registrar DRAIN la ausencia de permisos de emisión, claves de negocio y de lote, versiones de objetos o marcadores en el diario de admisión del emisor y solicitudes de firma. La partición de custodia solo contenía dos versiones y nueve auditorías. El responsable aprobó el drenaje de esa pausa. La constancia quedó limitada a 15 minutos y se vinculó mediante una condición sobre el perfil pausado.

Los accesos de administración y conector se habilitaron por separado durante las operaciones correspondientes. Al terminar se comprobaron deshabilitados los dos perfiles técnicos y sus dos concesiones. Se conservan las dos versiones cifradas de ensayo en custodia de Codelabs. La clave privada del cliente se usó solo en memoria para responder al desafío y se descartó al cerrar el proceso. El perfil sintético quedó en modalidad cliente sin acceso de emisión. Para otro ensayo de firma se necesita renovar ese material.

En la primera prueba de posesión no se emitió una factura con ese perfil. El desafío acredita posesión de la clave y se complementó con la prueba de firma de comprobantes que sigue. No hubo cambios en IAM ni en los certificados de otros emisores.

## Dos facturas firmadas en dev · 19 de diciembre de 2026 UTC

Se completó el perfil aislado con datos sintéticos y se inicializaron dos series sin posiciones anteriores. Se verificaron las rutas de los simuladores y la exclusión del emisor de los destinatarios habilitados para SES. La autorización del ensayo cubrió dos facturas. Se registraron dos constancias CERT por una hora tras la revisión de las nuevas huellas. Se concedió al cliente de prueba acceso al emisor aislado exclusivamente durante cada POST y se retiró con condición sobre la marca de esa concesión. Se mantuvieron separados el cliente de administración y el conector.

| Control | Custodia del cliente | Custodia de Codelabs |
|---|---|---|
| Política en la primera revisión | CLIENT_MANAGED, versión 2 | CODELABS_MANAGED, versión 3 |
| Admisión por API | 202 | 202 |
| Firma | El conector descargó, comprobó y firmó el contenido con su clave en memoria | El firmante usó el material de la nueva versión gestionada |
| Comprobación del archivo | XML y firma válidos para contenido y certificado esperados | XML y firma válidos para contenido y certificado esperados |
| Simulador SRI | Una recepción RECIBIDA y una consulta AUTORIZADO | Una recepción RECIBIDA y una consulta AUTORIZADO |
| Resultado de la aplicación | AUTHORIZED, revisión 1 y turno siguiente 2 | AUTHORIZED, revisión 1 y turno siguiente 2 |
| Entrega | PHYSICAL_DELIVERY | PHYSICAL_DELIVERY |

El conector rechazó la primera comparación local antes de firmar. El cálculo de referencia había renderizado el cuerpo de entrada directamente. Se aplicó [la normalización de admisión](../../src/invoicing/application/admission/invoice_request.py) al mismo contenido de origen y se exigió igualdad exacta con lo descargado antes de firmar. Se procesó la misma solicitud abierta sin repetir el POST fiscal.

Antes del cambio a custodia de Codelabs se pausó el emisor y se cotejó una sola admisión COMMITTED y activa, con siete intenciones DONE. No había lotes, correcciones, solicitudes abiertas de firma ni grupos de eventos sin publicar. La posición TAIL del documento se conservaba como antecedente de orden. El responsable aprobó el drenaje para esa pausa. Se repitió la lectura y se vinculó DRAIN durante 15 minutos con condición sobre el perfil. La preparación, carga, registro de contraseña y activación gestionada devolvieron 200.

Para ambas facturas se leyó el XML firmado archivado, se contrastó su SHA-256 con la revisión y se verificó la firma con el DER registrado y el XML original reconstruido desde la entrada normalizada. Se cotejó el único par de solicitud y resultado de recepción contra la identidad del documento, la clave de acceso y el registro del simulador. Al terminar se comprobaron 13 intenciones DONE, sin grupos de eventos pendientes, sin concesión de emisión y con los cuatro registros de acceso de custodia deshabilitados. El perfil aislado conserva la modalidad gestionada. Las versiones y evidencias se preservaron.

Una lectura de profundidad dio cero y el control inmediato de drenaje no confirmó ese resultado. La siguiente comprobación completa, sin intervención, encontró las doce colas vacías, rutas habilitadas y 65 alarmas en OK. No se enviaron correos ni comprobantes a servicios fiscales reales. La prueba acredita el recorrido de ambas modalidades en dev con simuladores. No acredita el uso de un certificado fiscal real.
