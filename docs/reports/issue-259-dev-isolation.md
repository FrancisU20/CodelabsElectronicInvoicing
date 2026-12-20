# #259 · Aislamiento de caja y lotes entre empresas

## Resumen

La versión desplegada en dev Celcer reparte los permisos SOAP por emisor y operación, controla la admisión masiva agregada y separa la recuperación de caja y lotes. En el ensayo de orden fijo, el cuarto emisor obtuvo su primer permiso en el segundo virtual 3. En la referencia anterior lo obtuvo en el 7.500. La reserva de grupos de #197 permite que la segunda empresa avance en la primera ronda incluso cuando la página reciente pertenece totalmente a la primera.

El [PR #260](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/260) reúne el trabajo de #77, #197 y #259. La activación se verificó con una empresa en AWS dev. El lote ya enviado a Celcer corresponde a una sola empresa. Las pruebas con cuatro empresas usan datos sintéticos y miden fases independientes.

## Archivos

| Área | Cambio |
|---|---|
| [ADR 014](../architecture/decisions/multi_issuer_capacity.md), [conciliación](../architecture/decisions/reconciliation_window.md), §8 y trazabilidad | Decisiones y límites del candidato |
| `admission/batch_capacity.py`, admisión, abandono, importación, contadores, cierre, restauración y `invoice_handler.py` | Reserva y ajuste condicional, 429 para exceso y 503 si falta saldo |
| [Corte de capacidad](../../src/invoicing/application/batches/batch_capacity_cutover.py), composición y contadores | Inventario paginado, activación y reversión condicionadas por revisión |
| `dispatch/soap_fairness.py` y `soap_limiter.py` | Demanda por operación, caducidad, reserva para ambos carriles y control de versión |
| `authorization_schedule.py` y `authorization_state.py` | Escalamiento correlacionado por documento e intento. Se excluyen la clave fiscal y las rutas de evidencia de los registros |
| `due_index.py`, `reconciliation_window.py`, `reconciliation_round.py`, puerto de estado, DynamoDB, composición y dobles | Presupuestos distintos, cursor duradero y 25 registros por página en ambos adaptadores |
| [Carga](../../tests/acceptance/multi_issuer_load.py), [permisos](../../tests/acceptance/soap_issuer_load.py) y [asimetría](../../tests/acceptance/unequal_issuer_load.py) | Ensayos locales reproducibles |

## Invariantes de AGENTS.md tocados

| # | Control | Evidencia |
|---|---|---|
| 1, 2, 11 | Sólo se consume saldo con reserva propietaria. El abandono libera una vez. Replay y restauración preservan la decisión | `test_batch_limit.py`, `test_batch_rows.py` |
| 3–6 | La tasa sigue condicionada a la reserva de envío. Una consulta pendiente conserva su clave y la evidencia. La liberación por 70 exige cotejo | `test_soap_limiter.py`, `test_soap_dispatch.py`, `test_authorization_poller.py` |
| 7, 10 | Activación por despliegue y verificación al restaurar. Lecturas ajenas dan 404. El escalamiento omite identificadores fiscales | `test_restored_store_preserves_only_celcer_capacity`, pruebas de carga y escalamiento |
| 8, 9, 12, 13 | Se conserva la vía anterior con propio presupuesto. El avance ascendente de conciliación sobrevive a un corte del sondeo reciente | Pruebas de rondas, ventanas, feed, supresión y publicación |

## Pruebas

Ejecución del 20 de diciembre de 2026 sobre el árbol de dev Celcer, con origen de comparación `origin/dev@821fb62`. Python 3.12, sin credenciales para la suite. Las dos últimas órdenes ejecutan los ensayos explícitos de carga.

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run mypy --strict src infra simulators tests
uv run pytest -m "not integration"
uv run python -m tests.acceptance.multi_issuer_load
uv run python -m tests.acceptance.unequal_issuer_load
```

| Verificación | Resultado |
|---|---|
| Ruff | All checks passed! · 983 files already formatted |
| mypy y variante estricta | Success · 491 y 768 archivos |
| pytest | 1.723 aprobadas, 37 de integración excluidas |
| Perfil local de QA unitario | 1.723 aprobadas |
| Construcción y síntesis de CDK sin consultas | Distribución y wheel generados. Frente a la plantilla de stage2 de dev, 173 recursos en ambas, sin altas ni bajas. Cambia la propiedad Code en 15 funciones Lambda. No se aplicó el ensamblado |
| Control del árbol | En la copia limpia de origin/dev 821fb62, `fab guard --target origin/dev` terminó con `Guard: no findings.` Se cotejó el contenido de 111 archivos del candidato, incluidos los nuevos. La comparación excluye el plan local de cada árbol. Sin diferencias de pruebas sobre el retiro del conector en #258 |
| Revisión independiente | Corregidas la carrera entre carriles, la saturación de slots globales, la selección tras restauración, las claves de error y la liberación del arrendamiento al vencer el presupuesto |

### Admisión e importación

Se usaron cuatro clientes y emisores diferentes con las mismas referencias y secuencias entre empresas. Se ejecutaron dos niveles de 2.000 y 10.000 filas. En el mayor se admitieron 20 lotes de 500, cada uno repetido una vez con el mismo identificador. Se comprobaron 10.000 cabeceras distintas en ACCEPTED, las 20 lecturas propias y 40 accesos cruzados denegados. Importación en memoria con dos trabajadores en 2,684 s.

| Emisor | Filas | Muestras de caja solapadas en seis repeticiones | p95 durante admisión | p95 durante importación, 20 muestras |
|---|---:|---:|---:|---:|
| 1 | 2.500 | 114 | 73,04 ms | 3,27 ms |
| 2 | 2.500 | 102 | 6,02 ms | 3,53 ms |
| 3 | 2.500 | 116 | 14,53 ms | 3,38 ms |
| 4 | 2.500 | 120 | 16,76 ms | 3,57 ms |

En otra ejecución concurrente se ofrecieron 8.000, 1.000, 900 y 100 filas. Con un techo experimental de 2.500 filas y cinco lotes por emisor, se admitieron 2.500, 1.000, 900 y 100. Los once lotes excedentes del primer emisor recibieron 429 con espera positiva y quedaron sin reserva de negocio. Se verificaron los cuatro saldos y las 80 ventas de caja. El techo es una hipótesis de ensayo.

### Permisos y recuperación

| Ensayo independiente | Resultado observado |
|---|---|
| 10.000 permisos masivos con orden fijo y 10.000 de caja | Primer turno en segundos virtuales 0, 1, 2 y 3. Último turno en 9.996, 9.997, 9.998 y 9.999 |
| Un intento de cada emisor cada segundo frente a respetar el próximo turno | 29.994 frente a 9.999 solicitudes diferidas. La reducción local del 66,7 % mide solicitudes al limitador |
| Permisos con demanda desigual de 8.000, 1.000, 900 y 100 | 10.000 concesiones masivas, 10.000 de caja y 3.000 diferimientos. La demanda se generó directamente en el limitador, por separado de las 4.500 filas admitidas en el otro ensayo |
| Llamadas con slots ocupados cuatro segundos, 120 ventanas de revisión | El reparto por emisor pasó de 30/30/30/0 a 23/23/22/22. En la carrera entre caja y masivo se observaron 120/120 concesiones por operación |
| 10.000 atrasados y uno nuevo | El nuevo se visitó en la primera ronda. Con la página reciente llena de otros 25 registros se comprobó el progreso por el cursor ascendente. La espera en este caso corresponde al modo sin asignación. El caso con asignación se detalla abajo |

Cobertura parcial de P-09 y P-15. Se midió el manejador tras resolver la identidad, almacenamiento en memoria y un reloj virtual para los permisos. Las pruebas de caída, 70, firma, autorización y XML se ejecutaron en escenarios separados. El ensayo masivo local no atraviesa red, Cognito, firma, SRI ni RIDE. A un inicio masivo por segundo, 10.000 permisos de recepción consumen 10.000 ventanas aun con respuestas inmediatas. Las mediciones no establecen una tasa sostenible en AWS.

### Recuperación con grupos reservados

El caso de [#197](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/197) coloca 10.000 registros antiguos y 25 más recientes de A en el mismo segmento original que un registro de B. Con la estrategia anterior, B seguía sin visita tras cuatro rondas. Los registros sintéticos se mantienen pendientes para reproducir saturación.

La prueba `test_other_issuer_gets_both_modes_in_first_round_despite_ten_thousand_overdue` activa la asignación de cuatro grupos, inicia la primera ronda a los 59 segundos y añade 16 segundos virtuales a cada visita no vacía de A. Se ejecutan los cuatro grupos en serie para incluir el tiempo consumido por A. La primera visita de B en B01 ocurrió a los 107,001 segundos de su vencimiento tanto en WORK como en WATCH, por debajo del objetivo de 120 s. Se descontaron los 900 s de anticipación del horizonte de WATCH. Es una medición de visita en memoria, sin extrapolar a autorización fiscal ni a latencia de AWS. La prueba conserva el presupuesto de consultas por posición. El número de posiciones con trabajo y el costo real dependen de la distribución.

La revisión independiente probó las 64 combinaciones de grupo y segmento inicial en el adaptador con cliente de prueba. Se corrigieron dos riesgos de recuperación. Un manifiesto confirmado sin asignación se mantiene en el carril masivo y permite repetición. Un reinicio PITR con asignaciones retiradas o cambiadas se rechaza antes de habilitar el escritor. La decisión está en [ADR 014](../architecture/decisions/multi_issuer_capacity.md).

Con la asignación sintética se repitió la carga de cuatro empresas. La importación de 10.000 filas con 20 repeticiones tardó 2,771 s. En las seis repeticiones de admisión hubo 120 muestras de caja solapadas por empresa. Los p95 fueron 6,98, 4,13, 6,41 y 8,29 ms. La prueba desigual volvió a admitir 4.500 filas, con 11 respuestas 429 al emisor saturado y 80 admisiones de caja. Los resultados de la primera medición se conservan por separado.

La síntesis de dev con el inventario original omite el mapa. Con cuatro huellas sintéticas, solo cambia la variable de entorno de 14 funciones respecto de la síntesis sin asignación. Frente al despliegue actual cambia además el código de 15 funciones. Ambas plantillas tienen los mismos 173 recursos, sin añadir permisos ni índices. El inventario privado y AWS siguen sin modificar.

### Observación de dev

A las 01:24 de Ecuador, lectura fuerte del lote de #77 con 498 autorizaciones y dos filas en conciliación, 43 y 337, con nueve y ocho consultas. Ninguna retenía turno. La métrica ReconcileOverdue registró un evento a la 01:16 al alcanzar la primera fila una hora. La alarma volvió a OK a la 01:23 y las 33 alarmas estaban en OK a la 01:24. La consulta de las doce colas mostró dos mensajes diferidos en autorización y ninguno visible o en vuelo. Esta evidencia corresponde al despliegue anterior.

A las 10:38 de Ecuador, las 33 alarmas estaban en OK. Las filas 43 y 337 sumaban 46 y 45 consultas, sin retener la serie y todavía en conciliación. Se mantienen las 498 autorizaciones.

Cost Explorer mostraba USD 1,1726 estimados para toda la cuenta de dev el 19 de diciembre. DynamoDB, CloudWatch, S3 y Cognito representaban aproximadamente USD 0,540, 0,235, 0,199 y 0,110. El día 20 aún carecía de una cifra consolidada. Queda por medir el costo incremental por mil terminales con tráfico comparable. La reducción de intentos locales no implica el mismo ahorro en dinero.

### Preparación del cambio de versión

A las 10:51 de Ecuador, las filas 43 y 337 seguían en conciliación con 47 y 46 consultas respectivamente, sin retener el turno. Se observaron 498 autorizaciones, 33 alarmas en OK y dos mensajes diferidos en autorización entre las doce colas. El inventario de solo lectura cotejó el diario, la referencia activa, las 500 filas importadas y los contadores. Devolvió dos pendientes y un lote abierto. El despliegue actual aún carece de saldo y asignaciones. El inventario se debe repetir al activar.

El primer ensamblado conserva la admisión vigente y permite leer las dos familias de particiones. El segundo habilita el aislamiento con el mapa de emisores. Se identificaron seis asociaciones de eventos habilitadas, sin alias y con un tiempo máximo configurado de 840 segundos entre las funciones. El [procedimiento de activación](../runbooks/dev_celcer.md#activación-multiempresa-de-dev) exige comprobar que terminaron los escritores anteriores. Durante la transición la API con mapa y límites a cero devuelve 429 para nuevos lotes y permite reintentar en 60 segundos. Los consumidores permanecen activos.

En el [ensayo local de 500 filas](../../tests/acceptance/test_batch_capacity_cutover.py), una autorización posterior al inventario invalidó el cálculo de dos pendientes. El nuevo recuento permitió activar con una fila y un lote. Al terminar esa fila ambos saldos llegaron a cero. Caja, consultas y repeticiones siguieron disponibles. También se comprobó que dos ajustes de efecto neto cero cambian la revisión y que una suspensión repetida invalida una activación previa a la reversión. La revisión independiente verificó las correcciones de paginación, vencimiento de decisiones y reversión. La restauración a un punto en el tiempo requiere preparar el saldo en el destino aislado. La ejecución en AWS se detalla a continuación.

### Activación verificada en AWS dev

El 20 de diciembre de 2026 se desplegó el código de [0f3831c](https://github.com/FrancisU20/CodelabsElectronicInvoicing/commit/0f3831c8d6a97a3f966bfe34bdb56e04eacc3686) tras aprobar [Quality](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/50646642493). Se utilizó el perfil de dev de ADR 013 exclusivamente sobre Stage 2 de Celcer. Horas de Ecuador continental.

| Hora | Comprobación | Resultado |
|---|---|---|
| 10:58:22 | Primera actualización | UPDATE_COMPLETE. Quince funciones con el mismo paquete verificado y sin mapa. Los seis consumidores siguieron habilitados |
| 10:58:55 | Semilla de capacidad | Creación condicional en revisión cero. Un emisor vinculado y una referencia activa |
| 11:00:20 | Segunda actualización | UPDATE_COMPLETE. Catorce funciones con mapa. Grupo 0 para Codelabs y tres libres. La síntesis desde el inventario privado reprodujo la plantilla desplegada |
| 11:00–11:14 | Transición | Se mantuvieron ambas consultas automáticas con la serie libre. Las intenciones anteriores conservaron su partición. Dos concesiones observadas en el control SOAP de autorización. Se mantuvieron las seis fuentes habilitadas, cinco destinos programados y dos integraciones de API sin alias |
| 11:14:43 | Activación | Tras 840 segundos de espera y nueva comprobación de rutas, se renovó la suspensión y se activó la revisión 2. Límites experimentales de 2.500 filas pendientes y cinco lotes abiertos. Saldo de dos filas y un lote cotejado otra vez a las 11:15 |
| 11:15 | Estado | 498 autorizaciones de 500. Las filas 43 y 337 acumulaban 48 y 47 consultas. Las 33 alarmas estaban en OK con acciones habilitadas. En doce colas solo se observaron dos mensajes diferidos de autorización |

Con un único token de lectura se obtuvieron ocho respuestas HTTP 200. Se leyó el lote y se consultaron las filas 43, 337 y 500 durante la transición y tras la activación. Ambos resúmenes coincidieron con las lecturas fuertes. No hubo reemisión ni admisiones de prueba adicionales. El 429 de transición y la continuidad de ventas nuevas se verificaron localmente. Aún no se ha demostrado en AWS el reparto entre cuatro emisores bajo carga.

#### Consumo durante el cambio

CloudWatch registró las siguientes sumas en ventanas de diez minutos con diez muestras por serie. El período posterior ya lee ambos carriles y precede a la reapertura de las altas masivas.

| Métrica | 10:46–10:56 | 11:02–11:12 |
|---|---:|---:|
| Lecturas consumidas en GSI_DUE, unidades | 160 | 320 |
| Invocaciones del conciliador | 50 | 50 |
| Duración acumulada del conciliador, ms | 8.367,55 | 12.797,84 |
| Errores y limitaciones del conciliador | 0 | 0 |

Las lecturas del índice se duplicaron y la duración acumulada creció un 53 % en esta muestra. Las consultas administrativas afectaron a la tabla base. Evitar extrapolar a la factura mensual. Medir por separado el consumo en reposo, el costo por mil resultados terminales y la latencia de recuperación antes de ajustar la frecuencia.

## Desviaciones de la arquitectura

ADR 014 precisa §8 para dev y mantiene la tasa existente. Se comparte la tabla, el índice, los disparadores, las colas y los clientes existentes. La fila de arbitraje por operación y el saldo por emisor pueden concentrar escrituras. La prueba en memoria no mide esa contención. Cualquier ampliación de tasa depende de evidencia operativa.

## Preguntas para el arquitecto

Se cumplió el criterio de #197 en la prueba local. Queda por medir en dev con tráfico representativo. Antes de admitir una quinta empresa se debe dimensionar un reparto que supere la capacidad de cuatro grupos reservados.

## Pendiente para Francisco

Mantener #259 abierto. Preparar identidades, series y credenciales independientes antes de una ventana con cuatro empresas reales. Validar la [reversión](../runbooks/dev_celcer.md#activación-multiempresa-de-dev) en una ventana controlada. Completar conciliación de #77 y medir con detalle fallos, aislamiento, firma, XML, RIDE y costo. Mantener producción fuera del ejercicio.
