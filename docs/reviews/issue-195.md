# Revisión #195 · H-R9, fan-out acotado del reconciliador

**Dictamen:** Cambios menores.
**Commit revisado:** `2dde037`, fusionado en dev como `2446ff8` (diff `9be5715...2446ff8`). Especificación: [cuarta revisión, §6](stage-4-dev-recovery.md#6-solución-recomendada-h-r9).

Los cambios no requieren otra revisión completa. Las tres correcciones de abajo deben estar fusionadas antes del segundo despliegue. El dictamen de cierre de la recuperación sigue pendiente porque todavía no existe la evidencia del lote terminado (§5).

## Verificación ejecutada

En un worktree limpio de `2446ff8`:

- **`ruff check .`:** sin hallazgos.
- **`ruff format --check .`:** 855 archivos conformes.
- **`mypy --strict src infra simulators tests`:** sin errores en 687 archivos.
- **`pytest -m "not integration"`:** 1.298 aprobadas y 37 excluidas. Coincide con el reporte.
- **`cdk synth --no-lookups`** de `9be5715` y de `2446ff8`, con los destinos de ejemplo y sin credenciales, comparando recurso por recurso:
  - Siete plantillas son idénticas: dos foundation de prod, una de dev, OIDC de dev y prod, simuladores y evidence.
  - Las tres Stage 2 (dev, certificación y producción) tienen el mismo cambio:
    - se añaden `ReconcilePositionDeferred` y `reconcilerThrottled`;
    - en `ReconcilerAsyncEventAge` cambian el umbral y los periodos;
    - en el reconciliador cambian el código, la variable `RECONCILE_FANOUT = 4` y la reserva, de 4 a 6;
    - en otras 16 funciones solo cambian el código y el metadato.
  - Ninguna baja ni recurso IAM modificado.
  - Las tres alarmas tienen la acción SNS:
    - `ReconcilePositionDeferred`: Sum ≥ 1, en 3 periodos de 60 s, con la dimensión `Environment` que usa `publish`;
    - Throttles: Sum ≥ 1 en 300 s;
    - `AsyncEventAge`: Maximum > 60.000 en 2 periodos de 60 s.
  - La suma de reservas de Stage 2 es 21.
- **Mutaciones:** cada una en una copia `git archive` nueva, con `PYTHONPATH` a la copia, `-B`, sin caché y con el origen del módulo verificado. El control pasó 22 de 22 en las cuatro pruebas afectadas. Reproduje dos de las nueve del reporte y añadí ocho propias:

| # | Mutación | Resultado |
|---|---|---|
| M5 (reproducida) | `leaseUntil: 0` solo con `remaining == 1` | Detectada |
| M8 (reproducida) | Excluir al reconciliador de Throttled | Detectada |
| X2 | Sin la guarda de subconjunto vacío (K = 32) | Detectada |
| X5 | Sin la rama del evento antiguo | Detectada |
| X7 | WATCH antes que WORK | Detectada |
| X9 | Presupuesto de 59 s | Detectada |
| X10 | Contar como fallidas las posiciones con 0 páginas | Detectada |
| X11 | No publicar `ReconcilePositionDeferred` | Detectada |
| **X1** | **Sin rotación en WATCH** | **Sobrevive (F-2)** |
| **X12** | **El grupo no pasa el plazo a la ventana (`deadline=None`)** | **Sobrevive (F-3)** |

No accedí a AWS.

## Verificación por punto

1. **Distribución, cobertura y rotación.**
   - WORK tiene los índices 0–15 y WATCH los 16–31. El grupo g toma los índices con i % K == g, así que con K = 4 cada grupo tiene 4 WORK y 4 WATCH de los mismos shards.
   - La prueba parametrizada (K = 1, 4 y 32) demuestra 32 posiciones sin solapes y WORK antes que WATCH.
   - El caso de un subconjunto vacío (K > 16) está protegido (X2).
   - La rotación avanza una posición por minuto en cada subconjunto. Mientras un grupo visite al menos una posición por minuto, cada posición de WORK encabeza la lista al menos una vez cada 4 minutos.
   - La rotación de WATCH no tiene prueba (F-2).
2. **Plazo y lease.**
   - El plazo se comprueba antes de iniciar cada posición (`takewhile`, evaluado de forma perezosa) y después de cada página.
   - Con `stop`, el checkpoint guarda el cursor y `leaseUntil: 0` en la misma transacción condicionada por versión, y no consulta la página siguiente.
   - `_start` admite la reanudación en el minuto siguiente. La `window` del minuto actual impide una segunda pasada en el mismo minuto.
   - La prueba de ventana lo demuestra con tres páginas.
   - Desborde máximo: una página iniciada antes de los 40 s. Deja 20 s de margen frente al timeout de 60 s.
   - El paso del plazo desde el grupo hasta la ventana no tiene prueba (F-3).
3. **Aislamiento.**
   - `_visit` aísla cualquier excepción salvo `InjectedFault`, registra `reconcile_position_failure` con `ReconcileRecordFailure` y continúa.
   - Si la consulta falla, no se escribe lease y la posición se reintenta de inmediato. Si falla después del lease, se reintenta al vencer (60 s).
   - Las versiones no escalares, que antes fallaban la invocación, ahora fallan solo su posición. La decisión T4.21 se actualizó en consecuencia.
4. **Compatibilidad.**
   - El evento `{"shard", "monitor", "cursor"}` se reconoce antes de leer `RECONCILE_FANOUT` y ejecuta una posición sin plazo.
   - Los 30 mensajes de `reconciler-dlq` no se re-envían.
   - Si se revierte, la versión anterior no reconoce `{"group": g}`. Por eso la decisión T4.21 obliga a pausar y drenar antes. Es correcto.
5. **Fan-out y reserva.**
   - 4 grupos y una reserva de 6: el programador + 4 grupos + 1 solape, por ejemplo una ejecución tardía o un reintento.
   - La prueba de infraestructura ata la plantilla y el manejador: el número de eventos emitidos es igual a `RECONCILE_FANOUT` y la reserva es al menos `RECONCILE_FANOUT + 2`.
6. **Alarmas.** Conformes con §6 (ver la síntesis). Las comprobaciones anteriores (sin alarma de throttles y edad de 300 s) se sustituyeron por el contrato nuevo. No se debilitó ninguna prueba sin causa.
7. **Pruebas y mutaciones.**
   - Están las ocho pruebas de §6 con sus nombres, más los dos casos parametrizados.
   - Las nueve mutaciones del reporte constan como detectadas y reproduje M5 y M8.
   - X1 y X12 revelan dos huecos (F-2 y F-3).
8. **Síntesis e IAM.** Conformes con el reporte y sin cambios IAM.
9. **WATCH diferido bajo carga sostenida de WORK (F-1).**
   - Dentro del grupo, WATCH solo empieza si las 4 posiciones WORK terminan antes de los 40 s. Con un coste de unos 2,5 s o más por página (por ejemplo, con throttling de DynamoDB o latencia de S3 con 4 páginas por posición), WATCH no arranca en ningún minuto mientras dure la carga.
   - **Efectos:**
     - no se emiten `ExpiredIntent` ni `AdmissionPendingOverdue`, y sus alarmas vuelven a OK por falta de datos justo durante la sobrecarga;
     - se pierde la activación temprana de admisiones COMMITTED (`CommittedAdmissionOverdue` a los 2 min). WORK las activa igualmente al vencer los 15 min, así que no hay pérdida de corrección, sino de latencia y de alertas.
   - `ReconcilePositionDeferred` avisa a los 3 minutos, así que no es un fallo silencioso. Aun así, el diseño debe garantizar progreso a ambos modos.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| F-1 | Menor | `src/invoicing/application/reconciliation_round.py` `run`; `src/invoicing/composition/reconcile.py` `_group` | Con WORK sostenido, WATCH puede quedar diferido indefinidamente, lo que oculta `ExpiredIntent` y `AdmissionPendingOverdue` durante la sobrecarga. | Añadir `WATCH_RESERVE = timedelta(seconds=10)` en `reconciliation_round.py`. En `run`: <br>· WORK usa `deadline - WATCH_RESERVE` para iniciar posiciones; WATCH usa `deadline`; <br>· `execute` pasa a `Callable[[int, bool, datetime], int]` y recibe el plazo de su modo; <br>· `_group` pasa ese plazo a `ReconciliationWindow.run`. <br>Actualizar en `reconciliation_window.md` la frase «Con trabajo sostenido en WORK, WATCH puede agotar su presupuesto antes de comenzar»: WATCH dispone de al menos 10 s por grupo y minuto. | `test_round_keeps_watch_progress_under_sustained_work` en `test_reconciliation_round.py`: <br>· un `execute` falso que avanza el reloj 15 s por WORK y 1 s por WATCH; <br>· minuto 1: dos WORK (0 y 4), con plazo `START + 30 s`, y al menos un WATCH con plazo `START + 40 s`; <br>· minuto 2: el primer WATCH visitado es el shard 4. <br>Mutaciones detectadas: plazo completo para WORK y X1. |
| F-2 | Menor | `tests/acceptance/test_reconciliation_round.py` | La rotación de WATCH no tiene prueba (X1 sobrevive). | La cubre el minuto 2 de la prueba de F-1. Sin prueba separada. | X1 detectada. |
| F-3 | Menor | `tests/acceptance/test_reconciliation_round.py::test_round_defers_positions_after_the_deadline` | El grupo podría dejar de pasar el plazo a la ventana sin que ninguna prueba falle (X12 sobrevive). | Añadir a esa prueba la aserción de que cada llamada a `ReconciliationWindow.run` recibe `deadline` igual al plazo de su modo: `START + 30 s` para WORK tras F-1. | X12 detectada. |

No hay hallazgos bloqueantes ni mayores.

## Respuestas a las preguntas del reporte

- **Corte entre páginas:** correcto. El cursor y la liberación del lease quedan en la misma transacción condicionada, y la reanudación ocurre en el minuto siguiente sin repetir páginas.
- **Aislamiento:** correcto, por posición, con métrica y log sin datos sensibles (la huella de la clave).
- **Prioridad de WORK frente a WATCH:** se mantiene WORK primero, con una reserva mínima para WATCH (F-1).
- **Criterios tras desplegar:** se confirman los de §6 de la cuarta revisión. Se cuentan desde el segundo tick completo tras el despliegue: si el despliegue coincide con un tick del código anterior, puede quedar un throttle de transición. Si ocurre, se registra y no invalida la ventana de aceptación.

## Propuestas de cambio de arquitectura

Ninguna. El cambio respeta el Anexo 02 y actualiza la decisión T4.21.

## Para Francisco

**H-R9 está bien hecho.** Solo faltan una pequeña reserva de tiempo para WATCH y dos aserciones de prueba. Codex puede corregirlo y fusionarlo a dev sin otra revisión completa, siempre que demuestre detectadas las mutaciones X1, X12 y la de F-1, y que Quality pase. Verificaré esa corrección junto con el dictamen de cierre.

**Requisitos del segundo despliegue**, que sigue sin autorizarse:
1. El dictamen de cierre de la recuperación (pendiente, §5).
2. Las correcciones F-1 a F-3 fusionadas.
3. La política IAM de #189 aplicada, con la autorización «Autorizo publicar la política de bootstrap generada y eliminar la política en línea del rol de ejecución de dev», después del dictamen de cierre.
4. El despliegue desde un SHA de dev que contenga #188, #189, H-R9 y F-1 a F-3. En Stage 2 de dev solo deben cambiar:
   - las alarmas de #188 y las de H-R9;
   - la reserva y la variable del reconciliador;
   - el código.
5. La aceptación en dev: 60 minutos con 5 invocaciones por minuto y 32 posiciones visitadas por minuto en los resúmenes, y ninguno de los siguientes:
   - throttles, descartes ni errores;
   - `AsyncEventAge` máximo de 60 s o más;
   - `ReconcileRecordFailure` ni `ReconcilePositionDeferred`;
   - mensajes nuevos en `reconciler-dlq`.

La escalera y P-15 no se autorizan.

## Dictamen de cierre de la recuperación (pendiente)

Todavía no existe la evidencia del lote terminado. Cuando exista la sección «Cierre del lote» completa en `docs/reports/stage-4-dev-evidence.md`, emitiré el dictamen de cierre verificando:
- los criterios de éxito de la segunda revisión §11, con el criterio del reconciliador sustituido según la cuarta revisión §7;
- las detenciones y su tratamiento;
- la acreditación de las 32 posiciones según la cuarta revisión §5, antes de la autorización de `reconciler-dlq`;
- el tratamiento de `issue-bulk-dlq`;
- la retención, el primer barrido y el costo con el modelo de H7.
