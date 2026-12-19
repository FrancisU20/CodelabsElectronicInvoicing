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

La activación, rotación y cambio de modalidad siguen pendientes de constancias independientes de representación y drenaje. Estos rechazos no acreditan la firma en dev.
