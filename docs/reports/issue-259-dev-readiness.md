# #259 · Punto 14 · Preparación operativa de dev

## Resumen

El 20 de diciembre de 2026 Desarrollo revisó la base `0155da3` del [PR #263](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/263). La aplicación y la infraestructura coinciden con `f9f2bd5`, la revisión de la [campaña de seis familias](stage-3-acceptance.md). Esta revisión comprende controles locales, el ensamblado de dev y la evidencia de la campaña. Las pruebas de volumen y recuperación se mantuvieron fuera de Celcer. No se accedió a producción.

| Control | Resultado observado | Límite |
|---|---|---|
| Acceso y custodia | Dos clientes separados, 20 rutas JWT con ámbito, firma de las seis familias en Celcer y control de acceso cruzado en pruebas | Una empresa real en dev. Cuatro empresas sintéticas en local |
| Protección y continuidad | Cuatro buckets privados cifrados con KMS y versionados, dos con Object Lock. Dos claves con rotación. Tabla con protección de borrado y PITR de 35 días | Configuración del ensamblado de dev. No demuestra una restauración |
| Operación | 12 colas cifradas, 15 funciones. Al cierre del punto 13 hubo 33 alarmas en OK y DLQ vacías | La ventana de seis minutos incluía actividad de fondo |
| Transporte de prueba | Un envío aislado por SES y dos adjuntos recibidos | Sin activar correo externo en la API |
| Recuperación | Dos ejecuciones locales y reinicios del importador en 250. Verificación de conmutación y retorno con controles negativos | Pendientes la recuperación física y los tiempos de recuperación |
| Entrega fiscal | Seis RIDE y registro del canal físico de las seis familias | En una [prueba posterior](issue-259-celcer-delivery.md) se acreditó el correo con marca de 01 según el ADR 013 actualizado |

## Archivos

- [Plan de salida](dev-to-production.md). Se retiran las indicaciones de crear otro entorno de certificación o probar volumen contra Celcer.
- [Prueba de conmutación](../../tests/acceptance/test_restore_switch.py). Siete casos adicionales de inventario inseguro con rutas coincidentes.
- [Correo de dev](../runbooks/dev_ses.md). Separación del canal físico, la prueba aislada de transporte y el procedimiento retirado de simuladores.
- [Matriz T5.16](T5.16.md) y [recuperación](../runbooks/restore.md). Son los criterios para distinguir una comprobación local de una recuperación física.

## Invariantes de AGENTS.md tocados

Se revisaron admisión, reserva y numeración (1–3), evidencia de despacho y turno (4–6), ambiente y aislamiento (7 y 10), supresión (8), continuidad del historial (9), retención (11) e independencia e idempotencia de efectos (12–13). No se alteraron el contrato REST, el esquema, el código de aplicación ni la configuración de los proveedores.

## Pruebas

### Cuatro lotes interrumpidos en la fila 250

Se usaron cuatro lotes simultáneos en línea de 500 filas, uno por empresa, con dos trabajadores de importación y series independientes de caja. El controlador local reutilizó [la carga multiempresa](../../tests/acceptance/multi_issuer_load.py) y [el patrón de recuperación](../../tests/acceptance/test_batch_load.py). Cada lote se volvió a admitir con su identidad original. Se exigió el mismo identificador, se interrumpió el proceso tras persistir la posición 250 y se comprobaron 250 filas aceptadas en cada caso. El publicador concilió la intención y un importador nuevo completó el lote. Una repetición adicional devolvió `ALREADY_DONE`.

| Empresa sintética | Filas | Caja | p95 de admisión de caja en ms | Máximo intervalo masivo de recepción / consulta en segundos virtuales | Eventos |
|---|---:|---:|---:|---|---:|
| 1 | 500 | 80 | 0,559 | 4 / 4 | 4.602 |
| 2 | 500 | 80 | 0,481 | 4 / 4 | 4.601 |
| 3 | 500 | 80 | 0,503 | 4 / 4 | 4.602 |
| 4 | 500 | 80 | 0,494 | 4 / 4 | 4.601 |

Cada empresa registró 40 ventas durante la importación y 40 en la fase de despacho. Al alcanzar el límite, las cuatro rechazaron otro lote con 429 sin consumir saldo. Los cuatro cierres devolvieron la capacidad. Hubo 2.320 firmas, recepciones únicas, consultas y autorizaciones locales. Para cada documento se cotejaron emisor, cliente, intento, firma, XML autorizado, huella del RIDE y clave extraída del PDF. Se verificó el historial continuo de cada empresa. Hubo 4.959 reintentos internos de emisión y cero de consulta. Los tiempos de admisión corresponden al proceso en memoria, sin la red de AWS.

El p95 de admisión mide la respuesta de la API. Para caja, el p95 desde la admisión hasta el inicio de recepción fue de 141,2 a 144,2 segundos virtuales por empresa, con máximo de 160. Las primeras 160 ventas ya estaban admitidas antes de iniciar el despacho. Hubo demanda masiva simultánea y el límite del ensayo era de dos inicios por segundo, uno para masivo. Entre la recepción y la autorización transcurrieron como máximo cinco segundos virtuales. No hubo solicitudes reales al SRI.

Como comparación se mantuvieron los cuatro lotes, cortes, 320 ventas y límites. Se distribuyó la caja en grupos de cuatro ventas cada 25 segundos virtuales durante el despacho, sin la ráfaga inicial. Se volvieron a comprobar los 2.320 documentos y sus adjuntos. El máximo de caja hasta el despacho bajó a cuatro segundos virtuales y se mantuvo el máximo de cinco segundos desde recepción hasta autorización. El mayor p95 local de admisión fue de 1,827 ms. Cambió el patrón de llegada de caja, sin cambios de código de aplicación ni de cuota. El caso simultáneo conserva la espera de 160 segundos y debe considerarse al acordar el volumen de cada cliente.

En la primera ejecución el verificador temporal intentó cotejar las evidencias sin indexarlas. Se corrigió la herramienta y se repitió la carga completa desde un estado nuevo. La tabla usa solo la segunda ejecución. La caída inyectada corresponde al importador, no a la restauración de la tabla ni a una caída del SRI.

### Recuperación y aislamiento

Dos ejecuciones de `tests/acceptance/test_restore_*.py` aprobaron las mismas 164 pruebas cada una sobre la base. Otras 432 de infraestructura, composición, seguridad, firma, entrega, lotes y consulta pasaron con 14 integraciones excluidas. Huellas respectivas `aa0e3424875b` y `0a5bf38474fd` calculadas con los 12 primeros caracteres de SHA-256 de los nombres JUnit ordenados y separados por saltos de línea. No sumar estas selecciones a la suite general.

La revisión encontró una laguna en las pruebas. Con un inventario observado distinto del esperado se detectaba la diferencia por su huella, aunque se retirara el control de escritores anteriores. Si ambos inventarios coincidían, las 53 pruebas originales de conmutación no detectaban la eliminación de ese control. El código vigente sí lo aplica en [SwitchInventory](../../src/invoicing/application/restore/switch_inventory.py).

Se amplió la prueba parametrizada del plan que coincide con las rutas observadas. Se incluyeron escritores anteriores y eventos sin publicar con conteo positivo o desconocido, admisiones o barrido sin pausar e ingreso aún en modo solo S3. Pasaron 60 casos de conmutación. La selección de recuperación ampliada pasó dos veces con 171 pruebas por ejecución y huella `184a2c52a047`. Se comprobó en procesos aislados que se importaba el código modificado y se usó una excepción de control antes de interpretar las mutaciones.

| Cambio provocado en una copia desechable | Pruebas que detectaron el cambio |
|---|---:|
| Excepción de control en la transición de autorización | 7 |
| Omitir el reintento local por contención | 2 |
| Sustituir la identidad física de la tabla por una constante | 3 |
| Permitir retorno sin contar admisiones comprometidas | 3 |
| Omitir el control de escritores anteriores | 2 |
| Omitir el control de eventos pendientes | 2 |
| Omitir por separado las pausas de admisión y barrido o el modo de ingreso | 1 por cada cambio |

En la base pasaron 1.746 pruebas locales. Tras incorporar los siete casos pasaron Guard, Ruff, formato, mypy sobre 768 archivos, construcción de la distribución y 1.753 pruebas locales. Las integraciones se excluyeron. Las copias con variantes de aplicación se eliminaron al terminar cada prueba.

### Correo

El inventario privado de dev contiene un remitente y dos destinatarios. La consulta de SES confirmó el remitente y la cuenta habilitada. En el corte previo a la integración no había un conjunto de configuración de envío ni identidades de destinatario verificadas en SES. Se validaron fuera de línea XML y PDF sintéticos, con clave coincidente y firma de prueba. El titular autorizó una única entrega al primer buzón de su lista. Se comprobó la ausencia de supresión y se usó el SDK de SES v2 con un intento máximo y constancia local previa. No se modificaron recursos ni se usaron documentos o certificados de Celcer.

El 20 de diciembre a las 17:35 de Ecuador continental, SES aceptó un mensaje de prueba con HTTP 200. Prefijo `[DEV]`. Huellas SHA-256 abreviadas de los archivos enviados, XML `289b4aa6727c` y PDF `0b6a95f78303`. CloudWatch registró una entrega en la métrica regional de SES en el minuto del envío. El titular confirmó la recepción de ambos adjuntos en el buzón. La métrica es agregada. Esta prueba acredita el transporte de dev por separado del worker de la API.

## Desviaciones de la arquitectura

Ningún cambio de arquitectura. No se reprodujeron fallos contra el SRI ni se restauraron instalaciones retiradas. Los resultados locales no miden los tiempos de recuperación de AWS, el consumo real de STS y SSM en frío ni el costo facturado.

## Preguntas para el arquitecto

El [plan de implementación](../IMPLEMENTATION_PLAN.md) sitúa T5.15 fuera de AWS dev. Para una ejecución física falta determinar el destino aislado admisible, los responsables de las aprobaciones y el retorno verificable. El [procedimiento de restauración](../runbooks/restore.md) excluye expresamente dirigir el ensayo a Celcer.

## Pendiente para Francisco

| Seguimiento | Evidencia necesaria | Responsable |
|---|---|---|
| T5.15 y T5.16 | Dos recuperaciones físicas del mismo corte, procedencia, conciliación, cambio y retorno, RPO y RTO. Casos P-02, P-03, P-05, P-09 y P-12 | Operaciones y responsable ERP |
| P-15 | Contrastar los límites del firmante y el costo atribuible en un entorno permitido. El [modelo por mil](issue-259-volume-cost.md) sigue siendo el criterio del punto 11 | Operaciones |
| #77 | Casos 1, 5, 7 y devolución de 05 si se presentan de forma natural. Mantener las dos consultas previas sin reenvío | Operaciones, sujeto a respuesta del SRI |
| Salida | Dictamen del candidato, requisitos por emisor y por tipo de [§15](../architecture/ARCHITECTURE_v3_4.md), acuerdo ERP, canal de entrega habilitado, revisión de privacidad y autorización independiente | Codelabs y cliente piloto |

La auditoría de preparación es distinta de la aprobación de producción. Ninguna autorización de esta campaña habilita ambiente fiscal 2.
