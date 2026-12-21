# #232 · Conmutación y reversión verificables de recuperación en dev

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Alcance y hallazgo

T5.15, §7.4. La [compuerta 3](../runbooks/restore.md#compuerta-3--cambiar-y-reabrir) exige un destino comprobable. En `infra/stage2_stack.py`, la tabla de estado y el origen de Streams siguen vinculados a Foundation. Falta una selección verificable de tabla y generación de trabajadores para la recuperación. En `RestoreOrchestrator._execute`, un conteo completo evita repetir la acción. Un cambio de ruta posterior puede pasar inadvertido si solo se consulta ese registro.

Este diseño y su modelo en memoria no alteran la aplicación, las políticas ni la infraestructura. No acreditan una conmutación ni un tiempo de recuperación en AWS.

## Contrato propuesto para Operaciones

1. Conservar las tres aprobaciones de [recuperación](../runbooks/restore.md), incluida la autenticación independiente de quien autoriza. Vincular al expediente inmutable el corte ERP, la procedencia física de ambas tablas, el punto PITR, la revisión, la relación completa de funciones y asignaciones de Streams y las generaciones previstas. Obtener ese inventario del paquete revisado antes del cambio. Una lectura del despliegue no puede definir su propio criterio de éxito.
2. Aislar también diario, controles de correo y simuladores del ensayo. Mantener cerrados ERP, admisiones, publicadores, series y barrido, incluidas continuaciones. Rotar y drenar consumidores. Conservar cuarentenas, validar el destino y conciliar el diario, incluidas admisiones COMMITTED sin proyección A5. Exigir continuidad del feed, sin equiparar su posición con la generación de trabajadores.
3. Verificar el ingreso de correo en g+1 sobre el destino, el drenaje de g durante el timeout más 60 segundos, C1 completo, C2 limpio y las listas de ambos proveedores desde el corte menos una hora. La generación de ingreso de RestoreRun es independiente de la de trabajadores. Registrar efectos de correo posteriores al corte aunque las admisiones sigan cerradas.
4. Mantener el bloqueo durante la preparación de rutas. Leer tabla física y generación efectiva de cada función, incluido el barrido, origen y consumidor de cada stream, control de ingreso, actividad de consumidores anteriores y eventos pendientes. Comparar con el inventario aprobado. Ausencias, duplicados, mezcla, lectores antiguos capaces de escribir o actividad desconocida impiden continuar. Archivar huellas y conteos sanitizados por intento.
5. Con la tercera aprobación, verificar SWITCH bajo congelación. Si se interrumpe, leer de nuevo la configuración antes de decidir qué falta. Repetir la comprobación externa incluso si ya existe completed.json. Solo tras acreditar un destino y aislar la generación anterior, abrir las series conciliadas y el barrido, coordinar el reinicio del ERP y verificar replay, secuencias, efectos, alarmas y colas.

## Retorno

- Si hay dos rutas activas o evidencia incompleta, congelar ambas y reconstruir la propiedad de cada operación desde el último corte común.
- Antes del primer trabajo nuevo se puede evaluar el retorno solo con prueba de cero admisiones, cero escrituras nuevas de negocio y cero efectos sin conciliar. Pausar y drenar de nuevo correo, reconciliar g+1 y verificar el origen con el mismo contrato y una generación vigente antes de abrir. Conservar las evidencias.
- Una decisión COMMITTED basta para impedir el retorno directo, aunque el feed siga vacío. Si se escribió en destino, conservar el diario y recuperar hacia delante desde un corte nuevo.

## Verificación inicial en memoria

`test_restore_switch.py` usa el orquestador real y dobles sintéticos. Prueba el orden de CATCH_UP y SWITCH, el rechazo de autorización ausente o sustituida y el reintento tras un inventario parcial. El modelo `SwitchInventory` representa tres funciones y un stream para aislar las reglas de comparación. En esta primera versión, la comprobación posterior al conteo y la decisión de retorno existían solo en pruebas. La captura real de evidencia, la rotación y la exclusión de escritores siguen pendientes.

En cada copia independiente pasaron los 24 casos antes de mutar el modelo. Omitir las rutas produjo cuatro fallos. Comparar solo el origen del stream produjo dos. Ignorar los escritores anteriores produjo dos. Ignorar las admisiones comprometidas produjo dos. Omitir la verificación de inventario antes del retorno produjo uno.

## Preguntas para el arquitecto

Antes de implementar, definir cómo seleccionar el destino y excluir de forma efectiva una generación obsoleta en cada canal, cómo demostrar el drenaje y quién custodia el inventario aprobado. El ensayo formal requiere dictamen de 5c, responsables, autorizaciones y entorno aislado con ERP simulado. No reutilizar copias sin evidencia contemporánea de procedencia.


## Implementación del verificador · §7.4

El [orquestador](../../src/invoicing/application/restore/restore_orchestrator.py) reserva SWITCH para su método específico. La entrada genérica ya no acepta callbacks para ese paso. El llamador aporta la misma restauración, el plan revisado, una función de observación y la huella de la tercera aprobación. El [inventario](../../src/invoicing/application/restore/switch_inventory.py) se trasladó de los dobles a la aplicación. El cambio afecta al consumidor interno de pruebas. No modifica la API de facturación.

La aprobación y la huella del inventario se fijan juntas antes de registrar el inicio. El orden de enumeración no altera la huella. La verificación exige destino de la ejecución, generación de ingreso g+1, barrido, generación uniforme de trabajadores y coincidencia de rutas y asignaciones. Se revalida la procedencia física mediante el control de #225 y se lee el estado de correo sin caché. Se registra por observación obtenida una huella, la hora y el resultado de la comparación. Un fallo de lectura se propaga. Una reanudación exige los controles actuales aun después de completar el paso. Las aprobaciones históricas sin inventario asociado no son compatibles.

En siete copias independientes pasaron primero los 33 casos de conmutación. Los fallos detectados al modificar la verificación fueron los siguientes.

| Alteración | Casos que fallaron |
|---|---:|
| Omitir la relectura al completar | 18 |
| Leer el control de correo con caché | 1 |
| Omitir la verificación del origen físico | 1 |
| Desvincular inventario y aprobación | 1 |
| Ignorar las asignaciones de Streams | 5 |
| Ignorar los escritores anteriores | 2 |
| Permitir el retorno tras una admisión comprometida | 2 |

La aplicación depende de que Operaciones entregue un inventario independiente y completo y de que la función de observación lea el estado efectivo. El código no cambia rutas ni suspende consumidores. El control de retorno evalúa una fotografía y los conteos aportados, sin ejecutar la reversión. Quedan pendientes la integración de infraestructura, la lectura operativa de generaciones y el ensayo físico. No desplegar la versión anterior para reanudar una ejecución iniciada con este control. Conservar el expediente y mantener la congelación si no se puede verificar.

## Inventario del paquete y retorno bajo pausa

El [lector de paquete](../../src/invoicing/adapters/recovery/stage2_package.py) obtiene la lista de funciones con tabla y las excepciones sin tabla de la plantilla sintetizada. Comprueba que el origen DynamoDB tiene un solo publicador declarado. Vincular la huella de esa plantilla al expediente revisado. El [lector de topología](../../src/invoicing/adapters/recovery/stage2_topology.py) recibe el cliente de Lambda, la enumeración de funciones de la pila y el prefijo. Contrasta los nombres de la pila, la configuración vigente y las asignaciones paginadas. Rechaza lecturas incompletas, cambios en curso, otros consumidores de la tabla y asignaciones adicionales hacia versiones o alias del publicador.

Se sustituyó el inventario libre de la operación interna por SwitchPlan. La huella del paquete se fija junto a la del plan y la aprobación. Antes de registrar la aprobación inicial se comprueba que el inventario cubra todos los trabajadores y que el stream declarado sea el vigente en la tabla de destino. La comprobación física se repite al observar el destino. Se compara la huella ordenada del inventario observado con la del aprobado. El lector de configuración debe permanecer independiente del plan. Una lectura fallida dentro de la observación posterior a la aprobación queda registrada como intento no verificado sin copiar respuestas ni mensajes de error.

El retorno exige la misma ejecución y aprobación, SWITCH completado, revisión de la identidad física y nueva observación del destino. El correo debe estar en PAUSED_RESTORE y S3_ONLY, con ambos proveedores deshabilitados, tras el drenaje de la generación de ingreso del destino. Conservar por intento los conteos de admisiones comprometidas, escrituras y efectos sin conciliar. Un valor desconocido o mayor que cero impide el retorno. El procedimiento operativo continúa en la [guía de recuperación](../runbooks/restore.md).

### Pruebas

En nueve copias independientes pasaron primero los 73 casos de tabla, conmutación y paquete. Omitir la lectura de topología, ignorar la forma del resultado de retorno, aceptar el estado de correo equivocado, omitir cobertura del paquete, ignorar el origen físico del stream, admitir actualizaciones en curso, ignorar alias o no registrar observaciones produjo un fallo por mutación. Omitir la verificación de un paso ya completado produjo 21 fallos. La suite local sin integración pasó con 1.442 casos, formato, Ruff, mypy estricto y síntesis CDK. Las pruebas locales no acreditan capacidad ni conmutación en AWS.

El [diagnóstico de dev](T5.15.md) verificó las rutas actuales. No hay una fuente desplegada de generación de trabajadores ni una barrera demostrada de exclusión de escritores anteriores. Queda prohibido completar la observación con valores del inventario esperado. No se ejecutó SWITCH ni se modificaron las tablas, permisos, controles de correo o rutas.

## Generación de trabajadores y versiones publicadas

La lectura de la última configuración dejaba fuera versiones publicadas que aún podían escribir. El [adaptador de topología](../../src/invoicing/adapters/recovery/stage2_topology.py) enumera todas las versiones paginadas y consulta cada configuración con su calificador. Comprueba la generación de cada trabajador con estado contra la ruta aprobada. Rechaza versiones adicionales de esos trabajadores y referencias externas al origen o destino por nombre o identificador completo. Permite versiones sin tabla del mapper. El [plan](../../src/invoicing/application/restore/switch_plan.py) vincula el nombre de la variable a la aprobación para impedir su sustitución al reanudar o evaluar el retorno. Los expedientes anteriores sin ese campo quedan bloqueados.

La revisión detectó dos casos reproducibles, la referencia completa de tabla y la sustitución del nombre de la variable. Se comprobó la corrección con referencias sintéticas a ambas tablas y una reanudación y evaluación de retorno con otra clave. Cada mutación se ejecutó en una copia independiente después de pasar los 61 controles de conmutación y paquete.

| Mutación | Fallos |
|---|---:|
| Omitir la clave de generación en la aprobación | 1 |
| Comparar solo nombres simples | 2 |
| Ignorar la generación de los trabajadores | 4 |
| Permitir una versión publicada del trabajador | 1 |
| Buscar consumidores externos solo por el nombre simple del destino | 3 |
| Omitir la enumeración de todas las versiones | 1 |
| Consultar siempre la última versión | 1 |

La [guía](../runbooks/restore.md) conserva el requisito de evidencia independiente de drenaje. Una lectura de configuración no impide escrituras en curso. Continúan pendientes la marca efectiva de generación, la exclusión operativa de escritores y los ensayos aislados. Sin cambios en AWS. Las pruebas locales no demuestran capacidad ni recuperación en AWS.

Pasaron Ruff, formato, mypy estricto, 1.453 pruebas locales sin integración y síntesis CDK con destinos de ejemplo.
