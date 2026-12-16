# Revisión · Recuperación del incidente de carga masiva en dev

**Dictamen:** Bloqueado por falta de evidencia
**Commit revisado:** `3fd0a03` (cabeza de `origin/dev`)
**SHA reservado para la recuperación:** `4f88466`

## Evidencia buscada

No existe la sección «Drenaje del lote anterior» de `docs/reports/stage-4-dev-evidence.md`. Tampoco existe la sección «Despliegue de guardas de retención».

| Fuente | Resultado |
|---|---|
| `origin/dev` en `3fd0a03` | El reporte termina en «Recuperación bajo contención» y su «Diagnóstico posterior y condiciones pendientes», todo anterior a 4d. |
| Todas las ramas remotas | Ninguna contiene ninguna de las dos secciones. |
| PRs abiertos | Solo #98, ajeno a esta tarea. Ningún PR de evidencia. |
| Worktrees locales de Codex | Ninguno contiene las secciones. |
| #115 | El último comentario es la ejecución P-15 incompleta sobre `446b8d8`, anterior a 4d. |

En esta conversación, Francisco no ha dado la autorización «autorizo la recuperación de dev». La recuperación no consta como ejecutada.

## Lo que sí queda verificado

- **#182 (`890f885`).** F1 y F2 son solo pruebas:
  - las dos aserciones de `extend_retention` en `test_manifest_store.py`;
  - `test_admission_sweep_counts_only_confirmed_deletions`.
  
  El merge no cambia `src` ni `infra` respecto de lo revisado en `c1c7464`.
- **#183 (`3fd0a03`).** `src` e `infra` son idénticos a la cabeza revisada `94c3fc3`.
- **Mutaciones Y2 e Y7.** No las reproduje en esta ronda; me baso en el reporte de Codex.

Con esto, E1–E5 y N1 quedan cerrados en código, conforme a [stage-5-retention-guards.md](stage-5-retention-guards.md).

## Respuestas

1. **Recuperación: no aprobada.** No se ha ejecutado o, al menos, no hay evidencia. El incidente de dev sigue abierto.
2. **Segundo despliegue desde `3fd0a03`: no procede todavía.** Requiere antes que esta recuperación quede aprobada. Tampoco hay evidencia de que se haya ejecutado. Si se hubiera desplegado sin recuperar primero, sería una desviación que habría que declarar.
3. **Escalera 100/500/1.000/5.000 y P-15: bloqueadas.** Faltan la recuperación aprobada, el segundo despliegue validado y las alarmas nuevas en OK.
4. **Hallazgos:** ninguno de código. El único pendiente es la evidencia operativa.

## Evidencia exacta que falta

Va en `docs/reports/stage-4-dev-evidence.md`, sección «Drenaje del lote anterior». Todo sanitizado, sin ARN, identificadores de cuenta, cuerpos de mensajes ni datos personales.

1. **Autorización y SHA.**
   - Fecha de la autorización de Francisco.
   - Worktree `--detach` en `4f88466`.
   - Cuenta confirmada con `sts get-caller-identity` (solo el alias del perfil).
   - `aws:asset:path` de una función de Stage 2 que corresponda a ese SHA.
2. **Fotografía previa ampliada.**
   - Estado del lote y `admissionKey` de su cabecera.
   - HeadObject de anchor y decisión, con su versión.
   - Conteos por estado de filas y documentos.
   - Profundidad de colas y DLQ.
   - Estado de todas las alarmas.
   - Modo del control de correo.
3. **`cdk diff`** exactamente igual a la lista autorizada desde `1e21bdd`, con Evidence sin desplegar. Si aparecen `AdmissionSweepFailure` o `AdmissionSweepErrors`, el SHA es incorrecto.
4. **Drenaje.**
   - Conteos finales que cuadren con el lote: autorizados, no autorizados y pendientes en cero.
   - Un solo envío por documento autorizado.
   - Ninguna intención huérfana.
   - Paso de 100 con como máximo 3 envíos por autorizado.
   - `BulkPressure` sin ALARM sostenida durante más de 15 minutos.
5. **DLQ.** Mensajes encontrados, reconducidos o conciliados uno a uno, sin `PurgeQueue`, y profundidad final en cero.
6. **Anchor y decisión.**
   - Las mismas versiones antes y después.
   - `GetObjectRetention` ≥ `closedAt + 90 días` tras el cierre del lote.
7. **Alarmas.** `require_alarms_ok` en verde al terminar.
8. **Primera ejecución del barrido, dentro de las 24 h.**
   - Invocaciones, `Errors` y duración.
   - Objetos de `admissions/` con más de 96 días.
   - Si hubo `Errors`, constancia de que la regla se deshabilitó.

## Bloqueos que se mantienen

- No hay segundo despliegue sin este dictamen aprobado.
- No hay escalera ni P-15 sin el segundo despliegue validado.
- #115, #83, #148 y #124 siguen abiertos.

## Para Francisco

Nada ha avanzado en AWS. El siguiente paso es tuyo:
1. Renueva la sesión SSO.
2. Escribe a Codex «autorizo la recuperación de dev».
3. Cuando Codex entregue el PR de evidencia, lo reviso contra la lista anterior.

---

# Segunda revisión · Drenaje detenido por presión sostenida

