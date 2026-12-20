# T3.12 · Dev contra Celcer · #77

## Resumen

Codelabs opera la API REST en AWS dev contra el SRI de pruebas, ambiente 1. El 19 de diciembre de 2026 en Ecuador se autorizó la primera factura de la serie exclusiva de la campaña. La nueva campaña masiva usa la serie independiente `001-998`, autorizada por el titular con corte cero. La entrega es física.

La base verificada fue `origin/dev@821fb62` con el delta local de #77 en `feat/issue-77-dev-celcer`. Antes del cambio de recuperación, los SHA-256 abreviados de los paquetes de despacho eran `6266ba708012` para interactivo y `465ba9503661` para masivo tras el segundo ajuste. No se publicó una revisión Git del delta. Las horas de la evidencia que sigue corresponden al 20 de diciembre en UTC.

## Resultado de las 500 facturas

**Despacho completo y cierre fiscal pendiente.** El 20 de diciembre de 2026 a las 05:34:45 UTC, equivalentes a las 00:34:45 en Ecuador continental, las 500 filas de `001-998` tenían resultado de recepción. La API REST confirmó 498 autorizadas (99,6 %) y dos en conciliación. El campo `countsAreFinal` seguía en `false`. El cursor pasó a 501 y la serie continuó habilitada. Se efectuó una sola admisión lógica y se reutilizó el lote. No se emitieron otras 500.

| Objetivo | Resultado observado | Estado |
|---|---|---|
| Admisión e idempotencia | 202 y repetición con el mismo identificador. 500 posiciones únicas verificadas con sus referencias e identificadores derivados al leer todas las páginas. | Cumplido |
| Despacho | 500 envíos con un solo par de solicitud y resultado por documento. Último resultado a las 05:34:20 UTC, 34 min 10 s desde la solicitud. | Cumplido |
| Flujo ante código 70 | Las filas 43 y 337 tenían clave cotejada, `authorizationHoldsTurn=false` y consulta pendiente. Se autorizó hasta la fila 500. | Cumplido |
| Autorización | 498 XML de autorización cotejados por versión, hash, clave y firma. Las dos filas con 70 aún esperan decisión del SRI. | Pendiente 2 |
| XML y firma | 500 comprobantes de ambiente 1 con validación XSD, XAdES y verificación de la firma frente al certificado de Codelabs. | Cumplido |
| RIDE | 498 PDF autorizados con integridad y texto cotejados contra la clave y la serie. Sin RIDE autorizado para las dos pendientes. | 498 de 498 exigibles |
| Límites internos | 500 adquisiciones de recepción y 508 de autorización en las ventanas observadas hasta las 05:34:25. Máximo de una por segundo y operación en masivo. | Cumplido |
| Recuperación | Se verificaron consultas automáticas en AWS. La caída total y tres emisores simultáneos se probaron localmente. | Parcial en entorno real |
| Colas | De las 12 colas de dev, solo la de autorización tenía dos mensajes. Cero en las seis colas de fallos. Cero intenciones vencidas en la comprobación de las 05:34:45. | Sin atasco en el corte |
| Costos | Subtotal de operaciones de DynamoDB medido por ventana. Facturación consolidada pendiente. | Parcial |

| Despacho de recepción | Filas | Autorizadas | Pendientes | Primera y última recepción UTC | Ritmo entre extremos |
|---|---:|---:|---:|---|---:|
| Previo al ajuste de acuse | 1–10 | 10 | 0 | 05:01:33–05:08:25 | Incluye espera de la 5 |
| Acuse corregido | 11–360 | 348 | 2 | 05:15:18–05:29:11 | 25,14/min |
| Acuse y recuperación gradual | 361–500 | 140 | 0 | 05:29:17–05:34:20 | 27,52/min |

El ritmo es el número de intervalos entre respuestas dividido por los minutos transcurridos entre los extremos. Se verificó la transición de versión en los registros de intento de las filas 350–500. Las últimas 140 contienen los nuevos atributos del circuito, sin sondas, con versión cero. Ambas operaciones estaban disponibles. Las diferencias de ritmo entre segmentos no permiten atribuir mejoras de rendimiento al cambio.

A las 05:34:45 la fila 43 acumulaba seis consultas y la 337 cuatro. Había una única intención activa de autorización por cada una. A las 05:36:41 la 337 ya registraba su quinta consulta automática y mantenía el turno liberado. A las 05:36:49 ambas seguían en conciliación con próximos sondeos programados para las 05:46:06 (337) y 05:49:22 (43) UTC. Se repitió el control de vencimientos sin hallar intenciones vencidas. El sondeo fiscal continúa en AWS. Se retiraron los tres lectores locales de seguimiento continuo tras el cotejo. El cierre requiere volver a contrastar las dos decisiones con los archivos y los contadores definitivos. Una espera prolongada se escala sin generar una nueva clave.

## Preparación de la prueba de 500 facturas

Con la serie anterior congelada y la nueva inicializada desde cero se verificaron los dos paquetes de despacho, la cadena del certificado y la CRL. Se eliminó individualmente el último mensaje demorado por coincidencia de emisor, documento e intención cancelada. Confirmadas 12 colas vacías, seis mapeos habilitados y 33 alarmas en OK antes de iniciar.

El 20 de diciembre de 2026 a las 00:00:10 de Ecuador continental se solicitó por REST un único lote de 500 facturas para consumidor final, sin correo, de la serie 001-998. La API devolvió 202 y el mismo identificador en la repetición con idéntica clave. La huella abreviada del lote es `e79f37aa30d8`. La lectura paginada a las 05:00:48 UTC confirmó 500 posiciones únicas y coincidencia de las referencias externas y los identificadores derivados. El avance se comprueba por documento y las autorizaciones solo se contabilizan como verificadas después de cotejar XML, firma y RIDE.

### Mediciones separadas del mismo lote

La fila 5 tuvo un RETRY interno a las 05:01:43 UTC. El reconciliador recuperó la intención y a las 05:08:08 se registró APPLIED. Se verificó un único envío fiscal, con autorización y PDF. La fila 11 registró RETRY a las 05:08:26 con versión 2, una publicación y sin reducción de visibilidad. Ambos casos precedieron al envío de esas filas al SRI.

Se reprodujo en memoria la carrera entre la confirmación de publicación y un conflicto en la escritura del consumidor. La versión podía cambiar solo por publicarse el mensaje y generar un acuse incorrecto. Los registros son compatibles con esa causa sin acreditar la lectura inicial. La misma reproducción después de corregir devuelve un fallo parcial y un ajuste de visibilidad. Se conserva el acuse ante diferimientos persistidos. Véase la [decisión de autopublicación](../architecture/decisions/consumer_self_publication.md).

