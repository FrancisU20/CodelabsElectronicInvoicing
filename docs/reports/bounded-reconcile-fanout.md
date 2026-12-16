# H-R9 · Rondas acotadas del reconciliador

## Alcance y decisión

[#195](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/195), base `9be5715`. Se aplica la [cuarta revisión §6](../reviews/stage-4-dev-recovery.md#6-solución-recomendada-h-r9) y se actualiza [T4.21](../architecture/decisions/reconciliation_window.md). Cada tick emite cuatro grupos. Se reservan seis ejecuciones. La ventana conserva su control condicional de versión y libera el lease al detenerse entre páginas por plazo. El evento de posición anterior sigue admitido.

Cada grupo procesa WORK antes de WATCH y rota los dos subconjuntos por minuto. El corte de 40 s se evalúa al comenzar cada posición y tras terminar cada página. Una página ya iniciada puede sobrepasarlo. El resumen registra visitadas, diferidas, fallidas y páginas devueltas. El fallo de una posición no cancela las siguientes. La rotación adelanta un puesto por minuto, no guarda un segundo cursor. La prueba de rotación concede tiempo a una posición por minuto. La prueba del presupuesto concede tiempo a tres y exige cinco diferidas.

## Verificación local

- `ruff check .` sin hallazgos. `ruff format --check .` 854 archivos conformes.
- `mypy --strict src infra simulators tests` sin errores en 687 archivos.
- `pytest -m "not integration"` 1.298 aprobadas, 37 excluidas. Las ocho pruebas de la decisión suman diez casos por la parametrización de cobertura. Se trasladaron las comprobaciones anteriores de ausencia de alarma y edad de 300 s a la prueba del contrato actualizado.
- `fab guard --target origin/dev` sin hallazgos. Escaneo local de secretos del diff sin coincidencias.

## Mutaciones

Copia nueva de git archive para cada mutación. PYTHONPATH apuntó a src y a la raíz de cada copia. Se verificó el origen del módulo en el control y en el mutante, con bytecode y caché de pytest deshabilitados y sin __pycache__. Cada control se ejecutó antes del cambio. Las nueve mutaciones fallaron por la prueba indicada.

| Mutación | Control | Fallos | Prueba |
|---|---:|---:|---|
| M1 · 32 eventos por tick | 1 | 1 | `test_reconciler_fanout_fits_reserved_concurrency` |
| M2 · pertenencia por ≤ | 3 | 2 | `test_round_groups_cover_every_position_exactly_once` con K 4 y 32 |
| M3 · omitir plazo de posición | 1 | 1 | `test_round_defers_positions_after_the_deadline` |
| M4 · orden fijo | 1 | 1 | `test_round_rotates_so_deferred_positions_run_first_next_minute` |
| M5 · liberar solo al agotar páginas | 1 | 1 | `test_window_stops_between_pages_at_the_deadline_and_releases_the_lease` |
| M6 · omitir aislamiento | 1 | 1 | `test_round_isolates_a_failing_position_and_continues` |
| M7 · reserva igual a grupos | 1 | 1 | `test_reconciler_fanout_fits_reserved_concurrency` |
| M8 · excluir throttles | 1 | 1 | `test_reconciler_throttles_and_event_age_are_alarmed` |
| M9 · edad 300.000 ms | 1 | 1 | `test_reconciler_throttles_and_event_age_are_alarmed` |

## Síntesis y compatibilidad

Se compararon las diez plantillas JSON de `cdk synth --no-lookups` con los destinos de ejemplo y sin credenciales. Las siete ajenas a Stage 2 son idénticas. En dev, certificación y producción solo cambiaron el código y el metadato de paquete de 17 funciones, la reserva del reconciliador (4 a 6), RECONCILE_FANOUT (4), ReconcilerAsyncEventAge (60.000 ms, dos periodos), y se añadieron reconcilerThrottled y ReconcilePositionDeferred (umbral 1, tres periodos para diferimientos). Sin bajas ni cambios IAM.

La reversión requiere pausar y drenar los eventos de grupo antes de volver al código anterior. El reparto por emisor sigue fuera de alcance.

## Preguntas para el arquitecto

Verificar el corte entre páginas, el aislamiento y la prioridad de WORK si WATCH queda diferido. Antes del segundo despliegue corresponde revisar el cambio y cerrar la recuperación. Tras desplegar se requieren 60 minutos con cinco invocaciones y 32 posiciones visitadas por minuto, edad máxima menor a 60 s, sin throttles, descartes, errores, fallos de registro, posiciones diferidas ni mensajes nuevos en la DLQ. Ninguna prueba local demuestra capacidad en AWS.

## Correcciones F-1 a F-3

[Dictamen de #195](../reviews/issue-195.md#hallazgos). Base `ed6753b`. El grupo deja de iniciar WORK a los 30 s y permite iniciar WATCH hasta los 40 s. Cada ventana recibe el plazo de su modo. Una página en curso puede sobrepasar el corte. Con el reloj sintético, WORK visitó 0 y 4 durante el primer minuto y WATCH avanzó con su propio plazo. El segundo minuto WATCH comenzó por 4.

Cada mutación usó una copia independiente de git archive, PYTHONPATH local, origen de importación verificado, sin bytecode ni caché y con control positivo previo.

| Mutación | Prueba | Control | Fallos del mutante |
|---|---|---:|---:|
| F-1 · WORK sin reserva | `test_round_keeps_watch_progress_under_sustained_work` | 1 | 1 |
| X1 · WATCH sin rotación | `test_round_keeps_watch_progress_under_sustained_work` | 1 | 1 |
| X12 · deadline=None | `test_round_defers_positions_after_the_deadline` | 2 | 2 |

Ruff sin hallazgos, formato conforme en 856 archivos, mypy estricto sin errores en 687, pytest sin integración con 1.300 aprobadas y 37 excluidas. Guard sin hallazgos. Síntesis con destinos de ejemplo, sin credenciales ni lookups. Frente a dev solo cambiaron Code y el metadato de paquete de 17 funciones en cada una de las tres Stage 2. Las otras siete plantillas son idénticas. Sin despliegue. Ninguna prueba local demuestra capacidad en AWS.