**Dictamen:** Recuperación **no aprobada, incompleta**. Procede una ventana excepcional con las condiciones de esta revisión.
**Commit revisado:** `7550725` (`origin/dev`, evidencia de #186)
**SHA desplegado en dev:** `4f88466`, sin #182 ni #183
**Evidencia:** [stage-4-dev-evidence.md · Drenaje del lote anterior](../reports/stage-4-dev-evidence.md#drenaje-del-lote-anterior)

## Respuesta corta

- **La mitigación de 4d funciona en lo que pudo observarse.** Sin amplificación, sin errores y sin pérdida de integridad fiscal.
- **La parada no la causó un fallo del producto.** La causó una condición de detención que fijé yo en 4d y que era incompatible, por construcción, con una cola inicial de más de 20.000 mensajes. Es un hallazgo propio (H-R1).
- **El lote no está terminado** y falta demostrar el cierre.

## Verificación de la evidencia

**Cuadres comprobados:**
- Línea base: 288 + 9.706 + 3 + 2 + 1 = 10.000.
- Última lectura: 379 + 1 + 3 + 9.616 + 1 = 10.000.
- Avance de cursores: (132−70) + (92−74) + (74−74) + (85−74) = 91, igual a `BulkFiscalProgress = 91`.
- Recepciones nuevas: 380 − 288 = 92 = 91 avances + 1 documento SUBMITTING con recepción y sin avance de su serie. Coincide con la regla de `TurnReceipt.advances_series`: solo RECEIVED, o RETURNED clasificado, avanza la serie.
- 380 claves, cada una con una sola recepción. Sin claves ni secuenciales nuevos y con filas iguales a documentos. **Integridad fiscal intacta.**

**Hipótesis de BulkPressure, comprobada en el código.** En [stage2_queues.py](../../infra/stage2_queues.py) (`_monitor_bulk`), la cláusula `depth > 2 * MANIFEST_MAX_ROWS` (20.000) basta por sí sola para la alarma, en un `OR` sin condición de tendencia. Con 3 periodos de 5 minutos y `Maximum`:

- **Momento del ALARM.** La alarma entró en ALARM a las 03:56:47, antes de consumir nada. Se creó en este despliegue y su primera evaluación ya vio 42.626 mensajes.
- **Ritmo de vaciado.** El vaciado neto observado fue de unos 600 mensajes por minuto: de 42.626 a 34.518 en 13,5 minutos.
- **Duración mínima.** Al menos (42.626 − 20.000) / 600 ≈ 38 minutos, más un periodo completo por debajo del umbral. En total, unos 45 minutos en ALARM.
- **Consecuencia.** Para cumplir «ALARM < 15 min» hacían falta más de 1.500 mensajes por minuto, 2,5 veces lo observado. La detención era inevitable con cualquier vaciado sano.

Las otras dos cláusulas estaban en falso:
- **Amplificación:** enviados / eliminados = 306 / 8.659 = 0,035, frente a 3,7 en el incidente original.
- **Estancamiento:** hubo 91 avances fiscales.

## 1. ¿Funciona la mitigación de 4d?

**Demostrado en esta ventana (13,5 minutos):**
- **Fin del bucle de amplificación.** Se eliminaron 28 mensajes por cada uno enviado.
- **Conversión de copias.** Las copias del rezago se convierten en espera delegada o terminan como ALREADY_DONE: las intenciones INVOICE en PUBLISHED bajaron de 9.716 a 1.820 sin efectos fiscales.
- **Estabilidad.** 0 errores Lambda, 0 `IntentConsumerFailure` y ningún mensaje nuevo en las DLQ.
- **Integridad fiscal.** Recepción única por clave, sin claves ni secuenciales nuevos y con cursores monótonos.
- **Holgura del consumidor.** 8.739 invocaciones con 91,5 ms de media. La concurrencia 2 trabajó al 49 % de su capacidad, así que el consumidor no es el cuello de botella.

**Sin demostrar:**
1. Terminar las 10.000 filas, cerrar el lote (`closedAt`, `countsAreFinal`) y ampliar la retención hasta `closedAt + 90 días`.
2. El reconciliador acotado (T4.20 y T4.21) con rezago real. `ReconcileDue` no se habilitó.
3. La recuperación del SUBMITTING por la ruta de lease vencido (§5 de esta revisión).
4. La causa de la serie 3, inmóvil en 74/147 toda la ventana con un intento en vuelo desde antes de reanudar.
5. El resultado de las DLQ: re-envío de `issue-bulk-dlq` y eliminación de los eventos del reconciliador.
6. La contigüidad del feed desde `lastSeq` 21.719 hasta el cierre. El avance de `lastSeq` no basta.
7. El rendimiento fiscal tras el vaciado.
8. La primera ejecución del barrido. La regla quedó habilitada sin invocación observada.
9. El costo de la recuperación con el modelo de H7, restando la base ociosa.

## 2. ¿Procede una ventana excepcional?

**Sí.** BulkPressure no se modifica, no se silencia y sigue notificando. Solo durante esta ventana, la condición «BulkPressure en ALARM más de 15 minutos» se sustituye por sus cláusulas evaluadas por separado, más condiciones propias del drenaje (§11).

No es una relajación. La amplificación y el estancamiento siguen deteniendo a los 15 minutos. Además se añaden tres controles que antes no existían:
- vaciado neto mínimo;
- plazo máximo para salir de la cláusula de profundidad;
- vigilancia por serie.

## 3. Cambio permanente de BulkPressure (H-R2)

**Sí conviene.** La alarma de profundidad mezcla tres estados distintos:

| Estado | Señal | Acción |
|---|---|---|
| Acumulación creciente | `depth > 20.000` y la cola no se vacía (`deleted < 2 × sent`) | Detener |
| Amplificación | `sent > 3 × deleted` con `depth > 1.000` (sin cambio) | Detener |
| Estancamiento fiscal | `depth > 0`, `age ≥ 360 s` y `progress < 1` (sin cambio) | Detener |
| Rezago en vaciado sano | `depth > 20.000` con `deleted ≥ 2 × sent` | Informar, no detener |

El nivel de rezago no se pierde: pasa a una alarma nueva, `BulkBacklog`. Sigue en `require_alarms_ok`, así que ninguna escalera empieza con rezago. No es condición de parada de un drenaje.

Esta corrección no es necesaria para la recuperación, que usa la ventana excepcional. Sí lo es antes de la escalera, que debe ejecutarse con la semántica que irá a producción. Los cambios exactos están en §10.

## 4. Mensajes eliminados frente a progreso fiscal

No son la misma magnitud:
- **Mensajes eliminados:** 8.659, casi todos copias del rezago antiguo, resueltas sin efecto fiscal o convertidas en espera delegada.
- **Avance fiscal:** 91 recepciones, unas 6,7 por minuto. Las autorizaciones pasaron de 288 a 375 en la ventana y a 379 en la lectura posterior.

**Proporción.** Unas 95 eliminaciones por recepción. Es esperable mientras haya rezago; no mide eficiencia.

**Qué limita el ritmo fiscal.** No lo limitan Lambda ni SQS:
- **Serialización por serie.** El siguiente documento se despacha solo tras la recepción del anterior.
- **SOAP masivo.** Hay un único SOAP masivo en vuelo por emisor: `issuer_slots − reserved_slots = 1` en `CERTIFICATION_LIMITS`.
- **Despertador perdido en la cola.** La latencia del mensaje que despierta al sucesor crece en una cola estándar con decenas de miles de mensajes. El reparto desigual lo refleja: la serie 1 avanzó 62, la 2 avanzó 18, la 4 avanzó 11 y la 3 no avanzó.

**Predicción verificable:** al bajar la profundidad, el ritmo de recepciones por minuto debe subir.

**Proyección:**
- Si el ritmo sigue en 6,7 por minuto, el resto (9.620) tarda unas 24 horas.
- El techo que imponen los límites desplegados es 1 recepción masiva por segundo (unas 2,7 horas).

Hay que medir aparte, cada 5 minutos:
- vaciado neto (`deleted − sent`);
- recepciones por minuto (`BulkFiscalProgress`);
- autorizaciones por minuto;
- avance de cada serie.

## 5. Documento SUBMITTING con recepción confirmada

**Situación.** Hubo transmisión, así que R1 no aplica: exige fallo antes de enviar bytes. R2 sigue pendiente y no se aplica de forma automática. R3 tampoco hace falta, porque la recepción existe. **Cero retransmisiones, sin acción manual sobre su estado.**

**Ruta prevista en el código** ([dispatch_invoice.py](../../src/invoicing/application/dispatch/dispatch_invoice.py), `prepare` y `_recover_sending`), al procesarse de nuevo su intención:

1. **Con resultado en el diario de intentos:** `DispatchCompletion` lo aplica sin enviar. El documento pasa a SRI_RECEIVED, el poller lo autoriza y la serie avanza.
2. **Sin resultado, con el lease de 90 s vencido:** se registra `UNCERTAIN` (`SEND_LEASE_EXPIRED`). El documento pasa a RECONCILING con el turno retenido. La consulta por clave encuentra la recepción. El documento pasa a AUTH_PENDING o AUTHORIZED, y el poller libera el turno retenido.
3. **Clave y secuencial:** se mantienen en ambos casos.

**Antes de reanudar (solo lectura):**
- huella del documento, serie y posición;
- `currentAttemptId`, fase del intento y `sendLeaseUntil`;
- presencia (HeadObject) de la solicitud y del resultado en `attempts/`;
- estado de su intención;
- una sola recepción en el simulador.

**Criterios:**
- se resuelve sin una segunda recepción, con la misma clave y el mismo secuencial;
- `UNCERTAIN` sube como mucho 1, solo por este documento;
- su serie avanza tras la resolución.

**Detención:**
- una segunda recepción de esa clave;
- el documento sigue en SUBMITTING 30 minutos después de que su intención sea procesable;
- el documento pasa más de 60 minutos en RECONCILING (`ReconcileOverdue`).

Si la intención no está viva, la vuelve a publicar `ReconcileDue` (§6). Nunca se escribe a mano.

## 6. Cuándo habilitar ReconcileDue

La regla de 4d («< 100 durante 10 minutos o a las 2 horas») tenía un objetivo: observar `issue-bulk` aislado. Ese objetivo ya se cumplió con 13,5 minutos limpios. Mantener el reconciliador apagado dos horas deja sin republicar las cabezas de serie con mensaje perdido o en DLQ, que es justo su función.

**Nueva regla para este incidente.** Se habilita `ReconcileDue` en lo que ocurra primero:
- profundidad visible < 100 durante 10 minutos;
- 60 minutos después de reanudar, si en los últimos 15 minutos `sent ≤ 0,5 × deleted` y no hay ninguna condición de parada activa.

**Impacto esperado.** Como mucho se republican las intenciones PUBLISHED vencidas (1.820 en la última lectura). El retroceso de T4.20 y el presupuesto de T4.21 lo acotan. Es menos del 6 % del rezago.

**Detención propia tras habilitarlo:**
- `sent > deleted` durante dos periodos seguidos de 5 minutos con `depth > 1.000`: pausar solo `ReconcileDue` y diagnosticar;
- `ReconcileRecordFailure > 0`, throttles del reconciliador o `AsyncEventsDropped`: pausar ambos.

## 7. Mensajes del reconciliador en DLQ (30, seis con cursor del modelo anterior)

**Comprobado.** El manejador solo usa `shard` y `monitor` del evento ([reconcile.py](../../src/invoicing/composition/reconcile.py), `handler`). `ReconcileCursor.cursor` se interpreta y se descarta, porque `ReconciliationWindow` trabaja desde su propio punto de control `RECONCILE#` con lease y versión. Los seis cursores antiguos son inertes en el modelo actual. No transportan datos de negocio.

**Tratamiento:**
1. No se re-envían; no aportan nada que la regla programada no haga.
2. Esperar a que las 32 posiciones (16 shards × WORK/WATCH) completen al menos una pasada iniciada después de habilitar `ReconcileDue`. La evidencia es una versión de cada `RECONCILE#` con fecha posterior y el punto de control al principio, o ausente tras la pasada.
3. Registrar el número (30) y la huella conjunta, y confirmar de nuevo las posiciones de los seis con cursor: WATCH 0, 1, 7, 8 y 8, y WORK 10.
4. `DeleteMessage` uno por uno con su recibo. Nunca `PurgeQueue`.
5. Profundidad final 0 y su alarma en OK.

**Seguimiento (Menor):** el campo `cursor` de `ReconcileCursor` solo sirve para aceptar el formato antiguo. Cuando las DLQ estén vacías, se puede retirar en una tarea propia.

## 8. SoapLimiterSaturated, conflictos del feed y throttle

- **SoapLimiterSaturated (H-R3).**
  - **Por qué salta.** `SoapLimiter.acquire` la incrementa en cuanto no hay espacio libre o cupo de tasa. En el carril masivo, cuatro series compiten por un único espacio del emisor, así que la saturación es el mecanismo normal de contrapresión. Con umbral 1, la alarma salta en cualquier lote. No indica peligro: el efecto dañino, la falta de avance, ya lo detecta la cláusula de estancamiento.
  - **Qué conservar.** En el carril interactivo sí es una señal real.
  - **Durante la recuperación** no es condición de parada, porque no hay tráfico interactivo.
  - **Corrección permanente** en §10.
- **FeedWriteConflict (H-R4).**
  - **Cálculo.** 16 conflictos sobre 545 eventos de feed (de 21.719 a 22.264), unos 29 por cada mil.
  - **Comparación.** El disparador de A5 es 300 por mil.
  - **Por qué no es grave.** Las transacciones condicionales los reintentan sin romper la contigüidad (invariante 9).
  - **Defecto.** El umbral 1 contradice la O1 de 4d, que fija como medida los conflictos por mil escrituras.
  - **Durante la recuperación:** detener si se superan 300 por mil en 15 minutos.
  - **Corrección permanente** en §10.
- **Throttle (observación).**
  - **Qué pasó.** Hubo 1 throttle en 8.739 invocaciones, con 0 errores y sin mensajes nuevos en la DLQ.
  - **Configuración.** La concurrencia reservada de `issue-bulk` (2) es igual a la concurrencia máxima de su mapping (2), así que no deja holgura. Un throttle repetido incrementa el contador de recepciones y puede acabar en la DLQ.
  - **Ahora** no pido cambio.
  - **Detención:** throttles > 1 % de las invocaciones en 15 minutos.
  - **En la escalera:** si superan el 0,1 %, se abre un PR que fije la concurrencia reservada en la máxima + 1.

## 9. Incorporar al bootstrap la corrección IAM (H-R5)

**Evidencia.** El rol de ejecución de CloudFormation de dev tiene una política en línea añadida a mano, `InvoicingDevFoundationRestoreInventoryLifecycle`, que no está en `infra/bootstrap_policy.py`. Es deriva: un nuevo bootstrap, o la cuenta de producción al desplegar su Foundation, fallaría igual. T0.4 ya preveía que cada permiso que falte en un despliegue real se añada al generador con su prueba.

**Corrección exacta:**
- **Statement nuevo.** En `execution_policy`, para las cuentas que no son evidence, añadir las diez acciones de ciclo de vida de una política administrada:
  - `iam:CreatePolicy`, `iam:DeletePolicy`, `iam:GetPolicy`;
  - `iam:GetPolicyVersion`, `iam:ListPolicyVersions`, `iam:CreatePolicyVersion`, `iam:DeletePolicyVersion`;
  - `iam:TagPolicy`, `iam:UntagPolicy`, `iam:ListPolicyTags`.
- **Recurso.** `arn:aws:iam::<cuenta>:policy/<stack Foundation>-RestoreInventoryAccess*`, por ambiente de la cuenta (dev → dev; prod → certification y production). El nombre de la stack sale de la misma función que usa `infra/app.py`, no de un literal.
- **Sin vínculo.** No se añade `iam:AttachRolePolicy` ni `iam:DetachRolePolicy`: la vinculación la hace el runbook de restauración con su propia autorización.
- **Prueba** `test_execution_policy_covers_foundation_managed_policies`, parametrizada por tipo de cuenta:
  - sintetiza Foundation;
  - cada `AWS::IAM::ManagedPolicy` sin `ManagedPolicyName` debe quedar cubierta, con el patrón `<stack>-<logicalId>-XXXXXXXXXXXX` y las diez acciones;
  - el patrón no debe cubrir otro identificador lógico;
  - no debe haber acciones de vínculo.
- **Mutación:** retirar el statement debe hacer fallar la prueba.
- **Orden:**
  1. fusionar el PR;
  2. con la autorización de Francisco, publicar el documento generado como nueva versión predeterminada de `InvoicingCdkExecution` en dev;
  3. simular las diez acciones sobre el patrón y sobre un recurso de control;
  4. eliminar la política en línea;
  5. repetir la simulación.

  Se hace después de cerrar el incidente y antes de cualquier cambio de Foundation. Antes de desplegar Foundation de certificación o producción, se repite con la cuenta prod.
- **Proceso.** Hay que registrar quién autorizó el cambio IAM hecho en dev. Si no hubo autorización explícita de Francisco, consta como desviación de proceso.

## 10. Cambios de código e infraestructura

**PR A · `fix/issue-115-bulk-alarm-semantics`** (Refs #115 #172). Requiere mi revisión.

1. **BulkPressure** (`infra/stage2_queues.py`, `_monitor_bulk`):
   - la primera cláusula pasa a `((depth > 2*MANIFEST_MAX_ROWS) AND (FILL(deleted, 0) < 2 * FILL(sent, 0)))`;
   - en las otras dos cláusulas, `sent` y `deleted` también con `FILL(…, 0)`;
   - se mantienen 3 periodos de 5 minutos.
2. **BulkBacklog, alarma nueva:** `depth > 2*MANIFEST_MAX_ROWS`, `Maximum` de 5 minutos, 3 periodos, `notBreaching` y acción al tópico operativo.
3. **SoapLimiterSaturated** (`src/invoicing/application/dispatch/soap_limiter.py`, `acquire`):
   - se incrementa `SoapLimiterSaturated` solo si `permit.lane == DispatchLane.INTERACTIVE`;
   - si no, `BulkSoapLimiterSaturated`, con constante en el módulo y sin alarma;
   - la alarma existente no cambia de nombre ni de umbral.
4. **FeedWriteConflict:**
   - `DynamoStateStore.transact` emite `FeedWrite` cuando confirma una transacción con alguna operación `FEED#`;
   - la alarma pasa a `IF((FILL(conflicts, 0) >= 10) AND (FILL(conflicts, 0) > 0.1 * FILL(writes, 0)), 1, 0)`, con 5 minutos, 3 periodos y `notBreaching`;
   - se retira `FeedWriteConflict` de `STATE_ALARMS`.
5. **Pruebas:**
   - ampliar `test_bulk_pressure_uses_fiscal_progress_and_queue_pressure` para que exija la condición de vaciado en la cláusula de profundidad;
   - `test_bulk_backlog_alarm_tracks_depth_level`;
   - `test_bulk_saturation_does_not_raise_the_interactive_alarm`, parametrizada por carril;
   - `test_feed_writes_are_counted_only_after_commit`;
   - `test_feed_conflict_alarm_uses_conflicts_per_write`.
6. **Mutaciones**, todas detectadas y con control positivo:
   - quitar la condición de vaciado;
   - quitar `BulkBacklog`;
   - contar la saturación masiva como interactiva;
   - contar `FeedWrite` antes de confirmar;
   - volver al umbral absoluto 1.
7. **Síntesis esperada** frente a `3fd0a03`, solo en las tres Stage 2:
   - alarmas BulkPressure y FeedWriteConflict modificadas;
   - BulkBacklog nueva;
   - código de las funciones.

   Sin cambios de IAM ni bajas.

**PR B · `fix/issue-115-bootstrap-restore-policy`** (Refs #115): §9. Requiere mi revisión.

**Orden de despliegue:**
1. Recuperación sobre `4f88466` (§11).
2. Mi dictamen de cierre.
3. IAM de PR B en dev.
4. Segundo despliegue de dev desde el merge de PR A, que incluye `3fd0a03`. Diff esperado, solo en Stage 2 de dev:
   - AdmissionSweepFailure, AdmissionSweepErrors y BulkBacklog nuevas;
   - BulkPressure y FeedWriteConflict modificadas;
   - código de las funciones.

   Nada en Foundation, OIDC ni simuladores.
5. Alarmas en OK.
6. Escalera.

## 11. Procedimiento de recuperación

**Ventanas atendidas de hasta 6 horas**, dentro de la vigencia de la sesión SSO. Al final de cada ventana sin terminar se hace una pausa planificada de `issue-bulk` y `ReconcileDue`. La pausa es reversible y no toca datos; la siguiente ventana empieza con credenciales renovadas. Código desplegado: `4f88466`, sin cambios.

**T−15 min, solo lectura:**
1. Fotografía igual a la de #186: mappings, regla, 12 colas, lote, series, feed e intenciones PUBLISHED.
2. Diagnóstico de cabezas. Para cada serie, el documento en `nextToDispatch`:
   - estado;
   - fase y lease del intento;
   - huella y estado de su intención.

   Comparar con la huella `35f6ff5ac0fa` de `issue-bulk-dlq`.
3. Diagnóstico del SUBMITTING (§5).

**T0:**
1. Si la intención de `issue-bulk-dlq` sigue viva y corresponde a una cabeza, moverla a `issue-bulk` con un move task de 1 mensaje.
2. Habilitar `issue-bulk` con concurrencia 2.
3. `ReconcileDue` según §6.

**Muestreo cada 5 minutos:**
- profundidad visible, en vuelo y retrasada de `issue-bulk`;
- `sent`, `deleted` y `received`;
- `BulkFiscalProgress`;
- autorizaciones;
- cursor, versión y en vuelo de cada serie;
- `lastSeq`;
- DLQ;
- Errors y Throttles de `issue-bulk` y del reconciliador;
- `IntentConsumerFailure`, `ReconcileRecordFailure`, `FeedWriteConflict`, `UNCERTAIN` y `ReconcileOverdue`;
- estado de cada alarma;
- cada cláusula de BulkPressure por separado, con `GetMetricData` y las mismas expresiones.

**Comprobación de integridad cada 60 minutos y al final:**
- filas frente a documentos;
- recepciones por clave;
- secuenciales.

**Detención inmediata** (pausar `issue-bulk` y `ReconcileDue`):
1. **Amplificación:** cláusula de amplificación de BulkPressure verdadera 15 minutos, o `sent > 1,5 × deleted` 15 minutos pasados los primeros 30.
2. **Estancamiento:** cláusula de estancamiento verdadera 15 minutos, o `BulkFiscalProgress = 0` en 10 minutos con filas ORDER_HOLD pendientes.
3. **Vaciado insuficiente:** con `depth > 1.000`, `deleted − sent < 1.000` en dos periodos seguidos de 5 minutos, pasados los primeros 10.
4. **Cláusula de profundidad prolongada:**
   - profundidad visible ≥ 20.000 a los 60 minutos de T0;
   - BulkPressure sin volver a OK a los 90 minutos de T0;
   - BulkPressure en ALARM más de 15 minutos después de haber vuelto a OK.
5. **Serie inmóvil:** más de 20 minutos con filas ORDER_HOLD, salvo cabeza en RECONCILING con `nextPoll` futuro y menos de 60 minutos en ese estado.
6. **Mensajes y fallos:**
   - cualquier mensaje nuevo en una DLQ;
   - `IntentConsumerFailure` de cualquier tipo;
   - `ReconcileRecordFailure > 0`;
   - Errors de `issue-bulk` ≥ 5 en 5 minutos.
7. **Integridad fiscal:**
   - más de una recepción por clave fuera de R1 y R3;
   - un secuencial o una clave nuevos;
   - una discrepancia entre fila y documento;
   - `UNCERTAIN` en otro documento distinto del SUBMITTING identificado.
8. **Feed y throttles:** FeedWriteConflict > 300 por mil eventos de feed en 15 minutos, o throttles > 1 % de las invocaciones en 15 minutos.
9. **Costo:** consumo acumulado de la tabla durante la recuperación > 3.000.000 de unidades de escritura o > 3.000.000 de lectura. Al ritmo observado sería menos de una quinta parte.

**Hitos esperados:**

| Hito | Estimación |
|---|---|
| Profundidad < 20.000 | 25–30 minutos |
| BulkPressure en OK | ≤ 60 minutos |
| Profundidad < 1.000 | ≤ 90 minutos |

Después el ritmo fiscal debe superar 6,7 recepciones por minuto. Si se queda por debajo durante 60 minutos con la cola < 1.000, no hay detención, pero se registra para A1.

**Al vaciar:** `issue-bulk-dlq` y DLQ del reconciliador según §7 y las condiciones de 4d.

**Criterios de éxito.** Todos los de 4d, más los siguientes:
- `closedAt` y `countsAreFinal`;
- 10.000 filas terminales con conteo por estado y códigos del SRI agregados;
- una recepción por clave;
- cada serie con sus 2.500 números, sin hueco, sin congelar, sin documento en vuelo y con `nextToDispatch` en el siguiente al último;
- feed contiguo desde 21.719, sin eventos ORDER_HOLD duplicados;
- ninguna intención del lote en PENDING, CLAIMED o PUBLISHED;
- las 12 colas a cero en tres lecturas separadas 5 minutos;
- todas las alarmas en OK;
- reconciliador sin throttles ni `AsyncEventsDropped` durante 30 minutos;
- `GetObjectRetention` del anchor y la decisión ≥ `closedAt + 90 días`, con las mismas versiones;
- primera ejecución del barrido: invocaciones, `Errors` = 0, duración y número de objetos de más de 96 días;
- costo con el modelo de H7.

## 12. Autorizaciones que necesita Francisco

Cada una explícita, en el chat de Codex:
1. «Autorizo la ventana excepcional de recuperación de dev con las condiciones de la segunda revisión de stage-4-dev-recovery.md». Incluye:
   - mover 1 mensaje de `issue-bulk-dlq`;
   - la nueva regla de `ReconcileDue`;
   - las pausas planificadas entre ventanas.
2. «Autorizo eliminar uno por uno los 30 mensajes de reconciler-dlq tras la pasada completa de las 32 posiciones».
3. «Autorizo publicar la política de bootstrap generada y eliminar la política en línea del rol de ejecución de dev», tras fusionar el PR B y aprobar mi revisión.
4. La sesión SSO renovada antes de cada ventana.

Bajo la autonomía vigente:
- el segundo despliegue y la escalera los ejecuta Codex tras mis dictámenes;
- P-15 sigue requiriendo ventana exclusiva y autorización expresa.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H-R1 | Mayor (propio de la revisión) | `docs/reviews/block-4d.md`, «Detención inmediata» | «BulkPressure en ALARM más de 15 minutos» es incompatible con una cola inicial de más de 20.000 mensajes en cualquier vaciado sano. | Sustituirlo en este incidente por §11. Para la escalera, la condición vuelve a aplicarse sobre la semántica corregida de H-R2. | Evidencia de la ventana: cláusulas por separado. |
| H-R2 | Mayor | `infra/stage2_queues.py`, `_monitor_bulk` | La cláusula de profundidad no distingue acumulación de vaciado. | PR A, puntos 1 y 2. | Pruebas y mutaciones de PR A. |
| H-R3 | Menor | `src/invoicing/application/dispatch/soap_limiter.py`, `acquire` | La saturación masiva esperada levanta la alarma pensada para el carril interactivo. | PR A, punto 3. | `test_bulk_saturation_does_not_raise_the_interactive_alarm`. |
| H-R4 | Menor | `infra/stage2_alarms.py`, `STATE_ALARMS` | FeedWriteConflict con umbral absoluto 1, frente a la medida por mil de O1. | PR A, punto 4. | `test_feed_conflict_alarm_uses_conflicts_per_write`. |
| H-R5 | Mayor | `infra/bootstrap_policy.py`, `execution_policy` | Permiso IAM añadido a mano en dev, ausente del generador. Producción fallaría igual. | PR B (§9). | `test_execution_policy_covers_foundation_managed_policies`. |

## Bloqueos que se mantienen

- No hay segundo despliegue hasta mi dictamen de cierre de la recuperación y la revisión de PR A.
- No hay escalera ni P-15 hasta el segundo despliegue validado con todas las alarmas en OK.
- #115, #83, #148 y #124 siguen abiertos.

---

# Tercera revisión · Ventana excepcional, serie 2 inmóvil, #188 y #189

**Evidencia revisada:** [stage-4-dev-evidence.md · Ventana excepcional de drenaje](../reports/stage-4-dev-evidence.md#ventana-excepcional-de-drenaje) (`ebc76b6`, #190)
**SHA desplegado en dev:** `4f88466`, sin cambios

| Objeto | Dictamen |
|---|---|
| Recuperación | **No aprobada, incompleta.** Avance válido. Una ventana más con el procedimiento corregido de esta revisión. |
| #188 (`a8ca078`) | **Cambios menores** (F-A1) |
| #189 (`02e0bb8`) | **Aprobado** |

## Verificación

**Recuperación, cuadres de la evidencia:**
- **Cola masiva:** de 34.252 a 0 visibles en 20 minutos.
- **Ritmo de vaciado:** eliminados frente a enviados de 7.406/76, 9.695/79, 8.362/120 y 9.089/65 por periodo de 5 minutos. No hay amplificación.
- **Errores:** sin Errors y sin nuevos `IntentConsumerFailure`, `ReconcileRecordFailure`, `UNCERTAIN` ni `ReconcileOverdue`.
- **Recepciones:** 471 recepciones únicas, que incluyen las 470 autorizaciones.
- **Integridad:** posiciones y estados de las 10.000 filas iguales a sus documentos.
- **Feed:** contiguo de 21.719 a 22.819 (1.101 eventos) y cuatro ORDER_HOLD distintos.
- **SUBMITTING original:** se recuperó por la ruta prevista (resultado en el diario, una recepción, misma clave y mismo secuencial).
- **Mensaje de `issue-bulk-dlq`:** pertenece a una intención DONE que no era cabeza; no movido, correctamente.
- **FeedWriteConflict:** 10/378 y 12/478 en 15 minutos, unos 25 por mil.
- **Throttles:** menos del 1 %.

**#188, verificado en un worktree aislado:**
- Ruff limpio, formato de 850 archivos y mypy estricto sin errores en 684 archivos.
- 1.285 aprobadas y 37 excluidas.
- **Síntesis frente a `851e8aa`**, solo en las tres Stage 2:
  - `BulkBacklog` nueva;
  - `BulkPressure` y `FeedWriteConflict` modificadas, con el mismo identificador lógico y actualización en sitio;
  - `Code` de 17 funciones.
- Sin IAM ni bajas.

**#189, verificado en un worktree aislado:** ruff, formato y mypy iguales a #188. 1.283 aprobadas y 37 excluidas.

**Mutaciones**, reproducidas por mí con copia limpia, `PYTHONPATH` a la copia, origen comprobado y controles de 1.285 y 1.283:

| Caso | Mutación | Resultado |
|---|---|---|
| A1 | BulkPressure sin condición de vaciado | Detectada (`test_bulk_pressure_uses_fiscal_progress_and_queue_pressure`) |
| A2 | Sin BulkBacklog | Detectada (`test_bulk_backlog_alarm_tracks_depth_level`) |
| A3 | Saturación masiva contada como interactiva | Detectada (`…[issue-bulk-BulkSoapLimiterSaturated]`) |
| A4 | `FeedWrite` antes de confirmar | Detectada (`test_feed_writes_are_counted_only_after_commit`) |
| A5 | Umbral absoluto 1 | Detectada (`test_feed_conflict_alarm_uses_conflicts_per_write`) |
| A6 | Vaciado `< 1 ×` en lugar de `< 2 ×` | Detectada |
| **A7** | `FeedWrite` solo si **todas** las operaciones son de feed | **Sobrevive** (F-A1) |
| A8 | BulkBacklog sin acción al tópico | Detectada (`test_every_alarm_notifies_the_operations_topic`) |
| B1 | Sin el statement del inventario | Detectada (`…[dev]`) |
| B2 | Añadir `iam:AttachRolePolicy` | Detectada |
| B3 | Patrón ampliado a `<stack>-*` | Detectada (control `Other`) |
| B4 | Prod con una sola Foundation | Detectada (`…[prod]`) |

## 1. Causa de la inmovilidad del turno 94

**Hechos de la evidencia.** La cabeza de la posición 374:
- está en SUBMITTING, con el intento en WAITING_SLOT y sin lease de envío;
- tiene solicitud, ningún resultado y cero recepciones;
- su intención `ede7df5482cc` está en PUBLISHED, con `dueAt` 04:57:23.592.

`publishCount` 17 es acumulado desde el incidente original y no mide la ventana.

**Lo que dice el código:**

1. **Aplazamiento por espacio ocupado.** Si no hay espacio SOAP, `DispatchInvoice._retry` pide reintentar en 1–2 s. Después, `OutboxPublisher._defer_effect` confirma `dueAt = retry_at` y republica con ese retraso (`_publish`). Al final, `_finalize_publication` fija `dueAt = publicación + retraso + 360 s × 2^missed`. El `dueAt` de 04:57:23 indica la última publicación terminada hacia las 04:51:2x. Si fallaba la confirmación final, sería un lease de publicación hacia las 04:56:5x. En ambos casos, a partir de las 04:57:23 ningún procesamiento volvió a actualizar la intención: la cadena de republicaciones se cortó.
2. **Puntos de corte previstos.** El diseño admite que la cadena termine sin mensaje vivo. En todos estos casos la intención conserva un `dueAt`, y la republica el reconciliador (`ReconcileDue`, cada minuto, con `missedDeliveries` y retroceso):
   - acuse de un RETRY cuando otro escritor cambió la versión (`intent_batch._apply`);
   - fallo del lease de publicación después de confirmar el aplazamiento (`_publish` devuelve `False`);
   - IGNORED por revisión o generación obsoleta.
3. **ReconcileDue estaba deshabilitada.** Después de las 04:57:23 nada podía republicar esa intención. La serie quedó detenida hasta la parada.
4. **La contención no explica la parada.** Con 7 recepciones por minuto como máximo, el espacio masivo estuvo libre la mayor parte del tiempo. Una cabeza que reintenta cada 1–2 s lo habría obtenido en segundos. Además, los enviados de los últimos periodos (65 y 29) descartan un bucle de reintentos, que daría unos 150 cada 5 minutos.

**Conclusión:**
- **Causa del bloqueo prolongado (confirmada):** el procedimiento apagó la red de seguridad de la que depende la liveness del despacho.
- **Punto exacto donde se cortó la cadena (sin determinar):** requiere la traza de §3, que es solo de lectura. La serie 4 también quedó en WAITING_SLOT al final y se incluye en la traza.

## 2. ¿Son incompatibles la parada a los 20 minutos y ReconcileDue a los 60?

**Sí. Hallazgo propio, H-R6 (Mayor).**
- Con el reconciliador apagado, cualquier pérdida de publicación es permanente, así que §11.5 se dispara siempre que ocurra una.
- La premisa de §6 (aislar `issue-bulk` mientras hubiera rezago) ya no se sostenía: el rezago desapareció en 20 minutos.
- Con `ReconcileDue` activa, la cabeza se habría republicado hacia las 04:58 y la serie habría seguido.

## 3. ¿Corrección de producto o de procedimiento?

**De procedimiento: obligatoria y suficiente para la integridad y la liveness.** La pérdida ocasional de la cadena es tolerable por diseño, siempre que deje `dueAt`.

**De producto: condicional.** Depende de dos resultados.

**Traza obligatoria antes de la ventana** (solo lectura, `issue-bulk` y `outbox-publisher`, de 04:45 a 05:15 UTC):
1. Todos los `intent_processed` de `ede7df5482cc` y de las intenciones de la cabeza de la serie 4, con `result`, `ApproximateReceiveCount` y `visibilityDelayS`.
2. Por `@requestId`, sus `dispatch_deferred` (motivo y `delayMs`) e `intent_consumer_failure`.
3. La fila completa de cada intención de esas dos cabezas: estado, versión, `publishing`, `dueAt`, `resumeAt`, `missedDeliveries`, `publishCount` y revisión. También la revisión del documento.
4. Clasificar el final de la cadena en una de estas categorías:
   - (a) acuse tras cambio de versión;
   - (b) lease de publicación fallido después de confirmar el aplazamiento;
   - (c) IGNORED u obsoleta;
   - (d) mensaje publicado y nunca recibido;
   - (e) otra.

**Decisión según el resultado:**
- **Una cabeza sin ninguna intención con `dueAt`** (no recuperable por el reconciliador), o **categoría (e) no explicada:** **Bloqueante.** No hay ventana hasta una corrección de producto con su prueba de intercalación.
- **Cadena recuperable (a–d):** se continúa con el procedimiento de §4.
- **Durante la ventana:** se mide la tasa de republicaciones del reconciliador sobre intenciones INVOICE masivas, por recepción. Si supera el 5 % durante 60 minutos (disparador de A4, #174), se hace una pausa planificada al final de la ventana. Antes de la escalera se implementa A4 (token de publicación).

## 4. Condiciones de la siguiente ventana

Sustituyen a §6 y §11.5 de la segunda revisión. Lo demás de §11 sigue vigente, salvo las condiciones de profundidad 3 y 4, que ya no aplican porque no hay rezago.

**T−15, solo lectura:**
- fotografía de colas, mappings y regla;
- cabezas de las cuatro series: estado, intento, todas sus intenciones y `dueAt`;
- traza de §3 registrada y clasificada.

**T0:**
1. Habilitar primero `ReconcileDue`. La cola masiva está en 0 visibles, y las intenciones PUBLISHED son 5 INVOICE y 2 DELIVERY_AUTHORIZED, así que no hay rezago que amplificar.
2. Esperar dos pasadas sin `ReconcileRecordFailure`, sin throttles ni `AsyncEventsDropped` del reconciliador y sin mensajes nuevos en `reconciler-dlq`.
3. Habilitar `issue-bulk` con concurrencia 2.

**Vigilancia por serie** (sustituye a §11.5):
- **A los 10 minutos inmóvil, con filas ORDER_HOLD:** registrar la cabeza y sus intenciones.
- **Detención inmediata** (pausar `issue-bulk` y `ReconcileDue`) si la serie lleva 20 minutos inmóvil y además se cumple cualquiera de estas condiciones:
  - la cabeza no tiene ninguna intención INVOICE en PENDING, CLAIMED o PUBLISHED (cabeza huérfana);
  - su intención viva tiene `dueAt` vencido hace más de 5 minutos con `ReconcileDue` habilitada;
  - su `publishCount` no aumentó en los últimos 15 minutos.
- **Tope absoluto:** 45 minutos inmóvil en cualquier caso, salvo cabeza en RECONCILING con `nextPoll` futuro y menos de 60 minutos en ese estado.

**Métricas nuevas en el muestreo de 5 minutos:**
- republicaciones del reconciliador (`missedDeliveries > 0` en intenciones INVOICE masivas, o el recuento de sus logs) frente a recepciones;
- tiempo medio por serie entre recepciones;
- recepciones por minuto con la cola por debajo de 1.000.

**Rendimiento (observación O-R1):**
- En el periodo de 05:05 a 05:10, con la cola ya pequeña, se registraron 4,4 recepciones por minuto con solo dos series activas.
- La predicción de §4 de la segunda revisión (el ritmo sube al vaciarse la cola) todavía no se confirma, porque había cabezas detenidas.
- La hipótesis vigente es que el ritmo lo limita el ciclo por serie: despertar, publicación por stream, SQS, firma, registro, espacio SOAP y recepción, a unos 30 s por documento y serie, con un solo SOAP masivo por emisor.
- Si se confirma, el lote necesita del orden de 20 horas.
- No se detiene la ventana por eso. Se mide y se compara en la escalera para A1 (#171).

**Ventanas de hasta 6 horas** con pausa planificada, igual que en la segunda revisión.

**Criterios de éxito:** los de §11 de la segunda revisión, sin cambios.

## 5. #188 · Semántica de alarmas masivas

Coincide con §10:
- **BulkPressure:** la cláusula de profundidad exige que la cola no se vacíe, y hay `FILL` en enviados y eliminados.
- **BulkBacklog:** nivel `> 20.000`, 3 periodos, `notBreaching` y acción al tópico.
- **Saturación por carril:** el poller deriva el carril con `lane_for`, así que las consultas de autorización masivas también cuentan como masivas.
- **`FeedWrite`:** se emite solo después de `_commit` sin excepción.
- **Alarma de conflictos:** por proporción, con 3 periodos.
- **Reporte:** veraz.

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| F-A1 | Menor | `tests/unit/adapters/test_stage2_transport.py` (`test_feed_writes_are_counted_only_after_commit`); `src/invoicing/adapters/dynamodb/dynamo_state_store.py:90-95` | La prueba no cubre una transacción mixta. Si se exige que **todas** las operaciones sean de feed (A7), `FeedWrite` es siempre 0 en producción, porque el feed siempre viaja con la cabecera. La alarma degenera entonces en «10 conflictos absolutos». | Sin cambio de producto. Ampliar la prueba con dos casos: transacción confirmada con cabecera y `FEED#` cuenta una `FeedWrite`; transacción confirmada sin `FEED#` no cuenta ninguna. | La prueba ampliada. A7 debe quedar detectada. |

No hace falta otra revisión mía si se cumplen tres condiciones: la prueba existe, A7 se detecta con control positivo y Quality pasa.

## 6. #189 · Política de bootstrap

**Aprobado.**
- **Statement nuevo:** las diez acciones de §9 sobre `<stack Foundation>-RestoreInventoryAccess*`. Para dev cubre su Foundation; para prod, certificación y producción. Evidence queda excluida.
- **Nombres:** salen de las constantes de `deployment_names`, compartidas con `infra/app.py`.
- **Prueba:** contrasta las políticas administradas sintetizadas sin nombre, el conjunto exacto de acciones y un identificador de control.
- **Mutaciones:** B1–B4 detectadas.
- **Vínculos:** el statement no concede vinculación ni desvinculación. El `iam:*` existente sobre los roles del despliegue viene de T0.4 y queda fuera de alcance.
- **Desviación documentada correctamente.** La escritura IAM en dev se hizo sin una autorización que la nombrara. Regla para adelante: toda escritura IAM requiere una autorización que nombre el rol, la política y las acciones.
- **Orden de sustitución:** se mantiene el de §9 (después del cierre de la recuperación y con la autorización específica).

## 7. Requisitos pendientes

**Para cerrar la recuperación:**
1. Traza de §3, clasificada, sin categoría (e).
2. Ventana o ventanas con el procedimiento de §4 hasta terminar el lote.
3. Todos los criterios de éxito de §11 de la segunda revisión, incluidos:
   - `closedAt` y `countsAreFinal`;
   - series cerradas sin hueco;
   - feed contiguo;
   - las 12 colas a cero en tres lecturas;
   - las alarmas en OK;
   - la retención del anchor y la decisión ≥ `closedAt + 90 días`;
   - la primera ejecución del barrido, todavía sin observar;
   - el costo con el modelo de H7.
4. DLQ:
   - `issue-bulk-dlq`: su intención es DONE; se mueve al cierre y debe resolverse como ALREADY_DONE;
   - `reconciler-dlq`: §7 de la segunda revisión, con su autorización.
5. La tasa de republicaciones del reconciliador por recepción, registrada.

**Para validar el segundo despliegue:**
1. Mi dictamen de cierre de la recuperación.
2. #188 con F-A1 fusionado.
3. #189 fusionado y la política aplicada en dev con su autorización.
4. Despliegue desde el merge de #188. Diff solo en Stage 2 de dev:
   - AdmissionSweepFailure, AdmissionSweepErrors y BulkBacklog nuevas;
   - BulkPressure y FeedWriteConflict modificadas;
   - código de las funciones.
5. Todas las alarmas en OK.

**Para la escalera:**
- mi validación del segundo despliegue;
- A4 implementado si la tasa de republicaciones superó el 5 %.

P-15 sigue requiriendo ventana exclusiva y autorización de Francisco.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H-R6 | Mayor (propio de la revisión) | Esta revisión, segunda revisión §6 y §11.5 | La liveness del despacho depende de `ReconcileDue`, y el procedimiento la mantenía apagada mientras exigía avance de cada serie a los 20 minutos. | §4 de esta revisión: `ReconcileDue` desde T0 y nueva vigilancia por serie. | Evidencia de la siguiente ventana: ninguna cabeza con `dueAt` vencido más de 5 minutos. |
| H-R7 | Pendiente de traza | `outbox_publisher.py` `_defer_effect`/`_publish`; `intent_batch.py` `_apply` | Punto exacto donde se cortó la cadena de la cabeza 374. | §3: traza y clasificación. Categoría (e), o cabeza sin `dueAt`, abren una corrección de producto bloqueante. | Si procede, una prueba de intercalación con `FaultInjector`: dos cabezas compiten por el espacio, con copia duplicada y despertar concurrente. Sin reconciliador, cada intención PUBLISHED conserva un mensaje vivo o un `dueAt` futuro. |
| F-A1 | Menor | §5 | Transacción mixta sin probar. | §5 | §5 |
| O-R1 | Observación | Ciclo por serie | El ritmo fiscal de unas 7 recepciones por minuto no lo explica el SOAP. | Medir en la ventana y en la escalera. | Tiempo por serie entre recepciones. |

## Autorización que necesita Francisco

Una sola, para la siguiente ventana: «Autorizo la ventana de recuperación de dev con el procedimiento de la tercera revisión de stage-4-dev-recovery.md», con la sesión SSO renovada.

Las autorizaciones de `reconciler-dlq` y de IAM siguen pendientes de sus momentos, como indica la segunda revisión, §12.
