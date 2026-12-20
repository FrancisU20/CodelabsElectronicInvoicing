# ADR 014 · Capacidad por emisor en dev Celcer

Decisión de Codelabs para #259. Responsable funcional y operativo, Francisco. Aplica al candidato de dev Celcer en ambiente 1, bajo [ADR 013](dev_celcer.md). La comprobación de capacidad y costo en AWS sigue pendiente. Producción conserva su configuración.

## Admisión

El ERP conserva la API REST. Los límites agregados corresponden al emisor fiscal. Dos clientes del mismo emisor comparten saldo. Contar solicitudes por cliente o mensajes en la cola dejaría fuera las filas comprometidas que aún no se han importado.

La tabla de estado mantiene una fila por ambiente y emisor con PK `BATCH#CAPACITY#<environment>#<issuer>` y SK `CAPACITY`. El aprovisionamiento establece `rowLimit` y `batchLimit`. La prueba usa 2.500 filas y cinco lotes por emisor. Estos valores quedan sujetos a calibración. Se mantiene el máximo individual de 500 filas en línea y por manifiesto.

La lectura previa evita copias innecesarias. La condición transaccional sobre los dos límites y el saldo decide la reserva al crear `RESERVED`. Se suman todas las filas a `pendingRows` y uno a `openBatches`. El exceso nuevo devuelve HTTP 429 con código `BULK_CAPACITY_EXCEEDED` y cabecera `Retry-After` de 60 segundos. El ERP conserva su identidad de transporte y referencia. Si falta el saldo o es inválido, la admisión masiva nueva devuelve 503. Se mantienen las reglas de identidad, conflictos, consulta y venta individual.

