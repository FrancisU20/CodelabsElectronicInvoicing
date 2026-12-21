# Revisión · Recuperación del incidente de carga masiva en dev

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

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

---

# Cuarta revisión · Throttles del reconciliador antes de habilitar issue-bulk

**Dictamen de la recuperación:** no aprobada, incompleta. La detención del 16/12 fue correcta según el procedimiento, pero la causó una condición errónea de esta revisión (H-R8).
**Dictamen de #193:** Aprobado.
**Decisión de arquitectura:** el fan-out del reconciliador se acota a su concurrencia, con un presupuesto de ejecución (H-R9). Es un cambio de producto e infraestructura que bloquea la validación del segundo despliegue y la escalera, pero no la siguiente ventana de recuperación.
**Revisado:** dev `dbc85a5` (código desplegado en dev: `4f88466`, sin cambios en el reconciliador desde entonces) y #193 `18f3741`.

## Verificación

- **Código leído completo en `origin/dev`:**
  - [reconcile.py](../../src/invoicing/composition/reconcile.py);
  - [reconciliation_window.py](../../src/invoicing/application/reconciliation_window.py);
  - [reconcile_cursor.py](../../src/invoicing/composition/reconcile_cursor.py);
  - [due_reconciler.py](../../src/invoicing/application/due_reconciler.py);
  - [reconcile_failure.py](../../src/invoicing/application/reconcile_failure.py);
  - `query_due` de [dynamo_state_store.py](../../src/invoicing/adapters/dynamodb/dynamo_state_store.py), con `DUE_PAGE_SIZE = 25`;
  - `_wire_reconciler` de [stage2_stack.py](../../infra/stage2_stack.py);
  - [stage2_functions.py](../../infra/stage2_functions.py) y [stage2_alarms.py](../../infra/stage2_alarms.py);
  - la decisión [reconciliation_window.md](../architecture/decisions/reconciliation_window.md);
  - [test_reconciliation_window.py](../../tests/acceptance/test_reconciliation_window.py).