| Corte UTC | Versión del despacho masivo | Resultado |
|---|---|---|
| 05:11:42 | Antes del ajuste de acuse | 1–10 autorizadas y verificadas. 490 en espera. |
| 05:11:58 | Cambio de paquete exclusivo de `issue-bulk` | Hash confirmado en AWS. Plantilla en UPDATE_COMPLETE sin reemplazo. |
| 05:12:16 | Después del ajuste | Mismo lote, mismas 10 autorizadas y mismo cursor en 11. La fila 11 ya tenía su reintento anterior programado. |
| 05:28:57 | Antes de la recuperación gradual | 349 autorizadas, 2 en conciliación y cursor 354. |
| 05:29:21 | Después de la recuperación gradual | 358 autorizadas, 2 en conciliación y cursor 363. Los tres hashes coinciden. |
| 05:30:34 | Seguimiento | 390 autorizadas, 2 en conciliación y cursor 395. |

La primera intervención se limitó a `issue-bulk`. La siguiente cubrió los tres consumidores SOAP. El cambio de acuse también llegó entonces al interactivo y al consultor de autorización. Importación y entrega conservan sus paquetes previos. El intento de la fila 361 es el primero con los atributos de recuperación. El lote combina versiones y un solo emisor. La fila 11 ya estaba diferida al aplicar el ajuste de acuse.

## Recuperación gradual del SRI

En [§8 y ADR 004](../architecture/ARCHITECTURE_v3_4.md) se separan recepción y autorización por ambiente. Las cuotas de caja, las reservas por emisor y la admisión permanecen independientes de la caída de una operación SOAP. Las llamadas nuevas a la operación suspendida esperan en el mecanismo de intenciones persistidas. Al reaparecer trabajo elegible, una sonda toma los cupos con condición de propietario y versión. Se exigen dos respuestas válidas consecutivas. Los errores técnicos repetidos elevan la espera de 30 a 300 s. Una respuesta fiscal válida puede indicar rechazo y a la vez confirmar que el servicio responde.

El 20 de diciembre el conjunto de cambios en AWS dev modificó código y metadatos de `issue-bulk`, `issue-interactive` y `authorization-poller`. Se verificaron la plantilla anterior, las diferencias de archivos y el SHA-256 de cada paquete anterior. La única incorporación fue `soap_circuit.py`. CloudFormation terminó en `UPDATE_COMPLETE` con cero reemplazos. SHA-256 abreviado del paquete activo `64d6a2baf301`. Sin cambios de permisos, alarmas, colas, tablas, tasas o certificados. Se retiró la versión temporal de la plantilla. Una síntesis completa modificaría también las referencias de código del resto de las funciones. Se excluyeron del cambio.

### Evidencia de fallos controlados

| Caso local | Comprobación |
|---|---|
| Tres emisores y caída de recepción | El servicio de autorización conserva cupo. Solo un emisor obtiene la sonda. Tras dos respuestas válidas los tres obtienen cupo normal. |
| Caída prolongada y sonda abandonada | Pausas de 30, 60, 120, 240, 300 y 300 s más dispersión. Una reserva anterior pierde la capacidad de cerrar la nueva. |
| Incertidumbre de recepción y caída de autorización | Una recepción, cuatro consultas incluidas dos fallidas. Recuperación automática sin retransmisión y con un único avance de serie. |
| Circuito abierto a la hora de escalar | Se registran las alertas de 1 h y 24 h sin inventar consultas. |
| Conflicto entre aprobación de R1 y actualización del circuito | Antes de corregir quedaban tres solicitudes y dos resultados. El sucesor derivado produce dos pares exactos incluso si cambia el reloj. |
| HTTP 503 con compresión inválida | Antes escapaba la excepción de lectura. Ahora se registra incertidumbre y se abre el circuito de recepción de inmediato. |

No se interrumpió Celcer ni se generaron llamadas artificiales de prueba. Las pruebas de caída completa y de tres emisores usaron reloj y dependencias locales. En AWS se verificó operación real con una sola empresa. La recuperación conserva los turnos ante incertidumbre genuina según P-14. Una firma bloqueada puede seguir deteniendo su propia serie. La reanudación de las sondas depende de que haya trabajo elegible.

### Consumo y alarmas de la campaña