El abandono del propietario libera la reserva. Cada transición a terminal, incluidos rechazo y duplicado de importación, descuenta una fila. Una corrección que la reactive restituye el pendiente. El primer cierre descuenta un lote una sola vez. El registro de capacidad participa en la misma transacción de negocio. La restauración de una decisión COMMITTED respeta todas sus filas aunque excedan el límite vigente. Para activar o revertir consultar el [procedimiento de corte](../../runbooks/dev_celcer.md#activación-multiempresa-de-dev).

## Permisos SOAP

La agrupación de SQS por emisor facilita el reparto antes del consumo. Una vez en el limitador, el orden fijo dejó al cuarto emisor sin turno durante 7.500 ventanas. La decisión de atender demanda pendiente pasa al limitador compartido por ambiente y operación. Recepción y consulta mantienen tasas, circuitos y turnos independientes.

Una fila `FAIRNESS` en cada partición `SOAP_LIMIT` contiene una versión, la última ventana masiva y una lista ordenada por carril. Cada emisor aparece como máximo una vez por carril, mediante el hash de su identificador. La renovación conserva el orden. Cada lista admite 256 identificadores activos. Una solicitud adicional se difiere si la lista está llena. Las entradas inactivas caducan a los seis segundos. El primero puede ceder si le faltan slots propios. Si se agotan los globales conserva la prioridad mientras renueve.

En dev cada operación dispone de cuatro slots simultáneos y dos inicios por segundo. Masivo puede iniciar a lo sumo una llamada por segundo. Con demanda masiva visible se reserva un inicio y un slot para cada carril. Caja puede utilizar el segundo inicio si llega antes de registrarse demanda masiva. El permiso comprueba versión, cupos, circuito y condiciones del intento en la misma transacción. Una colisión de versión admite una nueva lectura acotada. La espera masiva según posición es de uno a tres segundos y prevalece la suspensión del circuito. Se mantienen la evidencia previa y las reglas de incertidumbre de §5.1.

Una entrada temporal puede vencer si el trabajador tarda en volver. El orden de llegada al limitador, las llamadas lentas y la latencia de DynamoDB afectan al tiempo final. Se deben medir transacciones, contención, reintentos, publicaciones, tiempos sin progreso y costo por mil terminales antes de aumentar la tasa. El resultado local carece de valor contractual como plazo de autorización.

## Recuperación

Se separan vencimientos por carril dentro del índice existente. La [ventana de conciliación](reconciliation_window.md#separación-de-carriles-en-dev-celcer) mantiene compatibilidad con el trabajo en curso. La prioridad temporal del limitador y la consulta de vencimientos tienen garantías distintas.

## Recuperación por empresa en dev · #197

Decisión de Francisco sobre H-R10. Para el ensayo de hasta cuatro emisores en dev se reserva un grupo de conciliación por empresa. Se conservan las 16 particiones masivas, cuatro invocaciones por minuto, ambos modos y el presupuesto de cuatro consultas por posición. La prioridad SOAP sigue siendo independiente.

El inventario de síntesis de dev admite `stage2.devBulkRecoveryGroups` con cuatro posiciones estables. Cada posición contiene la huella SHA-256 en hexadecimal minúsculo del identificador interno del emisor codificado en UTF-8, o `null` si está libre. Las huellas son seudónimos internos. Se prohíbe repetir emisor o configurar una lista vacía de asignaciones. El servidor traslada el arreglo mediante `BULK_RECOVERY_GROUPS` exclusivamente en dev Celcer. En las funciones de dev, la ausencia del mapa mantiene los productores originales y activa la lectura compatible de ambos carriles. El mapa activa de forma conjunta el arbitraje SOAP, los vencimientos B y el registro de capacidad. Los permisos REST, las audiencias y los certificados se validan por separado.

Con asignación activa, un alta de lote sin grupo devuelve 503 antes de reservar. Las consultas, los replays, el trabajo comprometido y caja siguen disponibles. Para una restauración se suministra la misma asignación a `DynamoTableRecovery`. La solicitud PITR vincula la huella del arreglo ordenado y rechaza reanudar con otros grupos o sin ellos. Un documento comprometido de una empresa ausente del mapa conserva la ruta masiva compatible. Su presencia invalida la medición de aislamiento hasta conciliar el inventario.

Esta distribución reduce a cuatro las particiones masivas por emisor. Con cuatro páginas de hasta 25 claves, el máximo teórico de lectura por empresa y modo es 400 claves por minuto antes de descontar plazos, sondeos y repeticiones. Para ampliar el número de empresas se requiere dimensionar y verificar otro reparto. El objetivo de H-R10 cubre el atraso causado por otra empresa bajo las condiciones del ensayo.

## Activación con trabajo en curso

Decisión de Codelabs para #259. El lector dual se entrega antes de los escritores con mapa. El operador crea una vez el registro CAPACITY con límites cero y `capacityRevision` inicial cero. Mientras las funciones se actualizan, los consumidores siguen despachando y los ajustes provisionales pueden ser negativos. La primera versión de la API sigue admitiendo trabajo hasta que se retiran sus últimas invocaciones. La siguiente limita solamente el alta de lotes nuevos. La revisión no cubre a un escritor antiguo que todavía omita el saldo.

Después de confirmar el relevo de todos los escritores se renueva la suspensión y se lee la revisión. El cálculo recorre BATCHREF y las filas mediante lecturas fuertes paginadas, coteja identidad, estado, evidencia y contadores, y calcula un valor absoluto. El saldo pendiente incluye filas declaradas aún sin importar y filas reabiertas tras el primer cierre. La activación exige la misma revisión y ambos límites a cero en la escritura. Una transición que cambia el saldo también incrementa la revisión. Dos cambios combinados que se anulan entre sí incrementan la revisión una vez. Una carrera exige descartar el recuento completo.

Una suspensión siempre avanza la revisión, aunque se encuentre suspendida. La reversión se realiza tras cancelar las operaciones administrativas pendientes y renovar la suspensión. Mantener lectores compatibles y no eliminar el saldo. La restauración aislada de dev exige saldo inicializado antes de reproducir trabajo. Consultar [la transición y la reversión](../../runbooks/dev_celcer.md#activación-multiempresa-de-dev).
