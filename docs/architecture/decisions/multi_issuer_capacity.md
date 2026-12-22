# ADR 014 · Capacidad por emisor en dev Celcer

Decisión de Codelabs para #259. Responsable funcional y operativo, Francisco. Aplica a dev Celcer en ambiente 1, bajo [ADR 013](dev_celcer.md). La comprobación de capacidad y costo en AWS sigue pendiente. Producción usa el saldo de lotes según [C108](production_pilot.md#c108--todos-los-comprobantes-y-lotes) y conserva su configuración en lo demás.

Las pruebas de volumen se ejecutan de forma aislada en local. Celcer se usa para la [validación funcional](../../runbooks/dev_celcer.md#pruebas-de-volumen). Los límites de admisión por emisor y la tasa SOAP no autorizan una prueba masiva en el SRI.

## Admisión

El ERP conserva la API REST. Los límites agregados corresponden al emisor fiscal. Dos clientes del mismo emisor comparten saldo. Contar solicitudes por cliente o mensajes en la cola dejaría fuera las filas comprometidas que aún no se han importado.

La tabla de estado mantiene una fila por ambiente y emisor con PK `BATCH#CAPACITY#<environment>#<issuer>` y SK `CAPACITY`. El aprovisionamiento establece `rowLimit` y `batchLimit`. La prueba usa 2.500 filas y cinco lotes por emisor. Estos valores quedan sujetos a calibración. Se mantiene el máximo individual de 500 filas en línea y por manifiesto.

La lectura previa evita copias innecesarias. La condición transaccional sobre los dos límites y el saldo decide la reserva al crear `RESERVED`. Se suman todas las filas a `pendingRows` y uno a `openBatches`. El exceso nuevo devuelve HTTP 429 con código `BULK_CAPACITY_EXCEEDED` y cabecera `Retry-After` de 60 segundos. El ERP conserva su identidad de transporte y referencia. Si falta el saldo o es inválido, la admisión masiva nueva devuelve 503. Se mantienen las reglas de identidad, conflictos, consulta y venta individual.

El abandono del propietario libera la reserva. Cada transición a terminal, incluidos rechazo y duplicado de importación, descuenta una fila. Una corrección que la reactive restituye el pendiente. El primer cierre descuenta un lote una sola vez. El registro de capacidad participa en la misma transacción de negocio. La restauración de una decisión COMMITTED respeta todas sus filas aunque excedan el límite vigente. Para activar o revertir consultar el [procedimiento de corte](../../runbooks/dev_celcer.md#activación-multiempresa-de-dev).

## Permisos SOAP

La agrupación de SQS por emisor facilita el reparto antes del consumo. Una vez en el limitador, el orden fijo dejó al cuarto emisor sin turno durante 7.500 ventanas. La decisión de atender demanda pendiente pasa al limitador compartido por ambiente y operación. Recepción y consulta mantienen tasas, circuitos y turnos independientes.

Una fila `FAIRNESS` en cada partición `SOAP_LIMIT` contiene una versión, la última ventana masiva y una lista ordenada por carril. Cada emisor aparece como máximo una vez por carril, mediante el hash de su identificador. La renovación conserva el orden. Cada lista admite 256 identificadores activos. Una solicitud adicional se difiere si la lista está llena. Las entradas inactivas caducan a los seis segundos. El primero puede ceder si le faltan slots propios. Si se agotan los globales conserva la prioridad mientras renueve.

En dev cada operación dispone de cuatro slots simultáneos y dos inicios por segundo. Masivo puede iniciar a lo sumo una llamada por segundo. Con demanda masiva visible se reserva un inicio y un slot para cada carril. Caja puede utilizar el segundo inicio si llega antes de registrarse demanda masiva. El permiso comprueba versión, cupos, circuito y condiciones del intento en la misma transacción. Una colisión de versión admite una nueva lectura acotada. La espera masiva según posición es de uno a tres segundos y prevalece la suspensión del circuito. Se mantienen la evidencia previa y las reglas de incertidumbre de §5.1.

En el cambio del [punto 9](../../reports/issue-259-checkout-dispatch.md), el envío de caja con aislamiento activo calcula la espera de §8 en segundos enteros para conservar la variación aleatoria al publicar. Si el circuito permite continuar y el emisor figura en la lista, se estima cuántos emisores caben entre la ventana actual y la siguiente. Se usan los inicios reservados para caja cuando hay demanda masiva y la tasa del ambiente en otro caso. Dentro de esas posiciones, 15 de 16 resultados posibles programan un segundo. Más atrás, 15 de 16 programan dos segundos. Es una estimación para reintentar. La adquisición transaccional sigue decidiendo el permiso. Sin posición registrada se conserva la espera original del consumidor. El [punto 10](../../reports/issue-259-extreme-load.md) extiende el reparto a las consultas pendientes de un mismo emisor.

### Prioridad de consulta dentro del turno del emisor

Con aislamiento activo, una factura recién recibida podía consumir el turno de otra cuya consulta estaba vencida. Cada permiso de autorización transporta internamente el vencimiento persistido en `nextAuthorizationAt`. Se conserva el orden entre empresas y se elige dentro de cada una la consulta de menor vencimiento observado. En empate conserva su turno la primera registrada. Una nueva identidad de intento mantiene la prioridad de la misma revisión.

La fila de autorización admite los mapas opcionales `poll-issue-interactive` y `poll-issue-bulk`. Cada uno asocia a la huella del emisor la caducidad de su turno, el vencimiento y la huella de documento y revisión. Se mantiene una sola prioridad por emisor y carril. La concesión o cesión retira la entrada. Los competidores posteriores no renuevan una prioridad ausente. A los seis segundos sin renovación se ignora la entrada. Las escrituras verifican la versión de la fila. Si falla la inscripción de una consulta, el limitador vuelve a leer y recalcula la prioridad una vez. Si persiste el conflicto, la intención sigue pendiente sin permiso SOAP.

Con una consulta anterior en espera, la posterior del carril masivo vuelve a competir en tres segundos. En caja, 63 de cada 64 resultados posibles programan la consulta al segundo siguiente y uno a los dos segundos. Esta calibración local evita que el redondeo al publicar traslade casi todos los intentos a la segunda ventana. El circuito abierto conserva su propio plazo. La falta de cupo local mantiene `AUTH_PENDING` sin contar una consulta ni iniciar conciliación. Si la factura ya estaba en `RECONCILING`, se conservan sus alertas de una y 24 horas.

No se modifican tasas, destinos, identidad fiscal ni solicitudes del ERP. El lector anterior ignora los mapas y conserva los pares de emisor y caducidad. Si un escritor anterior cambia la caducidad, la prioridad anterior deja de coincidir. La reversión prescinde de la prioridad interna sin migración. Durante una mezcla de versiones el orden dentro del emisor depende del escritor activo. El tamaño de la fila y los conflictos de escritura deben medirse en dev.

Una entrada temporal puede vencer si el trabajador tarda en volver. El orden de llegada al limitador, las llamadas lentas y la latencia de DynamoDB afectan al tiempo final. Se deben medir transacciones, contención, reintentos, publicaciones, tiempos sin progreso y costo por mil terminales antes de aumentar la tasa. El resultado local carece de valor contractual como plazo de autorización.

## Recuperación

Se separan vencimientos por carril dentro del índice existente. La [ventana de conciliación](reconciliation_window.md#separación-de-carriles-en-dev-celcer) mantiene compatibilidad con el trabajo en curso. La prioridad temporal del limitador y la consulta de vencimientos tienen garantías distintas.

## Recuperación por empresa en dev · #197

Decisión de Francisco sobre H-R10. Para la configuración de hasta cuatro emisores en dev se reserva un grupo de conciliación por empresa. Se conservan las 16 particiones masivas, cuatro invocaciones por minuto, ambos modos y el presupuesto de cuatro consultas por posición. La prioridad SOAP sigue siendo independiente.

El inventario de síntesis de dev admite `stage2.devBulkRecoveryGroups` con cuatro posiciones estables. Cada posición contiene la huella SHA-256 en hexadecimal minúsculo del identificador interno del emisor codificado en UTF-8, o `null` si está libre. Las huellas son seudónimos internos. Se prohíbe repetir emisor o configurar una lista vacía de asignaciones. El servidor traslada el arreglo mediante `BULK_RECOVERY_GROUPS` exclusivamente en dev Celcer. En las funciones de dev, la ausencia del mapa mantiene los productores originales y activa la lectura compatible de ambos carriles. El mapa activa de forma conjunta el arbitraje SOAP, los vencimientos B y el registro de capacidad. Los permisos REST, las audiencias y los certificados se validan por separado.

Con asignación activa, un alta de lote sin grupo devuelve 503 antes de reservar. Las consultas, los replays, el trabajo comprometido y caja siguen disponibles. Para una restauración se suministra la misma asignación a `DynamoTableRecovery`. La solicitud PITR vincula la huella del arreglo ordenado y rechaza reanudar con otros grupos o sin ellos. Un documento comprometido de una empresa ausente del mapa conserva la ruta masiva compatible. Su presencia invalida la medición de aislamiento hasta conciliar el inventario.

Esta distribución reduce a cuatro las particiones masivas por emisor. Con cuatro páginas de hasta 25 claves, el máximo teórico de lectura por empresa y modo es 400 claves por minuto antes de descontar plazos, sondeos y repeticiones. Para ampliar el número de empresas se requiere dimensionar y verificar otro reparto. El objetivo de H-R10 cubre el atraso causado por otra empresa bajo las condiciones del ensayo.

## Activación con trabajo en curso

Decisión de Codelabs para #259. El lector dual se entrega antes de los escritores con mapa. El operador crea una vez el registro CAPACITY con límites cero y `capacityRevision` inicial cero. Mientras las funciones se actualizan, los consumidores siguen despachando y los ajustes provisionales pueden ser negativos. La primera versión de la API sigue admitiendo trabajo hasta que se retiran sus últimas invocaciones. La siguiente limita solamente el alta de lotes nuevos. La revisión no cubre a un escritor antiguo que todavía omita el saldo.

Después de confirmar el relevo de todos los escritores se renueva la suspensión y se lee la revisión. El cálculo recorre BATCHREF y las filas mediante lecturas fuertes paginadas, coteja identidad, estado, evidencia y contadores, y calcula un valor absoluto. El saldo pendiente incluye filas declaradas aún sin importar y filas reabiertas tras el primer cierre. La activación exige la misma revisión y ambos límites a cero en la escritura. Una transición que cambia el saldo también incrementa la revisión. Dos cambios combinados que se anulan entre sí incrementan la revisión una vez. Una carrera exige descartar el recuento completo.

Una suspensión siempre avanza la revisión, aunque se encuentre suspendida. La reversión se realiza tras cancelar las operaciones administrativas pendientes y renovar la suspensión. Mantener lectores compatibles y no eliminar el saldo. La restauración aislada de dev exige saldo inicializado antes de reproducir trabajo. Consultar [la transición y la reversión](../../runbooks/dev_celcer.md#activación-multiempresa-de-dev).