Entre las 05:00 y 05:35 UTC, CloudWatch publicó los 35 puntos de un minuto de lectura y escritura tanto de la tabla de dev como de su índice. La tabla consumió 64.647 unidades de lectura y 122.978 de escritura. El índice consumió 572,5 y 21.417 respectivamente. Aplicando [DynamoDB Standard bajo demanda en Virginia](https://aws.amazon.com/dynamodb/pricing/) a USD 0,125 por millón de lecturas y USD 0,625 por millón de escrituras, el subtotal de operaciones de esa ventana es **USD 0,09840**. Incluye el monitoreo y la actividad de la tabla durante ese intervalo. Excluye tráfico posterior, almacenamiento, copias, Lambda, colas, objetos, cifrado, identidad, API y observabilidad. La factura consolidada de la campaña sigue pendiente.

La misma ventana registró 2.343 invocaciones de despacho masivo y 576 de autorización, sin errores ni limitaciones de Lambda reportadas. Estos conteos incluyen trabajo interno. Las llamadas fiscales se comprueban de manera independiente por el diario y el limitador. El circuito añade una lectura fuerte al solicitar cupo y otra al calcular el diferimiento cuando se deniega. El estado sano sin sonda evita escrituras adicionales en el registro del circuito.

`ExpiredIntent` inició acciones SNS exitosas a las 05:17:40 y 05:26:40 UTC. El umbral es una sola muestra por minuto. El conciliador incrementa la métrica cuando observa una intención con plazo vencido en ese instante. La métrica agregada no identifica la fila. También se registró una muestra por minuto a las 05:30, 05:32 y 05:33. En el corte de las 05:30:29, la consulta de los 16 segmentos del índice de vencimientos y lectura fuerte de los candidatos devolvió cero intenciones vencidas. A las 05:36, 32 alarmas estaban en OK y solo `ExpiredIntent` seguía en ALARM. Se conserva la alerta operativa.

### Validación local del cambio de recuperación

```text
fab guard --target 821fb62
Guard: no findings.
uv run ruff check .
All checks passed!
uv run ruff format --check .
973 files already formatted
uv run mypy src
Success: no issues found in 487 source files
uv run mypy --strict src infra simulators tests
Success: no issues found in 760 source files
uv run pytest -m "not integration"
1678 passed, 37 deselected in 47.01s
fab qa --unit-only
pytest (unit): 1678 pruebas
```

La primera selección dirigida incluyó por error la variante de aceptación en AWS y se detuvo en su comprobación local de cuenta. La ejecución final excluyó las integraciones. Los dos defectos detectados en revisión se reprodujeron y se corrigieron. La verificación independiente repitió la carrera de R1, el fallo de descompresión y la sustitución de la sonda. El control de alcance compara una copia del worktree con `origin/dev@821fb62`.

## Turno de serie y código 70

El [ADR 014 y §7.2](../architecture/ARCHITECTURE_v3_4.md) separan el avance de serie de la consulta fiscal. El SRI indica que una clave en procesamiento debe consultarse sin reenviar ni renumerar ese documento. La decisión de continuar con el siguiente número corresponde a Codelabs. Se exige una respuesta SOAP inequívoca, coincidencia con la clave firmada y código 70 exclusivo. El diario guarda el hash y la constancia del cotejo. La transición exige versión e intento vigentes, mantiene la conciliación y las alertas y despierta al sucesor una vez. La autorización tardía no vuelve a mover el turno.

La revisión independiente detectó que los resultados anteriores ya tenían hash, y que un XML ambiguo podía ocultar otros mensajes. Se exigió la marca nueva `processingKeyVerified`, contenedores únicos y campos escalares sin duplicados. La prueba P-14(f) reproduce una interrupción entre registrar el resultado y confirmar la transacción. También se comprobaron autorización tardía, corrección con permiso y recuperación con evidencia definitiva. Un resultado antiguo sin la marca, una mezcla de códigos y la incertidumbre de transporte conservan la protección.

La actualización de CloudFormation en dev terminó en `UPDATE_COMPLETE`. Solo cambió el paquete de los despachadores interactivo y masivo. Se verificaron ambos hashes y las diferencias de los cinco módulos del paquete frente al ensamblado del conciliador. La síntesis completa también actualizaría los enlaces al paquete de las otras trece funciones en un despliegue posterior. No se cambió producción.

## Limpieza de dev

Con autorización del titular se retiró el lote descartado mediante el cruce de las 500 posiciones del manifiesto con los identificadores derivados, las cabeceras, las referencias externas y el índice de numeración. Se eliminaron 4.410 registros de la tabla, 206 versiones fiscales y dos versiones del diario. La excepción de retención se limitó a los objetos elegidos y se verificó la restitución de las dos políticas originales. La serie anterior queda congelada para impedir reutilización. El certificado y la factura individual se preservan. El SRI administra los registros recibidos en su plataforma. El trail y la recuperación de la tabla compartida mantienen sus plazos de retención.

El feed conserva su secuencia máxima y su nueva generación invalida los cursores anteriores. La primera publicación nueva corresponde al evento 1115. Verificación REST previa al nuevo envío con `snapshot` HTTP 200 y solo la factura individual autorizada, `changes` HTTP 200 sin eventos desde el corte y HTTP 410 `FEED_RESYNC_REQUIRED` al intentar recuperar el historial fuera de la ventana.

## Reducción de costos en dev-celcer

El 20 de diciembre UTC, dos cambios de CloudFormation terminaron en `UPDATE_COMPLETE`. Se creó la alarma regional y se esperó a que estuviera en OK, con las acciones habilitadas y el tema SNS original. Después se retiraron las 14 alarmas individuales de `Throttles` y se actualizó solo el paquete del conciliador. Los 4.082 archivos del paquete coincidían con el anterior salvo `composition/reconcile.py`. Se comprobó el hash en Lambda. El programador, su permiso y la política de la cola conservan sus identificadores físicos y sus definiciones. El ajuste de costo precedió al cambio de los dos despachadores.

| Concepto | Antes | Después | Efecto |
|---|---|---|---|
| Alarmas de Celcer | 46 | 33 | Las 33 permanecen habilitadas con acciones y una suscripción confirmada. Las referencias a métricas de las plantillas bajan de 53 a 40. |
| Rechazos de invocación | 14 alarmas por función | Una regional para 15 funciones | Se mantiene el umbral de un rechazo en cinco minutos. Se incluye el RIDE. El aviso pierde el nombre de la función y puede agrupar incidentes simultáneos. Investigar mediante `FunctionName`. |
| Control de correo | 15 muestras en 15 minutos | Se omite en entrega exclusivamente física | A la frecuencia anterior se evitan 43.200 ciclos en 30 días. Cada ciclo consultaba el control de SSM y los créditos de DynamoDB y publicaba una métrica. La conciliación fiscal sigue cada minuto. |
| Seguimiento REST | Una emisión por proceso independiente | Dos GET HTTP 200 con una sola emisión HTTP 200 | Se comprobó el resumen real del lote dos veces. Cada proceso nuevo vuelve a autenticarse. El seguimiento interno de contadores no solicita tokens. |

La diferencia de 13 métricas simples a USD 0,10 por mes equivale a **USD 1,30 mensuales brutos** en [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) antes de franquicias y prorrateo. Cada emisión evitada representa USD 0,00225 a la [tarifa de Cognito](https://aws.amazon.com/cognito/pricing/) observada. Son estimaciones independientes de los cargos históricos. El costo neto del mes y el costo final de la campaña siguen abiertos.

En la ventana 04:00–04:30 UTC, con el lote pendiente, la tabla de Celcer y su índice consumieron 1.664 unidades de lectura y 296 de escritura. A las tarifas de §13 equivalen a USD 0,000393 por esas operaciones de [DynamoDB](https://aws.amazon.com/dynamodb/pricing/on-demand/). El valor excluye almacenamiento y copias. No representa una jornada con emisión continua.

Las dos alarmas de Cognito estaban en OK. El cliente temporal había solicitado un token por ejecución. La herramienta de [seguimiento](../runbooks/dev_celcer.md#seguimiento-y-costo-en-dev) limita los GET al origen y alcance de lectura y reutiliza la credencial en memoria durante el [75 % de su vigencia](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-tokens-caching-tokens.html). Con cuatro horas de validez, la ventana de reutilización es de tres horas. No se modificaron los clientes de Cognito, los permisos del ERP ni el umbral de doce emisiones por hora.

Entre 04:16 y 04:31 UTC hubo 75 invocaciones del conciliador y 15 muestras de `EmailControlClosed`. Entre 04:32 y 04:34 hubo diez invocaciones, cero errores, cero rechazos y ninguna muestra del control. A las 04:34:12 las 33 alarmas estaban en OK. La alerta de conciliación se emite una sola vez al vencer el plazo. Salir de ALARM indica que el evento salió de la ventana de evaluación.

## Corte tras el retiro de los simuladores

El 20 de diciembre de 2026 a las 04:06 UTC se verificó una única aplicación fiscal en AWS dev. El [ADR 013](../architecture/decisions/dev_celcer.md) sustituye la convivencia de los dos entornos. Los conteos anteriores de esta campaña describen cortes previos.

| Verificación | Resultado |
|---|---|
| Aplicación | Una API, un pool de Cognito, una tabla, 15 funciones, seis mapeos activos, 12 colas, cuatro parámetros y cuatro buckets de Celcer. |
| Alarmas | De 119 a 112 por la depuración inicial y a 46 tras retirar las 60 históricas y las seis del ensayo. Un tema SNS, suscripción confirmada. |
| Simuladores | Retiradas las instalaciones de SRI y correo, sus trabajadores, roles, orígenes, 23 colas, logs, configuración SES, API, pool y parámetros históricos. Se comprobaron vacías las colas antes de la baja. |
| Datos | Seis tablas retiradas, incluidas dos restauraciones con origen verificado mediante CloudTrail. Cero copias antiguas en el inventario de DynamoDB. Nueve buckets retirados con 49.970 entradas versionadas. Se eliminaron los paquetes y plantillas de CDK atribuidos al entorno. El único ZIP restante corresponde a la aplicación Celcer. |
| Claves | Las tres claves exclusivas retiradas están en `PendingDeletion`, con eliminación programada por KMS para el 26 de diciembre de 2026 a las 23:02 de Ecuador continental. Se verificaron las dos claves distintas de Celcer habilitadas. |
| Continuidad | Se preservan la factura individual autorizada y el alta de custodia. |

El cambio de la pila `invoicing-dev-stage2` retiró 236 recursos de su plantilla y conservó exactamente el único CloudTrail, su bucket y su política. Se comprobaron sus identidades físicas y el registro activo. Esta pila sigue dando servicio a la auditoría de Celcer. Las trazas de control de AWS conservan su retención normal. El rol `GithubDeployDev` perdió las autorizaciones para desplegar la fundación anterior y solo lee la versión del bootstrap. Se verificó el cambio de la política sin reemplazar la identidad.

El titular autorizó expresamente el borrado irreversible de los datos de simulación, la excepción de gobernanza y los permisos temporales de retirada. El expediente histórico #208 se eliminó sin migrarlo. Las protecciones de los documentos de Celcer permanecieron intactas. Se solucionaron denegaciones de baja de CloudFormation con permisos acotados y se comprobó su retirada. Organizations bloqueó la modificación del rol del transporte y la eliminación de sus colas. Con autorización específica se verificó un único destino, la cuenta dev, y exactamente los ARN de las once colas y los dos roles del ensayo. Solo se retiró esa política exclusiva. Se confirmó la desaparición de los 13 recursos.

En ese corte, 45 alarmas estaban en OK y `M2mTokensIssued` en ALARM por alcanzar 12 emisiones del mismo cliente en una hora. Se hicieron varias consultas REST desde procesos independientes durante la validación. Para seguimiento de contadores usar lectura fuerte y reutilizar el token vigente en las comprobaciones REST. Se mantuvieron el umbral y la notificación.

La síntesis general de dev contiene solo auditoría e identidad. La selección explícita de Celcer contiene solo sus dos pilas. Se cotejaron localmente las seis plantillas de producción y evidencia con las anteriores sin diferencias. No se accedió a esas cuentas. Las pruebas de integración que dependían de la API simulada retirada quedan fuera de ejecución en dev. La síntesis de prueba se restringe a una cuenta ficticia. No se acreditó recuperación regional.

## Archivos

| Archivo | Cambio |
|---|---|
| [ADR 013](../architecture/decisions/dev_celcer.md), §1.1 y [procedimiento](../runbooks/dev_celcer.md) | Dev para ambiente 1 y producción para ambiente 2. El piloto anterior sale de la operación. |
| `infra/app.py`, `stage2_*.py`, `pilot_api.py`, `m2m_events.py` | Ensamblado exclusivo, emisión individual y masiva, custodia, permisos y monitoreo separados. |
| `composition/dev_celcer.py`, `runtime.py`, `soap.py` | Comprobación de identidad de los recursos, orígenes y destino fiscal. |
| `certificate_scope.py`, adaptadores de custodia y políticas IAM | Separación del parámetro de contraseña por despliegue, etiquetas de sesión y contexto de cifrado. |

## Invariantes de AGENTS.md tocados

| # | Cómo se garantiza | Prueba que lo demuestra |
|---|---|---|
| 1, 2, 3, 4 y 13 | Se conservan admisión, turno, evidencia inmutable e idempotencia. | Pruebas de admisión y despacho, replay real y comprobación del par de recepción. |
| 5 y 6 | Una serie con corte verificado y avance condicional. Sin reenvío operativo. | Trazas de reintentos y contador de serie. |
| 7 y 10 | Solo dev-celcer admite esta credencial. El material no entra al repositorio. | `test_dev_celcer.py`, `test_dev_celcer_stack.py`, `test_aws_certificate_store.py`, comprobación del despliegue y la firma. |

## Pruebas

```text
uv run ruff check .
All checks passed!
uv run ruff format --check .
972 files already formatted
uv run mypy src
Success: no issues found in 486 source files
uv run mypy --strict src infra simulators tests
Success: no issues found in 759 source files
uv run mypy --strict --explicit-package-bases tools/celcer_read_auth.py
Success: no issues found in 1 source file
uv run pytest -m "not integration"
1662 passed, 37 deselected in 43.56s
```

En la copia del delta sobre `821fb62`, `fab guard` terminó sin hallazgos. La rama local dev del checkout principal estaba 423 commits detrás. El perfil de QA local aprobó 1.662 pruebas con el mismo filtro. La revisión independiente verificó los enlaces de los componentes y originó dos correcciones, el procedimiento de parámetros y pruebas persistentes de las rutas de alta y lectura. La campaña fiscal se ejecutó separada de pytest. P-07 y P-09 tienen evidencia parcial. P-15 exige varias series, caja concurrente y reinicio controlado en simulación.

### Despliegue, seguridad y aislamiento

El diff contra AWS solo añadió `invoicing-dev-celcer-foundation` y `invoicing-dev-celcer-stage2`. Ambas finalizaron en CREATE_COMPLETE. Antes del alta se comprobó identidad STS, trail activo, 979 ejecuciones no reservadas antes de asignar 21, tabla vacía, cuatro buckets sin objetos, versionado, bloqueo de acceso público, claves distintas para datos y credenciales y Object Lock fiscal. Se configuraron y verificaron los parámetros de feed, identificación de destinatarios y control de correo antes de Stage 2.

Se verificaron 14 funciones con contexto de ejecución, seis fuentes de eventos propias, 12 colas vacías, dos clientes M2M independientes y tres despachadores con destino Celcer. El generador de RIDE usa su propia configuración. No se copiaron contenidos históricos ni se modificaron las series o el lote aislado #208.

La firma histórica validó con el certificado público. La cadena se comprobó con raíz e intermedia de [Security Data](https://www.securitydata.net.ec/wp-content/downloads/Normativas/p_certificacion/declaracion.pdf) y CRL firmada vigente. El PKCS#12 coincidió con la huella aprobada y su clave pública. Con autorización del titular, prepare, upload, password y activate devolvieron HTTP 200. Se verificaron el estado ACTIVE, el objeto versionado SSE-KMS, la contraseña en [SecureString estándar](https://docs.aws.amazon.com/systems-manager/latest/userguide/secure-string-parameter-kms-encryption.html) y la clave KMS prevista por metadatos. La concesión administrativa quedó deshabilitada. El ERP conserva solo acceso a la API para el emisor.

### Emisión y lote

| Caso | Evidencia observada |
|---|---|
| Individual, huella de documento `66cdb4e025f3` | HTTP 202 y replay con el mismo ID. Un intento RECIBIDA, consulta REST AUTHORIZED, XML con XSD y firma verificados también por libxmlsec, autorización cotejada con los bytes firmados y PDF autorizado con clave de acceso. Entrega física. |

La [ficha técnica del SRI](https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/f8d9bb36-5632-4f96-b463-b9265b55338c/FICHA%20TE%CC%81CNICA%20COMPROBANTES%20ELECTRO%CC%81NICOS%20ESQUEMA%20OFFLINE%20Versio%CC%81n%202.34.pdf) identifica los servicios. La tasa usada es el límite interno de §8 por operación, dos llamadas por segundo con una reservada para interactivo. No se encontró una cuota numérica pública por segundo en esa ficha. Cada comprobante usa los servicios individuales de recepción y autorización. Las 500 filas pertenecen al lote de la API.

### Corte intermedio de alarmas anterior a la retirada de simuladores

A las 03:47:11 UTC, SNS confirmó ambas suscripciones de correo con `PendingConfirmation=false`. Los eventos de las dos pilas Stage 2 registraron únicamente las siete eliminaciones de CloudWatch previstas. Ambas terminaron en `UPDATE_COMPLETE`. Se comparó cada plantilla resultante con la anterior y se cotejaron los identificadores de alarmas con la síntesis local. Se retiraron las dos versiones temporales de plantilla en S3.

| Destino | Antes | Retiradas | Después | Acción |
|---|---:|---:|---:|---|
| Dev histórico | 63 | 3 | 60 | SNS confirmado. Se omiten los umbrales 50 %, 20 % y 5 % con capacidad de Brevo en cero. |
| Dev Celcer | 50 | 4 | 46 | SNS confirmado. La entrega física prescinde de `UNCERTAIN`, `DEFERRED_QUOTA`, `IssuerEmailSuspended` y `BrevoReconcileInvalid`. |
| Ensayo aislado de recuperación | 6 | 0 | 6 | Vigilancia local de las seis DLQ sin acciones SNS, según `test_rehearsal_transport.py`. |
| **Total** | **119** | **7** | **112** | Todas habilitadas y en OK. |

Se mantuvieron la alerta fiscal `ReconcileOverdue`, los controles de custodia y las alarmas de colas. No se envió correo de prueba. El reconciliador de Celcer registró 155 invocaciones y cero errores en los 30 minutos consultados.

### Diagnóstico de notificaciones y consumo de la cuenta dev

Horas locales del 19 de diciembre de 2026 en Ecuador continental. CloudWatch registró dos acciones SNS exitosas del tema de Celcer y SNS contabilizó dos entregas. La alerta de custodia de las 22:16:08 se normalizó a las 22:18:08. La de `M2mTokensIssued` alcanzó 12 emisiones de un cliente en una hora a las 23:02:03. Las comprobaciones REST en procesos independientes solicitaron credenciales repetidamente. El log de eventos registró 14 emisiones entre ambos clientes desde el arranque. A la [tarifa de Cognito](https://aws.amazon.com/cognito/pricing/) de USD 0,00225 por respuesta, 14 representan USD 0,0315 estimados. Evitar procesos que soliciten otro token para cada lectura. Usar lecturas fuertes de los contadores para seguimiento operativo y [reutilizar el token vigente](https://docs.aws.amazon.com/cognito/latest/developerguide/tracking-cost-managing.html) por cliente y alcance en las verificaciones REST.

Un único informe de [Cost Explorer](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/) filtrado por cuenta de dev, con granularidad diaria, costo sin combinar y agrupación por servicio y tipo de uso, mostró los siguientes importes estimados. La consulta tiene una tarifa de USD 0,01. Las fechas de facturación son UTC.

| Servicio | 18 de diciembre, USD | 19 de diciembre, USD |
|---|---:|---:|
| DynamoDB | 0,00025 | 0,53968 |
| CloudWatch | 0,20658 | 0,23520 |
| S3 | 0,00252 | 0,19942 |
| Cognito | 0 | 0,11025 |
| KMS | 0,06452 | 0,05807 |
| Otros | 0 | 0,02994 |
| **Total estimado** | **0,27387** | **1,17256** |

La diferencia de USD 0,89869 corresponde a días previos a la campaña fiscal, iniciada el 20 de diciembre UTC. En el día 19, CloudWatch midió 717.262 unidades de escritura y 516.410,5 de lectura en la tabla retirada y su índice. No hubo consumo de la tabla Celcer en ese período. Los cargos de CloudWatch incluían USD 0,19577 por alarmas y USD 0,03943 por consultas de métricas. Los 49 tokens facturados el día 19 son anteriores a la campaña actual. El 20 todavía no tenía partidas disponibles. Aplican los [tiempos de actualización de AWS](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-what-is.html). No sumar estos importes a los cálculos operativos parciales para estimar el costo de 500 autorizaciones.

## Desviaciones de la arquitectura

El cambio de cuenta para ambiente 1 quedó formalizado en ADR 013. No hubo operación en producción, réplica a evidence ni habilitación de correo externo. La paridad fiscal de factura individual no acredita las demás familias, correo o recuperación regional.

## Preguntas para el arquitecto

Antes de producción, resolver el soporte de autorización fiscal 2. En `src/invoicing/adapters/sri_soap/soap_authorizer.py` el cliente rechaza todo ambiente distinto de CERTIFICATION. En `authorization_classifier.py:83` el clasificador solo acepta PRUEBAS. Se requiere probar separadamente destino productivo, identidad del ambiente y respuestas reales autorizadas por el responsable. La campaña de dev no habilita esos cambios. Revisar también la ausencia de proveedores en `composition/mail.py:156` para entornos externos.

## Pendientes para producción

El tiempo transcurrido por sí solo no habilita ninguna retransmisión. Para cerrar #77 quedan el resto de la matriz T3.12–T3.13, los casos de corrección y la revisión de las seis familias. La salida a producción exige además las puertas de §15, réplica y recuperación, validación de entrega y costos consolidados.

## Evaluación de salida multiempresa

**Dictamen del 20 de diciembre de 2026. Mantener el piloto en dev. Bloquear la oferta productiva de carga masiva a varios emisores.** Hay mecanismos de aislamiento de identidad, custodia y orden. Falta demostrar que un cliente saturado no consume la capacidad de los demás. Además, la ejecución de producción está desactivada en el diseño actual y dos componentes de autorización solo reconocen el ambiente 1.

El objetivo comercial debe distinguir la respuesta del ERP, el progreso de cada empresa y la resolución fiscal. Codelabs controla las dos primeras dentro de los límites contratados y de su disponibilidad. La autorización final también depende del SRI. El ERP necesita conservar su solicitud y su identidad para recuperarse si no recibe respuesta.

### Evidencia observada

Se contrastaron la rama remota `dev@821fb62`, el delta de #77 y el inventario real de dev en la región escritora. Se revisaron la [arquitectura](../architecture/ARCHITECTURE_v3_4.md), sus [reglas de implementación](../architecture/ADDENDUM_01_implementation_specs.md), [infraestructura](../architecture/ADDENDUM_02_infra_specs.md), decisiones de lotes, custodia, historial y recuperación, el [plan](../IMPLEMENTATION_PLAN.md) y la [matriz de aceptación](T5.16.md). El inventario de dev se consultó en modo lectura tras verificar la cuenta. Sin emisión nueva, inyección de fallos en Celcer, cambios de recursos ni acceso a producción o a la cuenta de evidencia.

- **Tráfico real.** Una sola empresa habilitada para emisión en dev. Dos perfiles técnicos y dos audiencias, ERP y custodia. Un único vínculo cliente–emisor. Las 20 rutas exigen JWT y permiso. La etapa HTTP no tiene límites propios por ruta. Hubo dos POST de lote 202, admisión y repetición, de 346 y 3.692 ms sin atribuir el orden. Tres GET de resumen entre 2.828 y 3.471 ms. Quince páginas de 79 a 124 ms. Son muestras de acceso desde las 05:00 UTC, insuficientes para calcular el p95 de caja. Medir arranque, acceso a datos y tiempo por ruta antes de atribuir la demora del resumen.
- **Campaña.** A las 05:49:36 UTC seguían 498 autorizadas y dos en conciliación. Las filas 43 y 337 acumulaban siete y seis consultas, respectivamente. Ambas tenían un único intento y turno liberado. Las 12 colas contenían solo las dos consultas pendientes. Las 33 alarmas estaban en OK, incluida `ExpiredIntent` desde las 05:40:40. No se detectaron intenciones vencidas en la comprobación de los 16 segmentos. Los resultados se refieren al corte indicado.
- **Capacidad desplegada.** 15 funciones, seis orígenes de eventos habilitados. Importación y despacho masivo tienen dos ejecuciones reservadas cada uno. Caja y autorización tienen cuatro cada uno. Entrega tiene dos y el conciliador seis. API, firma, generación de RIDE y publicación usan la capacidad general. El límite de cuenta era 1.000 y la parte sin reserva 979. Esa cifra no garantiza capacidad disponible para una función concreta. La tabla bajo demanda está activa, con protección contra borrado, recuperación a un instante y un índice de vencimientos compartido.
- **Versión.** Los tres consumidores SOAP usan el paquete `64d6a2baf301`. El conciliador usa `94bc08506c03` y las otras once funciones `09d9ff2f6922`. La revisión local incorpora cambios aún sin publicar. Antes de aceptar una versión se debe reproducir el despliegue desde un candidato identificado y probar el mismo conjunto de artefactos.

### Dónde se consume el tiempo

Se reconstruyeron los 139 intervalos consecutivos entre los resultados de recepción de las filas 361 a 500. En todos los casos hubo un solo intento, respuesta RECIBIDA y circuito ordinario. Se usaron `notBefore`, `sendLeaseUntil` menos 90 segundos y `authorizationBaseAt`. Los cortes corresponden a [registro y envío](../../src/invoicing/application/dispatch/dispatch_invoice.py#L99), [adquisición](../../src/invoicing/application/dispatch/soap_limiter.py#L56) y [resultado](../../src/invoicing/application/dispatch/dispatch_completion.py#L152). Son diferencias de relojes de aplicación entre funciones, con p95 por rango superior. Las etapas incluyen varias operaciones y los percentiles no se suman.

| Tramo por documento | Media | Mediana | p95 | Proporción del tiempo |
|---|---:|---:|---:|---:|
| Resultado anterior hasta inicio de registro del siguiente intento. Incluye cierre, turno, publicación, esperas y firma | 1.407 ms | 1.223 ms | 3.112 ms | 64,5 % |
| Inicio de registro hasta inicio de adquisición de cupo. Incluye evidencia, cambios de estado y lectura del XML | 210 ms | 200 ms | 284 ms | 9,6 % |
| Inicio de adquisición hasta resultado. Incluye DynamoDB, transporte y respuesta SOAP | 563 ms | 547 ms | 689 ms | 25,8 % |
| Ciclo entre resultados consecutivos de la misma serie | 2.180 ms | 1.981 ms | 3.891 ms | 100 % |

**Prioridad de rendimiento.** El 74,2 % del tiempo precedió al tramo que incluye SOAP. No se aisló la duración de red ni la contribución precisa de cada cola. Entre las 05:30 y las 05:34 UTC se midieron 109 adquisiciones de recepción, 343 invocaciones masivas, 147,4 segundos agregados de ejecución masiva y un máximo observado de una ejecución simultánea de las dos reservadas. El firmante registró 110 invocaciones y 6,4 segundos agregados. Los registros masivos muestran 329 efectos aplicados, nueve esperas de publicación y cinco reintentos. Corresponden a etapas internas. No equivalen a envíos fiscales duplicados. Medir por separado la entrega de eventos, el reclamo, la firma y la persistencia antes de cambiar conexiones o paralelismo.

La ventana completa de 35 minutos registró 3.993 escrituras del historial y 335 conflictos de escritura, unos 84 por mil. Los primeros cinco minutos alcanzaron 275 conflictos en 995 escrituras, 276 por mil. Los conflictos no equivalen a comprobantes perdidos. El primer tramo quedó cerca del umbral interno de 300 por mil. El historial diferido de [A5](../architecture/decisions/feed_sequencing.md) existe para otro montaje. La condición en `composition/runtime.py:119` y `infra/stage2_permissions.py:103–109` no lo habilita en dev-celcer. Confirmar contención por emisor antes de extenderlo.

### Riesgos y decisiones por componente

| Componente | Estado y consecuencia | Acción verificable |
|---|---|---|
| Identidad y aislamiento | Hay control de cliente, permisos, emisor y ambiente. Los lotes y sus filas también comprueban el cliente propietario. Un documento individual se autoriza por vínculo al emisor. La configuración de dev-celcer solo incorpora un cliente ERP administrado. | Antes de otro cliente, probar cuatro credenciales independientes, cuatro emisores y límites cruzados en lectura, descarga, cambios, lotes, corrección y administración. Probar revocación, rotación y caché caliente. Ver `handlers/m2m_handler.py:103–158`, `application/security/client_access.py:27–64` e `infra/stage2_settings.py:87–93`. |
| Admisión y continuidad | La confirmación duradera precede al 202. La clave de negocio incluye emisor y ambiente. El tamaño máximo de 500 por lote no limita la suma en espera. API y consultas comparten función. | **A2, bloqueante.** Reservar filas y lotes por emisor y ambiente atómicamente con la admisión, sin contar dos veces una repetición. Rechazar el exceso nuevo con 429 y Retry-After antes de comprometer. Garantizar el servicio de lo aceptado durante importación, corrección, abandono o recuperación. Conciliar reservas en vuelo y evitar que las filas con 70 consuman todo el margen de caja. Ver `admission_service.py:138–166,274–296,320–322` y `batch_importer.py:54–89`. |
| Numeración y ERP | La serie se identifica por ambiente, RUC, establecimiento, punto y tipo. La caja en la misma serie espera detrás del masivo. Un 70 exclusivo cotejado libera turno. Un fallo de firma o un resultado ambiguo puede retenerlo. | Mantener P-14, diario exportable del ERP, corte verificado y resolución de huecos. Para prometer independencia entre canales, usar series habilitadas distintas. Probar una serie detenida junto a otra sana del mismo emisor y tres emisores externos. Ver `series_identity.py:28–52`, `series_turns.py:171–209`, `sign_invoice.py:70–73`. |
| Despacho y autorización | Los límites son por operación. Hay una recepción masiva y una consulta masiva por segundo para todos los emisores. Una incidencia técnica activa el circuito común de esa operación. Un error de negocio válido no debería abrirlo. La consulta de caja y masivos comparte consumidor. | **A1, bloqueante.** Configurar límites por ambiente y operación, contrastarlos con el SRI y aumentarlos gradualmente dentro del máximo aprobado. Validar reparto y progreso por emisor, incluida la consulta, ante 429, 5xx, lentitud, entrada malformada y caída parcial. Preservar las sondas, el orden y la reserva de caja. Ver `composition/soap.py:73–74`, `soap_limiter.py:164–211` y `soap_circuit.py`. |
| Colas y recuperación | SQS agrupa por emisor. Una cola equitativa ayuda a reducir esperas de terceros, pero carece de cuota por empresa. El índice de recuperación mezcla carriles en 16 segmentos y comparte cursores y tiempo de recorrido. | **A3, bloqueante.** Separar claves, cursores y presupuesto por carril. Leer pendientes antiguos durante la transición y ensayar la reversión sin huérfanos. Ver `adapters/sqs/fair_queue.py:15`, `due_index.py:6–15` y `reconciliation_window.py:41–71`. |
| Custodia, auditoría y privacidad | Custodia exclusiva de Codelabs, credencial por emisor, ambiente y versión, permisos condicionados y gobierno separado. La ruta de escalamiento a 24 h prepara un registro con clave de acceso y rutas de evidencia. No se confirmó su emisión efectiva en los registros de AWS. | Revisar minimización, acceso y retención antes del alta externa. Mantener identificadores internos suficientes para recuperar el expediente por vía autorizada. Probar que una revocación o rotación afecta solo al emisor correspondiente. Ver `infra/signer_certificate_access.py:21–85` y `authorization_schedule.py:97–121`. |
| Historial, RIDE y entrega | Se verificaron 498 RIDE y entrega física. El correo tiene controles de cuota y supresión, pero `composition/mail.py:153–157` devuelve proveedores vacíos fuera del modo de simulación de dev. | Validar el canal contratado, sus límites, idempotencia, cuotas y bajas por emisor. Acreditar consistencia de cambios, snapshot y recuperación de cursores. Medir costo completo por mil terminales y por empresa con retención. |
| Observabilidad y soporte | `AdmissionLatency` agrupa operaciones. Las métricas habituales se dimensionan por ambiente. Un cliente puede quedar estancado mientras el resto avanza. `ReconcileOverdue` tiene alarma. A 24 h hay métrica, registro y consulta horaria. | Medir edad del pendiente más antiguo, tiempo desde el último progreso y latencias por emisor y canal, con identificadores opacos. Emitir una incidencia por causa y recuperación. La gestión ante el SRI requiere intervención operativa. Ver `composition/api.py:121–139`, `composition/metrics.py:28–37`, `infra/stage2_alarms.py:20–32`. |
| Recuperación y producción | La recuperación a un instante está habilitada. La [matriz T5.16](T5.16.md) todavía exige demostrar restauración y continuidad. Una única región escritora deja dependencia regional. | Acordar objetivos de tiempo de restablecimiento y pérdida admisible. Medirlos con recuperación autorizada, evidencia, replay, reconciliación de aceptados, supresión de correo y retorno. Comprobar integridad por emisor y ausencia de dobles envíos. |

### Bloqueos específicos del ambiente fiscal 2

1. En la definición de infraestructura, `infra/stage2_target.py:37–47` y `infra/stage2_queues.py:44–46` mantienen inactivos los consumidores de producción. Publicación, barrido y conciliación dependen también de esas condiciones en `infra/stage2_stack.py:191,222,275`. Mantener esas barreras hasta validar la configuración y la autorización de salida. Comprobar que no se aceptan nuevas emisiones con procesamiento desactivado.
2. El destino de recepción existe, pero `adapters/sri_soap/soap_authorizer.py:73` rechaza el ambiente 2 y `authorization_classifier.py:83` exige PRUEBAS. El constructor del limitador sigue usando los valores de certificación. Probar de manera independiente las respuestas de cada ambiente y el rechazo del cruce antes de habilitar tráfico.
3. El procedimiento del piloto adicional de certificación está retirado. `infra/app.py:92–120` aún define sus pilas en el diseño de producción. Comparar inventario y dependencias cuando exista autorización para esa cuenta antes de proponer una baja. No se ha comprobado que existan recursos facturados allí.
4. Completar las validaciones aplicables por familia, perfil y canal, la habilitación de correcciones, revisión de protección de datos y contratos, la réplica de evidencia, la recuperación y el costo integral de [§15](../architecture/ARCHITECTURE_v3_4.md). Limitar el alcance comercial a lo efectivamente validado.

### Capacidad y criterio de aceptación

Para cuatro empresas de 2.500 facturas hacen falta al menos 20 solicitudes de lote por el [máximo de 500](../architecture/decisions/batch_limit.md), sujeto también al tamaño en bytes. La admisión puede ser concurrente. El envío a recepción se hace por comprobante. La reserva actual de caja deja un máximo de una recepción masiva por segundo entre todos. El suelo nominal para despachar 10.000 es de unas 2 h 47 min. Las consultas corren en paralelo con presupuesto propio y las pendientes pueden demorar el cierre.

El objetivo exploratorio de 15 minutos requeriría 11,11 recepciones por segundo sostenidas y capacidad suficiente para consultas y reintentos. Aun eliminando el tope global, repetir el ciclo observado de 2,18 s con cuatro series daría aproximadamente 1,83 recepciones por segundo si todas progresan independientemente y sin otra restricción. Es una extrapolación optimista. La duración actual, el número de series reales y la capacidad del SRI impiden ofrecer ese plazo con la evidencia disponible.

**Orden propuesto, sujeto a decisión de producto y arquitectura.** Conservar la plataforma compartida. Usar las puertas [A1–A6](../IMPLEMENTATION_PLAN.md#4e--requisitos-de-escala). No se justifica todavía separar cuentas, tablas o servicios por empresa.

1. **Medir y proteger caja.** Establecer una referencia por emisor, con identificadores sintéticos, tráfico de caja independiente y caja en la misma serie como control. El objetivo vigente es admisión individual p95 inferior a 1 s. Medir en el cliente y separar 202, rechazos, errores y tiempo de autorización. La cola local del ERP debe conservar su identificador y repetir con la misma clave ante falta de respuesta. Acordar qué hacer cuando la API está indisponible.
2. **Cerrar A2 y A3.** Aplicar el cupo al emisor, no a cada credencial por separado. Diferenciar la garantía de lo ya aceptado y el rechazo temporal de carga nueva. Comprobar liberación única del cupo, equidad al recuperarse y agotamiento por emisor sin perder el progreso de otros. Diseñar y probar la compatibilidad con pendientes previos y con el cliente ERP.
3. **Calibrar A1 y reducir esperas.** Medir el tiempo por transición, retraso de Streams, adquisición, firma, llamadas y persistencia, con caché fría y caliente. Comparar la misma carga y mezcla antes y después de cada cambio. Mantener cupos explícitos y reserva para caja. Cualquier ajuste adaptativo debe respetar el techo acordado y diferenciar demoras técnicas de rechazos fiscales. El 70 no justifica aumentar la tasa.
4. **Ensayo reproducible.** Reutilizar en local o CI la escalera de 100, 500, 1.000, 5.000 y 10.000 documentos, fraccionados según el máximo por lote. Separar la prueba normal de las de fallos. Cuatro clientes independientes, una serie masiva y una de caja por emisor. Sincronizar las 20 admisiones y mantener caja a lo largo de toda la carga. Hacer que A sature su cupo, B reciba 100 códigos 70 consecutivos cotejados, C pierda la firma y D siga sano. Probar también pérdida de respuesta después de enviar, caída de solo autorización y caída total de 30 minutos, con reinicio de importador y reentregas. Comprobar turno conservado donde aplica, ausencia de dobles envíos y convergencia tras la recuperación. En la campaña de fallos, separar el punto en que quedan pendientes conocidos de la validación terminal una vez resueltos. Las pruebas locales no acreditan escalado de Lambda, equidad real de SQS ni capacidad de Celcer.
5. **Aceptar o parar.** Medir por emisor y en conjunto. Exigir cero pérdida de aceptados, cero cruces de datos, cero duplicados fiscales, evidencia por fila, colas de fallos vacías y pendientes resueltos al cerrar. Exigir el p95 de caja con al menos 20 muestras por emisor y etapa, mostrar también las tasas de rechazo y error. Mantener los umbrales de [la escalera](../../tests/acceptance/bulk_ladder.py): mensajes por terminal hasta 1,25 veces la referencia, conflictos del historial hasta 300 por mil y, desde 1.000 documentos, reenvíos internos hasta 5 % y aprovechamiento de la tasa de recepción de al menos 80 %. Si se activa A4, evaluar el contador de publicación en los mensajes. Para A5, verificar si la proyección existente satisface el contrato antes de ampliarla. A6 controla archivo y retención antes del umbral de volumen definido. Acordar además el máximo de espera sin progreso de un emisor sano y el presupuesto de costo por mil.
6. **Contraste real y recuperación.** Repetir progresivamente solo con emisores, certificados, permisos y series de pruebas habilitados, sin provocar caídas en Celcer. Cuatro series de un RUC permiten medir paralelismo interno. Para acreditar aislamiento entre empresas se requieren identidades y emisores independientes. No reactivar el ensayo histórico cancelado. Mantener dev con destino único y separar el dictamen de salida productiva.

### Límites de este análisis

La revisión independiente coincide en las puertas A1–A3. El control de alcance, Ruff, formato de 973 archivos, mypy de 487 archivos en src y 760 en modo estricto, y QA terminaron correctamente. En la repetición local pasaron 1.678 pruebas y se excluyeron 37 de integración. La prueba existente de 10.000 filas verifica generación de datos. La prueba de tres emisores verifica el limitador con dependencias de memoria. Ninguna ejecuta la campaña completa contra cuatro empresas reales.

Faltan el contrato y las mediciones del ERP de cada cliente, una tasa sostenible confirmada con el SRI, condiciones comerciales de volumen y demora admisible, prueba conjunta, costos consolidados y recuperación integral del candidato. La evidencia de infraestructura procede exclusivamente de dev. No se midió la disponibilidad mensual. No se ofrece una garantía de respuesta incondicional ni de autorización en un plazo fijo.

[Las colas equitativas de SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-fair-queues.html) reducen la espera de empresas con poco tráfico y no imponen cuota por cliente. [Lambda y SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html) permiten limitar el origen y reservar concurrencia de función por separado. [API Gateway HTTP](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-throttling.html) permite límites por ruta. El presupuesto de filas por emisor necesita control de negocio. Para restauración, [DynamoDB PITR](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Point-in-time-recovery.html) reconstruye una tabla y requiere validar el cambio de tráfico. Para el escalamiento de 24 h, aplicar [minimización de registros](https://docs.aws.amazon.com/prescriptive-guidance/latest/logging-monitoring-for-application-owners/logging-best-practices.html).