- **Documentación de AWS** sobre invocación asíncrona:
  - [manejo de errores y reintentos](https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-error-handling.html);
  - [configuración de edad máxima y reintentos](https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-configuring.html);
  - [métricas asíncronas](https://aws.amazon.com/blogs/compute/introducing-new-asynchronous-invocation-metrics-for-aws-lambda/).
- **#193:** solo documentación. Comprobé sus afirmaciones contra el código y los enlaces, y no tiene ARN, cuentas ni cuerpos de mensajes. No ejecuté ruff ni pytest porque no cambia código. No accedí a AWS.

## 1. Causa exacta de los throttles

**Mecanismo, con cifras que cuadran:**
1. La regla invoca el manejador una vez. El manejador emite 32 invocaciones `Event` sobre la misma función, una por shard y modo ([reconcile.py:69 y 86-96](../../src/invoicing/composition/reconcile.py)).
2. La función tiene una concurrencia reservada de 4 ([stage2_functions.py:45](../../infra/stage2_functions.py)), y el propio programador ocupa una de esas cuatro mientras emite.
3. Por construcción, al menos 28 de las 32 primeras ejecuciones reciben throttle. Lambda devuelve cada evento a su cola interna y lo reintenta con espera exponencial desde 1 s.
4. Algunos reintentos vuelven a chocar con la reserva: 28 + 12 = 40 throttles.
5. Las 33 ejecuciones (1 + 32) terminaron. Hubo 33 eventos recibidos y 33 REPORT en 2,3 s, con 0 errores y 0 eventos descartados.

**Conclusión sobre los throttles de esta ventana:**
- No perdieron trabajo. Según AWS, un throttle (429) en invocación asíncrona devuelve el evento a la cola, y solo se descarta al superar la edad máxima (aquí 300 s, `max_event_age`) o al agotar los reintentos por error de función.
- La pasada de las 06:10 fue completa.

**Sí existe incompatibilidad:** un fan-out de 32 frente a una reserva de 4 convierte la cola asíncrona interna de Lambda en la cola real del reconciliador. El diseño lo asumió sin declararlo:
- [stage2_alarms.py:110-113](../../infra/stage2_alarms.py) excluye al reconciliador de la alarma de throttles;
- su única señal es `ReconcilerAsyncEventAge > 300 s`.

**Consecuencias (H-R9):**
1. **Latencia no determinista.** La espera de los reintentos crece hasta 5 minutos. Con carga, cuando cada posición tarda segundos, las posiciones pueden saltarse minutos.
2. **Pérdida de ticks a la DLQ.** Con pasadas pesadas, los eventos superan los 300 s y caen en `reconciler-dlq`. No se pierden datos, porque el estado vive en DynamoDB y la siguiente regla lo cubre, pero la DLQ acumula ruido que tapa los fallos reales. Es la explicación más probable de los 30 mensajes que ya contiene, sin verificar.
3. **Alarma tardía.** La alarma `AsyncEventAge` está en 300 s, exactamente el punto en que el evento se descarta. Solo avisa cuando ya hay pérdida.
4. **Cobertura no observable.** Ni las métricas ni las filas `RECONCILE#` permiten saber qué posiciones corrieron en cada minuto (§5).

## 2. Alternativas

| Criterio | A · Reserva ≥ 34 | B · Repartir en el tiempo (Step Functions Express, Map con MaxConcurrency) | C · Cola SQS con consumo acotado (MaximumConcurrency) | D · Grupos acotados por la reserva con presupuesto de ejecución |
|---|---|---|---|---|
| Elimina throttles | Sí, mientras `DUE_SHARDS` no cambie | Sí | Sí | Sí: K grupos ≤ reserva − 2 |
| Componentes nuevos | Ninguno | Máquina de estados, rol y alarmas | Cola, DLQ, mapping, IAM y alarmas | Ninguno |
| Costo mensual por ambiente (lista us-east-1, estimado) | ≈ 1,2 USD, como hoy | ≈ 1,3 USD | ≈ 2,5–3 USD | ≈ 0,9 USD |
| Ráfaga contra DynamoDB y SQS | 32 en paralelo | Acotada | Acotada | Acotada a K |
| Latencia de una pasada vacía | ~1 s | ~2 s | ~1–2 s | ~1 s |
| Recuperación ante fallos | Reintento asíncrono; ruido en DLQ | Reintentos por rama | Reintento y DLQ por posición, con `maxReceiveCount` | Aislamiento por posición en el proceso; la siguiente pasada reintenta al vencer el lease |
| Lag observable | `AsyncEventAge` | Duración de la ejecución | `ApproximateAgeOfOldestMessage` | `AsyncEventAge` < 60 s y `ReconcilePositionDeferred` |
| Idempotencia | El lease de ventana | Igual | Igual; los mensajes duplicados no hacen nada | Igual |
| Riesgo en prod | Reserva 34 + 100 sin reservar: la cuota de la cuenta debe ser ≥ 149 con el resto de Stage 2 | Bajo | Bajo | Reserva 6; cuota ≥ 121 |
| Escala más allá de 32 posiciones | Hay que subir la reserva de forma lineal | Sí | Sí, sin código | Hay que subir K y la reserva |

En las cuatro, el costo es despreciable frente al resto del sistema. No es lo que decide.

**Decisión: D.**
- No añade componentes ni IAM.
- Hace explícita y comprobable por síntesis la regla «fan-out ≤ reserva − 2».
- Devuelve a los throttles del reconciliador su valor de señal: deben ser 0 y tener alarma.
- Hace observables la cobertura y el atraso por posición.
- Reutiliza `ReconciliationWindow` sin cambiar su semántica de lease, versión y checkpoint por página.

**Cuándo pasar a C:** cuando se cumpla cualquiera de estas condiciones:
- `ReconcilePositionDeferred` sostenido en la escalera;
- la capacidad necesaria supera 1.600 claves por minuto y modo;
- `DUE_SHARDS` > 32;
- se necesita reparto por cliente (§3).

**Descartadas:**
- **A**, porque acopla la reserva a una constante de código y en producción depende de la cuota.
- **B**, porque añade un servicio para lo mismo que D.

No cambia la arquitectura cerrada: el Anexo 02 solo exige consultar paginados los 16 shards. Sí cambia la decisión T4.21 («el disparador conserva los 16 shards y dos modos»), que debe actualizarse en el mismo PR.

## 3. Escala: 500 a 10 millones de documentos

La carga en régimen estable es constante: 32 posiciones por minuto, en torno a 2 millones de RRU al mes y menos de 0,5 USD. No depende del volumen.

La carga de incidente depende de cuántas claves vencen a la vez. El peor caso realista es una pausa de entrega o de consumidor con todas las intenciones del lote vencidas. Con la serialización por serie, las intenciones INVOICE vencidas se limitan a las cabezas, pero las de entrega pueden llegar al tamaño del lote.

Capacidad de barrido: 16 shards × 4 páginas × 25 = **1.600 claves por minuto y modo**, igual en A, C y D mientras cada posición termine dentro del minuto.

| Claves vencidas | Barrido | Comentario |
|---|---|---|
| 500 | < 1 min | Sin efecto |
| 1.000 | ~1 min | Sin efecto |
| 10.000 | ~7 min | Hoy produce throttles sostenidos y espera exponencial. D lo absorbe: 8 posiciones × ~4 s < 40 s |
| 100.000 | ~1 h | DynamoDB a unas 27 transacciones/s, sin presión. Un cliente grande retrasa a los demás (H-R10) |
| 1 millón | ~10 h | Cada republicación es una transacción y un envío a SQS. Sin A4 (#174) es amplificación pura. Hay que redimensionar `PAGE_BUDGET`, K o pasar a C |
| 10 millones | ~4 días | Inviable sin A4, reparto por cliente y C. El límite real lo pone el SOAP (A1, #171), no el reconciliador |

**Aislamiento por cliente:**
- Ninguna alternativa lo resuelve. El índice reparte por hash de clave y ordena por `dueAt`; la prioridad interactiva solo aplica dentro de la página.
- Es seguimiento (H-R10) y debe resolverse antes de admitir un segundo emisor con lotes ≥ 100.000 en producción.

## 4. ¿Producto, infraestructura o procedimiento?

**Las tres, con este orden:**
1. **Procedimiento, ya (H-R8, error propio).**
   - La condición «sin throttles del reconciliador» de la segunda revisión (§6 y §11) y de la tercera (§4, T0.2) contradice el diseño desplegado, que excluye esos throttles de la alarma y usa `AsyncEventAge` como señal.
   - Además, no medía lo que importa: pérdida y cobertura.
   - Se sustituye por condiciones que sí miden pérdida, atraso y cobertura (§7). No es relajar un control: lo sustituyo por otro más estricto donde importa (60 s de edad frente a la alarma de 300 s, más cobertura por minuto), y añado un techo de throttles.
2. **Producto e infraestructura, antes del segundo despliegue validado y de la escalera (H-R9).**
   - Por qué no antes de la siguiente ventana: el volumen vencido en esa ventana cabe en una página por shard (12 mensajes, 5 intenciones).
   - Además, cambiar el reconciliador a mitad de la recuperación mezclaría variables.
3. **Seguimiento (H-R10):** reparto por cliente.

## 5. ¿12 posiciones persistidas frente a 32?

**Sí, lo explica el diseño.**
- [reconciliation_window.py:56-62](../../src/invoicing/application/reconciliation_window.py) retorna sin escribir cuando no hay claves, cursor guardado ni horizonte.
- Un shard sin registros vencidos (WORK: `dueAt ≤ ahora`; WATCH: `dueAt ≤ ahora + 15 min`) nunca crea su fila.
- Al terminar una pasada, `_checkpoint` elimina el horizonte, así que una fila existente no se vuelve a escribir mientras su shard siga vacío.

**Versión 2 = exactamente una pasada de una página desde la creación de la fila:** el lease la lleva a 1 y el checkpoint a 2.

**Predicción comprobable:**
- Siete claves vencidas (5 INVOICE y 2 DELIVERY_AUTHORIZED) caen en 16 × (1 − (15/16)^7) ≈ 5,8 shards distintos.
- Como WATCH incluye a WORK, se esperan 6 WORK y 6 WATCH con los mismos números de shard.
- Esos shards deben coincidir con el `dueShard` de las claves vencidas, y cada fila debe tener `window` igual al minuto de las 06:10.

**Consecuencia:** el recuento de filas nunca acredita una pasada completa. La evidencia de cobertura pasa a ser:
- un minuto con 33 invocaciones completadas (hoy) o 1 + K (tras D), sin errores;
- cada fila existente con `window` ≥ el minuto de habilitación, sin lease ni cursor;
- cada posición ausente con su consulta al índice vacía en el momento de la lectura.

Esto aclara el paso 2 de §7 de la segunda revisión.

## 6. Solución recomendada (H-R9)

**Producto:**
1. **`src/invoicing/application/reconciliation_round.py`**, nuevo y puro.
   - Recibe K (1 ≤ K ≤ 2 × `DUE_SHARDS`; si no, `ValueError`), el grupo g, el reloj, un plazo y una función que ejecuta una posición.
   - **Posiciones:** WORK 0..15 seguidas de WATCH 0..15. El grupo g toma las de índice i con i % K == g.
   - **Orden dentro del grupo:** primero las WORK, luego las WATCH. Cada subconjunto rota su inicio con `(epoch_ms(ahora) // 60_000) % len(subconjunto)`.
   - **Plazo:** no empieza una posición si `ahora ≥ plazo`. Las posiciones no iniciadas cuentan como diferidas y se emite `ReconcilePositionDeferred` con ese número.
   - **Aislamiento:** una excepción de una posición, salvo `InjectedFault`, se registra con `report_failure("reconcile_position_failure", StateKey(f"RECONCILE#{env}", f"{MODE}#{nn}"), …)`, que ya emite `ReconcileRecordFailure`, y el grupo continúa.
   - **Resumen:** un log estructurado `reconcile_group` con grupo, visitadas, diferidas, fallidas y páginas.
2. **`ReconciliationWindow.run`** acepta `deadline: datetime | None`.
   - En `_consume`, antes de guardar el checkpoint de cada página, calcula `stop = remaining == 1 or (deadline is not None and clock.now() >= deadline)`.
   - Con `stop`, el checkpoint se escribe con `leaseUntil: 0`, sin consultar la página siguiente.
   - El cursor queda guardado y la siguiente pasada continúa sin repetir páginas.
3. **`composition/reconcile.py`.**
   - El tick programado emite K eventos `{"group": g}`. K se lee de `RECONCILE_FANOUT`.
   - Un evento de grupo construye el round con un plazo de inicio + `RECONCILE_GROUP_BUDGET` (40 s).
   - El evento antiguo `{"shard", "monitor", "cursor"}` se sigue aceptando y ejecuta su única posición, para los reintentos asíncronos en vuelo durante el despliegue.
   - El tipo del evento de grupo va en su propio archivo.
4. **`docs/architecture/decisions/reconciliation_window.md`:** actualizar la decisión con el fan-out acotado, el presupuesto y los criterios para pasar a C.

**Infraestructura:**
1. `RECONCILER_FANOUT = 4` y `RECONCILER_RESERVED = RECONCILER_FANOUT + 2` en [stage2_functions.py](../../infra/stage2_functions.py). La variable `RECONCILE_FANOUT` se añade en `_wire_reconciler`.
2. [stage2_alarms.py](../../infra/stage2_alarms.py):
   - se quita la exclusión del reconciliador en `{name}Throttled`;
   - `ReconcilerAsyncEventAge` pasa a más de 60.000 ms en 2 periodos de 1 minuto;
   - nueva alarma `ReconcilePositionDeferred` ≥ 1 en 3 periodos de 1 minuto, con la acción SNS común.
3. `max_event_age` se mantiene en 300 s. Los eventos tardíos no hacen nada gracias a la ventana.

**Pruebas** (una por comportamiento; extender las existentes cuando se pueda):

| Prueba | Escenario | Aserción |
|---|---|---|
| `test_round_groups_cover_every_position_exactly_once` (parametrizada K ∈ {1, 4, 32}) | Unión de los grupos | 32 posiciones, sin solapes y WORK antes que WATCH en cada grupo |
| `test_round_defers_positions_after_the_deadline` | Reloj falso que vence tras la tercera posición | 3 visitadas, 5 diferidas y `ReconcilePositionDeferred` = 5 |
| `test_round_rotates_so_deferred_positions_run_first_next_minute` | Dos minutos consecutivos con el mismo plazo | La primera posición diferida el minuto 1 se visita la primera en el minuto 2 |
| `test_round_isolates_a_failing_position_and_continues` | `query_due` falla en un shard | `ReconcileRecordFailure` = 1, las demás posiciones avanzan su checkpoint y la fallida queda reintentable |
| `test_window_stops_between_pages_at_the_deadline_and_releases_the_lease` (en `test_reconciliation_window.py`) | Tres páginas con plazo tras la primera | Una página visitada, cursor guardado y `leaseUntil` 0. En el minuto siguiente la pasada empieza en la segunda página sin repetir la primera |
| `test_reconciler_fanout_fits_reserved_concurrency` (patrón de `test_batch_infrastructure.py`) | Plantilla sintetizada de dev | `ReservedConcurrentExecutions` ≥ `RECONCILE_FANOUT` + 2 y `RECONCILE_FANOUT` ≤ 32 |
| `test_reconciler_throttles_and_event_age_are_alarmed` | Plantilla | Existen la alarma de throttles del reconciliador, `AsyncEventAge` con umbral 60.000 y `ReconcilePositionDeferred` |
| `test_legacy_position_event_reconciles_its_position` | Evento antiguo | Ejecuta exactamente una posición |

**Mutaciones** (copia limpia por mutación, control positivo y `PYTHONPATH` a la copia):

| # | Mutación | Debe fallar |
|---|---|---|
| M1 | El tick emite 2 × `DUE_SHARDS` eventos | Prueba de fan-out o de infraestructura |
| M2 | `i % K == g` → `i % K <= g` | Cobertura |
| M3 | Sin comprobar el plazo en el round | Diferidas |
| M4 | Sin rotación | Rotación |
| M5 | En la ventana, `leaseUntil: 0` solo si `remaining == 1` | Parada entre páginas |
| M6 | Sin aislamiento por posición | Aislamiento |
| M7 | Reserva = fan-out | Infraestructura de fan-out |
| M8 | Se restaura la exclusión del reconciliador en Throttled | Alarmas |
| M9 | `AsyncEventAge` vuelve a 300.000 | Alarmas |

**Criterios de aceptación en dev, tras el segundo despliegue y durante 60 minutos con la regla habilitada** (no se acreditan con pruebas locales):
- 1 + K invocaciones por minuto;
- Throttles = 0, `AsyncEventAge` máximo < 60 s, `AsyncEventsDropped` = 0, Errors = 0;
- `ReconcileRecordFailure` = 0 y `ReconcilePositionDeferred` = 0;
- `reconciler-dlq` sin mensajes nuevos;
- los resúmenes `reconcile_group` suman 32 posiciones visitadas por minuto.

**Antes de cualquier despliegue en prod:** leer en modo solo lectura la cuota de concurrencia de la cuenta y comprobar que es ≥ la suma de reservas de Stage 2 + 100. Con D, la suma es 21.

## 7. Procedimiento de la siguiente ventana (código desplegado `4f88466`)

Sustituye a §4 de la tercera revisión solo en lo que se refiere al reconciliador. Queda reemplazada por lo siguiente la condición «sin throttles del reconciliador» de estos puntos:
- segunda revisión, §6 (detención propia);
- segunda revisión, §11, condición 8, que sigue aplicando a `issue-bulk`;
- tercera revisión, §4 T0.2.

El criterio de éxito de §11 «reconciliador sin throttles ni `AsyncEventsDropped` durante 30 minutos» pasa a ser: 30 minutos con 33 invocaciones por minuto, `AsyncEventAge` máximo ≤ 60 s, `AsyncEventsDropped` = 0 y `reconciler-dlq` sin mensajes nuevos.

Lo demás sigue vigente: vigilancia por serie, métricas, ventanas de 6 h, el resto de criterios de éxito y el tratamiento de las DLQ.

**T−15, solo lectura:**
- La fotografía de la tercera revisión.
- **Filas `RECONCILE#`:** modo, shard, `window`, versión, lease y cursor. Comprobar la predicción de §5: el `dueShard` de las claves vencidas debe coincidir con los shards de las filas.
- **Las cinco intenciones INVOICE:**
  - su `dueAt` de las 06:22 ya venció con la regla apagada, así que en T0 se republicarán otra vez (`missedDeliveries` 2 y plazo de unos 24 minutos);
  - la cola masiva pasará de 12 a unos 17 mensajes visibles. Es lo esperado.
- **b786876aa838:** su documento ya está AUTHORIZED. Al consumirse debe quedar DONE sin llamada SOAP.

**T0:**
1. Habilitar `ReconcileDue`.
2. Exigir dos minutos completos consecutivos, después del primer tick, con:
   - 33 invocaciones (o 33 REPORT);
   - `AsyncEventAge` máximo ≤ 60.000 ms;
   - `AsyncEventsDropped` = 0, Errors = 0 y `ReconcileRecordFailure` = 0;
   - `reconciler-dlq` sin cambios (30).
3. Throttles: registrar el número por minuto. Con la reserva actual son esperables, unos 28–40 por minuto.
4. Habilitar `issue-bulk` con concurrencia 2.

**Detención del reconciliador** (pausar `issue-bulk` y `ReconcileDue`) si durante 2 minutos consecutivos ocurre cualquiera de estas condiciones:
- `AsyncEventAge` máximo > 60 s;
- menos de 33 invocaciones en un minuto completo;
- más de 96 throttles por minuto, el triple del fan-out: indica pasadas que se alargan.

Detención inmediata ante cualquier `AsyncEventsDropped`, mensaje nuevo en `reconciler-dlq`, Error o `ReconcileRecordFailure`.

**Muestreo de 5 minutos:** añadir Invocations, Throttles, `AsyncEventAge` máximo y duración máxima del reconciliador.

**Al cerrar el lote:** se acreditan las 32 posiciones según §5 antes de la autorización de `reconciler-dlq` (segunda revisión, §7).

## 8. #193 · Evidencia de la ventana del 16/12

**Aprobado.** Lo comprobado:
- Aplicó el procedimiento vigente al pie de la letra: habilitó primero ReconcileDue, nunca habilitó `issue-bulk` y se detuvo ante throttles en el primer control.
- **Afirmaciones verificadas contra el código:**
  - el fan-out de 2 × 16 ([reconcile.py](../../src/invoicing/composition/reconcile.py));
  - la reserva de 4;
  - el retorno sin persistir de las posiciones vacías.
- **Coherencia de las cifras:**
  - `dueAt` 06:22:43,7 = 06:10:43,7 + 360 s × 2¹, con `missedDeliveries` 1;
  - la cola pasa de 7 a 12 con 5 republicaciones;
  - las dos DELIVERY_AUTHORIZED terminan en DONE con su consumidor activo.
- **Prudencia de las conclusiones:**
  - no da por pasadas completas las 12 filas;
  - no confunde throttles con pérdida;
  - declara indeterminadas la tasa A4 y el tiempo por serie;
  - no acredita ningún criterio de cierre.
- **Datos sensibles:** solo huellas truncadas.
- El enlace a §4 de la tercera revisión resuelve.

## 9. Estado de H-R7

**H-R7 se cierra sin corrección de producto:**
- #192 clasificó el final de ambas cadenas como (d), con `dueAt` presente. Según §3 de la tercera revisión, eso no bloquea.
- La ventana del 16/12 demostró la recuperación prevista: el reconciliador republicó las cuatro cabezas en su primer tick.
- No revisé #192 línea a línea. Tomo su clasificación tal como está registrada.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H-R8 | Mayor (propio de la revisión) | Segunda revisión §6, §11 (condición 8 y criterio de éxito); tercera revisión §4 T0.2 | Exigía cero throttles a un reconciliador cuyo diseño los asume (fan-out 32, reserva 4, exclusión en [stage2_alarms.py:110-113](../../infra/stage2_alarms.py)), sin medir pérdida ni cobertura. | §7 de esta revisión. | Siguiente ventana: dos minutos con 33 invocaciones, `AsyncEventAge` ≤ 60 s y DLQ sin cambios. |
| H-R9 | Mayor | [reconcile.py:69 y 86-96](../../src/invoicing/composition/reconcile.py); [stage2_functions.py:45](../../infra/stage2_functions.py); [stage2_alarms.py:110-125](../../infra/stage2_alarms.py) | Fan-out 32 > reserva 4: la cola asíncrona actúa como cola implícita. Latencia no determinista, ticks a la DLQ con carga, alarma de edad en el mismo punto del descarte y cobertura no observable. | §6. Bloquea la validación del segundo despliegue y la escalera, no la ventana. | Las ocho pruebas de §6, las mutaciones M1–M9 detectadas y los criterios de aceptación en dev. |
| H-R10 | Seguimiento | `due_index.py`, `due_reconciler.py` | Sin reparto por cliente en el índice de vencimientos: un emisor con un gran volumen vencido retrasa a los demás. | Issue propio vinculado a #174. Requisito antes de un segundo emisor con lotes ≥ 100.000 en prod. | Escenario de escalera con dos emisores y uno con 10.000 vencidos: el otro conserva un atraso < 2 min. |
| O-R2 | Observación | Evidencia de #193 | Las cinco intenciones volvieron a vencer a las 06:22 con la regla apagada. | Esperado; ver §7 T−15. | `missedDeliveries` 2 tras T0. |

## Autorización que necesita Francisco

Para la siguiente ventana: «Autorizo la ventana de recuperación de dev con el procedimiento de la cuarta revisión de stage-4-dev-recovery.md», con la sesión SSO renovada.

El PR de H-R9 no necesita autorización para implementarse ni para fusionarse a dev. Su despliegue va en el segundo despliegue, después del cierre de la recuperación y del dictamen de Claude. Las autorizaciones de `reconciler-dlq` y de IAM siguen como en la segunda revisión, §12.

# Quinta revisión · F-1 a F-3 y parada del consumidor masivo

**Commits revisados:** F-1 a F-3 en `102122b`, fusionado como `3c495c5`. Evidencia en el PR #200, `4f919c6`. Código desplegado: `4f88466`.

| Objeto | Dictamen |
|---|---|
| F-1 a F-3 (#199) | **Aprobado.** H-R9 queda aprobado sin hallazgos abiertos |
| PR #200 | **Aprobado** como evidencia. Se puede fusionar |
| Recuperación del lote | **No aprobada. Cierre pendiente** |
| Otra ventana sobre `4f88466` | **No autorizada.** Repetiría la parada (§3) |
| Política IAM, escalera y P-15 | **No autorizadas** |

**Causa principal propuesta:** Lambda corta las cadenas de autopublicación del despachador al llegar a unas 16 invocaciones, por su detección de bucles recursivos. La infraestructura lo permite en el reconciliador, el importador y el barrido, pero no en los tres consumidores que también se republican a sí mismos. La evidencia registrada coincide en tres cadenas independientes. Falta una lectura de solo métrica para confirmarlo (§5, L1).

## Verificación

| Control sobre `3c495c5` | Resultado |
|---|---|
| `ruff check` y `ruff format --check` | Sin hallazgos. 856 archivos conformes |
| `mypy --strict src infra simulators tests` | Sin errores en 687 archivos |
| `pytest -m "not integration"` | 1.300 aprobadas, 37 excluidas |
| Síntesis `2446ff8` → `3c495c5` | Solo código en 17 funciones de cada Stage 2. Las otras siete plantillas son idénticas |
| Síntesis `4f88466` → `3c495c5` | Solo Stage 2. Detalle en §7 |

Sin acceso a AWS. Ninguna prueba local demuestra capacidad en AWS.

## 1. F-1 a F-3

Mutaciones reproducidas sobre copias limpias de `git archive`, con `PYTHONPATH` local, origen de importación verificado y control positivo (9 de 9):

| Mutación | Pruebas que fallan |
|---|---:|
| F-1, WORK con el plazo completo | 3 |
| X1, WATCH sin rotación | 1 |
| X12, `deadline=None` desde el grupo | 2 |
| Propia: WATCH con el corte de WORK | 2 |
| Propia: filtro de inicio sin el límite del modo | 2 |

- **F-1:** WORK deja de iniciar posiciones y páginas a los 30 s y WATCH a los 40 s. El cambio de `takewhile` a un filtro es necesario: cuando vence WORK hay que seguir hasta WATCH.
- **F-2 y F-3:** cubiertas por las pruebas pedidas.
- **Límite aceptado:** una página de WORK en curso puede consumir parte de la reserva. El ADR lo declara.

## 2. PR #200

Las cifras son coherentes entre sí:
- 480 + 9.517 + 3 = 10.000.
- De 21.719 a 22.878 hay 1.160 posiciones de feed.
- 165 invocaciones en 5 minutos son 33 por minuto.
- 10 recepciones nuevas (471 → 481) y 10 autorizaciones nuevas (470 → 480). La diferencia de una es el turno 96, que sustituye a la que ya había al empezar.

La detención fue correcta. El informe no atribuye la DLQ al limitador, y hace bien. El reconciliador cumplió el criterio de la cuarta revisión §7: sus 43 throttles fueron benignos, sin descartes ni errores.

## 3. Por qué deja de avanzar el consumidor masivo

### 3.1 Cómo se confirma un diferimiento

| Caso | Qué pasa con el mensaje | Recepciones |
|---|---|---|
| Sin cupo (`slot`), `register`, `not_before` | `_defer_effect` cambia la versión y publica un **mensaje nuevo** con retraso. El original se confirma | El nuevo empieza en 1 |
| La transacción del efecto choca con otra escritura | La intención no cambia. El mensaje **no** se confirma y vuelve a los 360 s | Suma 1 |
| `PUBLICATION_PENDING` | No se confirma. 1–2 s en la primera recepción y 360 s en las siguientes | Suma 1 |
| Lambda corta la cadena recursiva | La función no se ejecuta. El mensaje vuelve a la cola | Suma 1 |

**Respuesta directa:** un diferimiento legítimo del limitador **no** agota `maxReceiveCount=5` por sí mismo ([intent_batch.py:119-123](../../src/invoicing/composition/intent_batch.py), [outbox_publisher.py](../../src/invoicing/application/outbox/outbox_publisher.py), `_defer_effect`). La traza del turno 94 lo confirma: 16 diferimientos, 16 mensajes distintos y todos con `ApproximateReceiveCount=1`. Lo que sí agota recepciones es el corte de Lambda que esos diferimientos provocan.

### 3.2 El corte por recursión (H-R11)

**Qué documenta AWS** ([detección de bucles recursivos](https://docs.aws.amazon.com/lambda/latest/dg/invocation-recursion.html)):
- Lambda sigue la cadena Lambda → SQS → Lambda con la cabecera de X-Ray, aunque el trazado activo esté apagado.
- Tras unas 16 invocaciones de la misma cadena, bloquea la siguiente.
- En SQS, cada bloqueo incrementa el contador de recepciones. Sigue bloqueando hasta superar `maxReceiveCount`, y entonces SQS lleva el mensaje a la DLQ.
- Emite `RecursiveInvocationsDropped`. La función no se ejecuta, así que no hay log de aplicación.
- DynamoDB corta el rastreo: un documento que avanza a través del stream empieza una cadena nueva.

**Qué hay en el código:**
- [stage2_functions.py:123-125](../../infra/stage2_functions.py) fija `RecursiveLoop.ALLOW` solo para `reconciler`, `batch-importer` y `admission-sweeper`.
- En la plantilla de `4f88466`, `issue-bulk`, `issue-interactive` y `authorization-poller` no llevan la propiedad. Rige el valor por defecto, que corta.
- Los tres se republican a sí mismos por diseño. La arquitectura §8 pide que «el mismo intento espera 1–2 s con jitter».

**Qué muestra la evidencia:**

| Cadena | Publicaciones | Diferimientos | Después |
|---|---:|---:|---|
| Turno 94, ventana de las 04:50 | 17 | 16 por `slot`, en 44 s | Ninguna ejecución más, ni siquiera tras vencer `dueAt` |
| Turno 154, esta ventana | 17 | 16 | `WAITING_SLOT`, sin recepción |
| Turno 127, esta ventana | 17 | 16 | `WAITING_SLOT`, sin recepción |

Los 34 diferimientos por `slot` de esta ventana son 16 + 16 + 2. Tres cadenas independientes paradas en el mismo número no encajan con una espera aleatoria de cupo. El silencio entre las 14:40:19 y las 14:45:34, sin errores ni throttles y con ocho mensajes en vuelo, encaja con invocaciones bloqueadas y no con ejecuciones fallidas.

### 3.3 Qué dispara los 16 diferimientos: el turno 96 (H-R12)

Reproducido en local con los fakes del repositorio. Un conflicto en la transacción posterior al SOAP deja exactamente el estado observado:

| Dato | Evidencia | Reproducción |
|---|---|---|
| Documento / fase | SUBMITTING / SENDING | Igual |
| Solicitud y resultado | Archivados | Igual |
| Intención | PUBLISHED, `publishCount` 1 | Igual |
| Recepciones | 1 | 1 |
| Espacio del emisor | No leído | Retenido hasta que vence el lease de 90 s |
| Segunda entrega | Pendiente | Completa, libera el espacio y **no reenvía** |

Encadenado con §3.2:
1. El SOAP termina y el resultado se archiva. La transacción choca, probablemente en la cabecera del feed (se registraron tres `FeedWriteConflict`).
2. El espacio se libera solo después de confirmar, así que queda retenido hasta 90 s. El carril masivo tiene **un** espacio por emisor.
3. Las demás series esperan cupo cada 2–3 s. Agotan sus 16 invocaciones en unos 44 s, antes de que venza el lease.
4. Lambda corta esas cadenas. El turno 96 espera 360 s. El lote entero queda quieto.

**Un solo conflicto del feed detiene a las cuatro series.** El turno 153 tenía la misma firma en la ventana anterior: SENDING, con resultado, una recepción y `publishCount` 1.

### 3.4 Los tres mensajes de la DLQ

- Desde las 14:38:41 hasta las 14:46:47, un mensaje que espera 360 s entre recepciones llega como mucho a tres. No puede superar cinco.
- Por tanto, los tres mensajes **ya traían recepciones** de ventanas anteriores. La cola tenía 12 mensajes heredados. Es una deducción, válida si la espera entre bloqueos es la visibilidad de 360 s, dato que AWS no documenta. L5 la comprueba.
- No hay indicio de pérdida fiscal: la intención en DynamoDB es la fuente de verdad, y el mensaje es solo un aviso.
- **Los cuatro o cinco mensajes que siguen en `issue-bulk` pueden acabar igual** en la próxima ventana.

### 3.5 ¿Basta con el reconciliador?

**Protege la corrección, pero no garantiza el avance.**
- **Corrección:** las intenciones conservan `dueAt`, el resultado archivado impide reenviar y no hay duplicados.
- **Avance:** cada republicación empieza otra cadena, pero concede solo unas 16 invocaciones más, unos 40 s. Además, una cadena cortada cuenta como entrega omitida, así que el plazo crece a 12, 24 y 48 minutos. Con la regla apagada, como en la ventana de las 04:50, no hay rescate.

### 3.6 Hechos e hipótesis

| Afirmación | Estado |
|---|---|
| Un diferimiento se confirma y publica un mensaje nuevo | Hecho (código y traza del turno 94) |
| Los tres consumidores no declaran `RecursiveLoop` | Hecho (plantilla sintetizada) |
| Tres cadenas terminan tras 16 diferimientos | Hecho para el turno 94. Derivado de `publishCount` 17 para 154 y 127 |
| Un conflicto tras el SOAP produce el estado del turno 96 | Hecho en local |
| Lambda cortó esas cadenas | **Hipótesis principal.** L1 y L2 la confirman o la refutan |
| El turno 96 chocó en el feed | Hipótesis. L3 |
| Los tres mensajes de la DLQ son anteriores a la ventana | Hipótesis. L5 |
| La caída de rendimiento del incidente original tiene la misma causa | **No afirmado.** En la ventana de las 03:58 las recepciones coincidieron con las invocaciones (8.739), lo que no apunta a bloqueos en ese tramo |

## 4. Corrección de mis revisiones anteriores

- **H-R7 se reabre como H-R11.** En la cuarta revisión §9 lo cerré sin corrección de producto. La traza de #192 ya contenía los 16 diferimientos exactos seguidos de silencio, y no lo reconocí. Atribuí la recuperación a la regla, que solo reinicia la cadena.
- **H-R13.** La cuarta revisión exigía parar ante cualquier mensaje nuevo en la DLQ sin prever que 12 mensajes heredados ya llegaban con recepciones consumidas. La parada estaba garantizada.

## 5. Lecturas necesarias

Solo lectura. **Nunca usar `ReceiveMessage` sobre `issue-bulk`:** cada lectura suma una recepción y puede enviar el mensaje a la DLQ.

| # | Lectura | Qué decide |
|---|---|---|
| L1 | `RecursiveInvocationsDropped` (`AWS/Lambda`, suma, 60 s) de `issue-bulk`, `issue-interactive` y `authorization-poller`, desde el 15/12 a las 16:30 UTC | **Confirma H-R11** si `issue-bulk` tiene muestras hacia las 04:51 y las 14:40 |
| L2 | `GetFunctionRecursionConfig` de las seis funciones | Esperado: `Terminate` en las tres y `Allow` en las otras |
| L3 | Turno 96: hora de `result.json`, `sendLeaseUntil`, `intent_processed` de e43939fc9f44 y hora de los tres `FeedWriteConflict` | Esperado: RETRY sin `dispatch_deferred`, con el conflicto en el mismo segundo |
| L4 | `intent_processed` y `dispatch_deferred` de 69968f5ee564 y eac2d31745d3 | Esperado: 16 por cadena, recepción 1, ninguno posterior a las 14:40:19 |
| L5 | `issue-bulk-dlq`: `SentTimestamp`, `ApproximateReceiveCount`, presencia de `Lineage` en `AWSTraceHeader` y huella de la intención. Visibilidad de 60 s, sin borrar | Esperado: los tres nuevos enviados antes de las 14:38:41 |
| L6 | Estado de cada intención hallada en L5 | DONE, o PUBLISHED con `dueAt` |

**Regla de decisión:**
- **L1 con muestras:** H-R11 confirmado. Sigue §7.
- **L1 sin muestras:** H-R11 refutado. No se despliega ni se abre ventana, y el resultado vuelve a revisión. H-R12 sigue siendo válido.

No registrar cuerpos, ARN, cuentas ni cabeceras completas.

## 6. Correcciones antes de otra ventana

Un solo PR contra `dev`, con revisión de Claude. Comprobé ambos cambios juntos en una copia temporal: las 1.300 pruebas existentes y la reproducción del turno 96 pasan. La síntesis frente a `3c495c5` solo añade `RecursiveLoop` a las tres funciones en cada Stage 2, además de código, sin cambios de IAM.

**H-R11 · [infra/stage2_functions.py](../../infra/stage2_functions.py)**
- Constante `SELF_REDRIVING` con `reconciler`, `BATCH_IMPORTER`, `ADMISSION_SWEEPER`, `issue-interactive`, `issue-bulk` y `authorization-poller`. `recursive_loop` es `ALLOW` si el componente está en ella.
- **Por qué es seguro permitirlo:** el ciclo es el diseño. Está acotado por el retraso de 1–2 s, la concurrencia reservada (4, 2 y 4) y una intención por documento.
- **Alternativas descartadas:**
  - esperar con cambio de visibilidad: gasta recepciones y llena la DLQ;
  - dejar la espera al reconciliador: pasa de 2 s a minutos e incumple §8;
  - cambiar la configuración a mano en dev: deja deriva y no corrige H-R12.

**H-R12 · [intent_batch.py:57](../../src/invoicing/composition/intent_batch.py)**
- La condición pasa de `outcome == PUBLICATION_PENDING and receive_count == 1` a `not acknowledged and receive_count == 1`.
- Un choque vuelve en 1–2 s en vez de 360. El resultado archivado se aplica, el espacio se libera y no se reenvía.
- Desde la segunda recepción rigen los 360 s, así que un fallo permanente sigue llegando a la DLQ tras cinco recepciones.
- Sin permisos nuevos: los consumidores ya tienen `ChangeMessageVisibility`.

**Pruebas:**

| Prueba | Qué exige |
|---|---|
| `test_only_self_redriving_functions_allow_recursive_loops` (`test_stage2.py`) | El conjunto de funciones con `Allow` es exactamente el de seis. En dev y en producción |
| `test_consume_shortens_visibility_of_a_first_unpersisted_retry` (`test_intent_batch.py`) | RETRY sin cambio de versión: `postpone` de 1 o 2 s en la recepción 1 y ninguno en la 2. RETRY con cambio de versión en la recepción 1: ningún `postpone` |
| `test_feed_conflict_after_reception_resumes_without_resending` (`test_soap_dispatch.py`) | Conflicto armado dentro de `receive`. Tras la primera entrega: SUBMITTING, SENDING, resultado presente, espacio retenido y `postpone` llamado. Reloj +2 s y segunda entrega: SRI_RECEIVED, intención DONE, una recepción y ambos espacios sin `holder` |

**Mutaciones, todas detectadas y con control positivo:**
- quitar de la constante cada uno de los tres consumidores (tres mutaciones);
- añadir `delivery-worker` a la constante;
- volver a la condición de `PUBLICATION_PENDING`;
- quitar `receive_count == 1`;
- posponer también cuando el mensaje se confirma.

**Documentación:** ADR en `docs/architecture/decisions/` sobre la autopublicación de consumidores: por qué se permite el ciclo, qué lo acota y que todo consumidor nuevo que se republique debe entrar en la constante. Trazabilidad de §7.3 y §8.

Ninguna prueba local emula el corte de Lambda. H-R11 solo se acredita en dev, con L1 antes y después.

## 7. Orden seguro

**Cambio respecto a mis revisiones anteriores:** adelanto el segundo despliegue al cierre del lote. Antes exigía cerrar sobre `4f88466`. Ese código no puede drenar de forma sostenida, así que mantener el orden bloquea ambas cosas. La política IAM se queda después del cierre: el diff no toca Foundation ni IAM, y conviene no cambiar el rol de despliegue durante la recuperación.

| Paso | Qué | Condición para pasar |
|---|---|---|
| 1 | Lecturas L1 a L6 | H-R11 confirmado |
| 2 | PR de H-R11 y H-R12 | Quality y dictamen aprobado de Claude |
| 3 | Segundo despliegue, solo Stage 2 de dev, con `issue-bulk` y `ReconcileDue` deshabilitados | Frase de Francisco y diff esperado |
| 4 | Ventanas de recuperación (abajo) | Criterios de §11 de la segunda revisión |
| 5 | Dictamen de cierre de Claude | Evidencia «Cierre del lote» completa |
| 6 | `reconciler-dlq` e `issue-bulk-dlq` | Su frase. Nunca `PurgeQueue` |
| 7 | Política IAM generada y retirada de la política en línea | Su frase, tras el paso 5 |
| 8 | Escalera y después P-15 | Revisión aparte |

**Diff esperado del paso 3, de `4f88466` al SHA aprobado:**
- **Nuevas:** AdmissionSweepErrors, AdmissionSweepFailure, BulkBacklog, ReconcilePositionDeferred y throttles del reconciliador.
- **Modificadas:** BulkPressure, FeedWriteConflict y ReconcilerAsyncEventAge.
- **Reconciliador:** código, reserva de 4 a 6 y `RECONCILE_FANOUT` 4.
- **Tres consumidores:** código y `RecursiveLoop`.
- **Resto de funciones:** solo código.
- Sin bajas, sin IAM y sin cambios en Foundation, OIDC ni simuladores. Cualquier otra diferencia detiene el despliegue.

**Después de desplegar, antes de habilitar nada:**
- mapping y regla siguen deshabilitados, con el mismo UUID;
- `GetFunctionRecursionConfig` devuelve `Allow` en las seis funciones;
- reserva y variable del reconciliador correctas.

**Reversión:** deshabilitar la regla y el mapping, esperar 5 minutos (edad máxima de los eventos) y volver a `4f88466`. No hay cambios de esquema.

**Procedimiento de la ventana:**
1. **T−15:** fotografía habitual. Anotar `issue-bulk-dlq` (D, hoy 4) y los mensajes de `issue-bulk` visibles y en vuelo (N, hoy unos 5).
2. **T0:** habilitar `ReconcileDue`. Desde el segundo tick, dos minutos seguidos con 5 invocaciones, 32 posiciones visitadas, 0 diferidas, throttles, errores y descartes, y edad ≤ 60 s.
3. Habilitar `issue-bulk` con concurrencia 2.
4. **Antes de 20 minutos:** el turno 96 pasa a AUTHORIZED **sin** segunda recepción, y las cuatro series avanzan.
5. `RecursiveInvocationsDropped` de los tres consumidores sin muestras durante toda la ventana. Una muestra detiene la ventana.
6. La aceptación de 60 minutos de H-R9 se mide en esta misma ventana.

**Detención.** Sigue la segunda revisión §11, con dos sustituciones:
- **DLQ masiva:** detención inmediata si el mensaje nuevo tiene `SentTimestamp` posterior a la habilitación de `issue-bulk`, o si la DLQ supera D + N. Un mensaje heredado se registra y no detiene, siempre que su intención esté DONE o PUBLISHED con `dueAt`. Las otras DLQ no cambian.
- **Reconciliador:** con H-R9 desplegado ya no se admiten throttles. Detiene cualquiera que se repita en dos minutos seguidos.

**Duración:** los mejores cinco minutos observados dan 6,6 recepciones por minuto. Con 9.520 pendientes son unas 24 horas, es decir, **al menos cuatro ventanas de 6 horas**. Es una estimación y se recalcula tras la primera hora. Si el ritmo queda por debajo de 6,7, se registra para A1 sin detener.

## 8. Criterios de cierre

| Criterio | Estado |
|---|---|
| Documentos, claves y secuenciales íntegros | Cumplido al corte |
| Una recepción por clave | Cumplido al corte (481) |
| Feed contiguo sin ORDER_HOLD duplicados | Cumplido al corte |
| 10.000 filas terminales, `closedAt` y `countsAreFinal` | **Pendiente:** 480 |
| Series completas y sin documento en vuelo | Pendiente |
| Intenciones sin PENDING, CLAIMED ni PUBLISHED | Pendiente |
| Doce colas a cero y alarmas en OK | Pendiente |
| 32 posiciones acreditadas | Pendiente |
| Retención a 90 días del cierre, primer barrido y costo H7 | Pendiente |

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| H-R11 | Mayor. Bloquea otra ventana, la escalera y producción | [stage2_functions.py:123-125](../../infra/stage2_functions.py) | Tres consumidores se republican a sí mismos sin permitir el ciclo. Lambda corta la cadena a las ~16 invocaciones, la serie se detiene y el mensaje acaba en la DLQ. Afecta también al carril de caja y a la autorización. | §6 | Prueba del conjunto exacto y, en dev, `RecursiveInvocationsDropped` sin muestras |
| H-R12 | Mayor | [intent_batch.py:57](../../src/invoicing/composition/intent_batch.py) | Un choque tras el SOAP retiene el único espacio masivo del emisor hasta 90 s y demora el documento 360 s. | §6 | `test_feed_conflict_after_reception_resumes_without_resending` |
| H-R13 | Mayor (propio de la revisión) | Cuarta revisión §7 | Parada ante cualquier mensaje de la DLQ, sin prever los heredados. | §7, detención | Siguiente ventana: cada mensaje clasificado por `SentTimestamp` |

**Carril de caja:** H-R11 no se ha observado allí, pero el riesgo es el mismo. Con el SRI lento o el circuito abierto, una factura agotaría sus intentos en menos de un minuto y esperaría al reconciliador. Por eso la corrección incluye los tres consumidores.

## Propuestas de cambio de arquitectura

Ninguna. La corrección permite cumplir §8 tal como está escrita.

## Autorización que necesita Francisco

1. **Ahora, para las lecturas:** solo la sesión SSO renovada.
2. **Paso 3, tras mi dictamen del PR:** «Autorizo el segundo despliegue de dev, solo Stage 2, antes del cierre del lote, según la quinta revisión de stage-4-dev-recovery.md».
3. **Paso 4:** «Autorizo las ventanas de recuperación de dev con el procedimiento de la quinta revisión de stage-4-dev-recovery.md».

Las frases de `reconciler-dlq` y de IAM siguen como en la segunda revisión §12, después del cierre.

# Validación de las lecturas L1 a L6

**Dictamen:** **lecturas validadas.** PR #203 (`c17dbc4`) aprobado y se puede fusionar. **H-R11 queda confirmado.**

El segundo despliegue **sigue sin autorizar**: falta corregir H-R12 ([dictamen de #202](issue-202.md)). El lote sigue abierto. Revisé el informe y su coherencia con el código, sin acceder a AWS.

## Resultado por lectura

| # | Dictamen | Motivo |
|---|---|---|
| L1 | **Confirma H-R11** | 27 descartes en `issue-bulk`, también en los minutos previstos, 04:51 y 14:40 |
| L2 | Válida | `Terminate` en las tres funciones esperadas y `Allow` en las otras tres |
| L3 | **Confirma el choque tras el SOAP** | Ver abajo |
| L4 | Válida | 16 RETRY y 16 diferimientos por cadena, todos en recepción 1. Ninguno posterior a las 14:40:19 |
| L5 | **Confirma que los mensajes eran heredados** | Los cuatro se enviaron antes de las 14:38:41 y conservan `Lineage` |
| L6 | Válida | Las cuatro intenciones están DONE. Esos mensajes no tienen trabajo pendiente |

## Los 27 descartes cuadran con cada mensaje

Es una reconstrucción a partir de sumas por minuto y de las horas de envío de L5. La métrica no identifica mensajes.

| Origen | Minutos | Descartes |
|---|---|---:|
| 35f6ff5ac0fa | 15/12, de 16:30 a 16:54 cada 6 minutos | 5 |
| b786876aa838, ede7df5482cc y 269b4cae2e6a | 04:51, 04:57, 05:03, 05:09 y 14:39 | 15 |
| Un cuarto mensaje heredado, sin identificar | 04:57, 05:03, 05:09, 14:39 y 14:45 | 5 |
| Las cadenas de los turnos 154 y 127 | 14:40 | 2 |
| **Total** | | **27** |

**Qué demuestra:**
- Los cinco descartes del día 15, separados seis minutos y seguidos de la DLQ, muestran que cada bloqueo espera los 360 s y consume una recepción. Era el dato que AWS no documenta.
- Tres mensajes hicieron su quinta recepción a las 14:39 y llegaron a la DLQ unos seis minutos después. Son los tres ingresos que detuvieron la ventana.
- H-R11 también explica el mensaje de la DLQ del incidente original, del 15/12.

## L3 · Turno 96

El informe es prudente al decir que la proximidad temporal no prueba la causa. El código permite cerrarlo por eliminación:
- `sendLeaseUntil` (14:41:11.764) menos 90 s da las 14:39:41.764: el espacio se tomó dentro de esa misma invocación.
- Cualquier diferimiento habría dejado un `dispatch_deferred`, y no hay ninguno.
- Existe `result.json`. Un RETRY sin diferimiento, después de archivar el resultado, solo sale de una transacción de finalización rechazada.

`LastModified` (14:39:43) es posterior en menos de un segundo al conflicto (14:39:42.661). Con precisión de segundos y relojes distintos, no contradice el orden, que el código garantiza.

El segundo conflicto (14:39:34.845) más 360 s coincide con los APPLIED de las 14:45:34. Es compatible con otro choque que también pagó la espera completa.

## Consecuencias para la próxima ventana

Sustituye a la previsión de mensajes heredados de §7:
- **Se espera un ingreso heredado en `issue-bulk-dlq`, de 4 a 5, en los primeros minutos.** El cuarto mensaje ya agotó sus cinco recepciones, y SQS lo moverá en la próxima lectura. No detiene la ventana si su `SentTimestamp` es anterior a la habilitación y su intención está DONE o PUBLISHED con `dueAt`.
- **Un segundo ingreso heredado** se investiga antes de continuar. El límite D + N se reduce a **D + 1**.
- Los otros cuatro mensajes de la cola corresponderían a los turnos 154, 127, 96 y 107, todos con margen.
- `ReceiveMessage` sobre `issue-bulk` sigue prohibido.

## Estado de los hallazgos

| # | Estado |
|---|---|
| H-R11 | Causa confirmada y corrección aprobada. Se cierra en dev con una ventana sin muestras de `RecursiveInvocationsDropped` |
| H-R12 | **Abierto.** Mi especificación no cubría la segunda recepción. Corrección en [issue-202.md](issue-202.md) |
| H-R13 | Corregido con el límite D + 1 |

## Requisitos pendientes del segundo despliegue

1. Corrección de H-R12 en #204 y dictamen aprobado.
2. #203 y #204 fusionados a dev, con Quality en verde.
3. Diff de síntesis igual al de §7.
4. La frase de Francisco para el paso 3 de la quinta revisión.

El cierre de la recuperación, la política IAM, la escalera y P-15 siguen pendientes y sin autorizar.
