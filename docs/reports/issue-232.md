# #232 · Conmutación y reversión verificables de recuperación en dev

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

## Verificación y límites

`test_restore_switch.py` usa el orquestador real y dobles sintéticos. Prueba el orden de CATCH_UP y SWITCH, el rechazo de autorización ausente o sustituida y el reintento tras un inventario parcial. El modelo `SwitchInventory` representa tres funciones y un stream para aislar las reglas de comparación. La comprobación posterior al conteo y la decisión de retorno existen solo en las pruebas. La captura real de evidencia, la rotación y la exclusión de escritores siguen pendientes.

En cada copia independiente pasaron los 24 casos antes de mutar el modelo. Omitir las rutas produjo cuatro fallos. Comparar solo el origen del stream produjo dos. Ignorar los escritores anteriores produjo dos. Ignorar las admisiones comprometidas produjo dos. Omitir la verificación de inventario antes del retorno produjo uno.

## Preguntas para el arquitecto

Antes de implementar, definir cómo seleccionar el destino y excluir de forma efectiva una generación obsoleta en cada canal, cómo demostrar el drenaje y quién custodia el inventario aprobado. El ensayo formal requiere dictamen de 5c, responsables, autorizaciones y entorno aislado con ERP simulado. No reutilizar copias sin evidencia contemporánea de procedencia.
