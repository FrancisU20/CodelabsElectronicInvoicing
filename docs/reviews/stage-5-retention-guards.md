# Revisión · Guardas de retención de etapa 5 (#182) y aislamiento de WATCH (#183)

**Dictamen #182 (E1–E5):** Cambios menores
**Dictamen #183 (N1):** Aprobado
**Commits revisados:** `c1c7464` (#182, base `4f88466`) y `94c3fc3` (#183, apilado sobre `c1c7464`)
**Dictámenes de origen:** [stage-5-delta-1e21bdd.md](stage-5-delta-1e21bdd.md) (E1–E5) y [block-4d.md](block-4d.md#segunda-revisión-del-bloque-4d) (N1)

Esta es la segunda revisión de E1–E5 y de N1. Verifico solo esos hallazgos y los efectos colaterales de sus correcciones.

## Verificación ejecutada

Usé worktrees aislados en cada cabeza.

| Cabeza | Ruff | Formato | `mypy --strict src infra simulators tests` | `pytest -m "not integration"` |
|---|---|---|---|---|
| `c1c7464` | Sin hallazgos | 846 archivos | 684 archivos, sin errores | 1.278 aprobadas, 37 excluidas |
| `94c3fc3` | Sin hallazgos | 847 archivos | 684 archivos, sin errores | 1.279 aprobadas, 37 excluidas |

Los resultados coinciden con los reportes. No ejecuté `fab guard`. El escaneo del diff combinado `4f88466..94c3fc3` no encontró ARN, identificadores de cuenta, credenciales ni datos personales.

**Síntesis.** Sinteticé `4f88466` y `c1c7464` con CDK 2.1149.0, `--no-lookups`, destinos de ejemplo y sin credenciales. En ambas cabezas salen 10 plantillas. Las diferencias aparecen solo en las tres Stage 2 (dev, certificación y producción):

- Se añaden `AdmissionSweepFailure` y `AdmissionSweepErrors`.
- Cambian el `Code` y el metadato de recurso de 17 funciones.

No hay bajas ni cambios de IAM. Foundation, OIDC, simuladores y Evidence no cambian.

Las dos alarmas nuevas tienen las mismas propiedades:
- `Period` 86400 y `EvaluationPeriods` 1;
- `Sum ≥ 1`;
- `TreatMissingData: notBreaching`;
- acción hacia el tópico operativo.

En las 10 plantillas, el único `Allow` de `s3:DeleteObjectVersion` sobre `admissions/*` es el del rol del barrido de cada Stage 2.

### Mutaciones reproducidas

Procedimiento:
- Una copia limpia por caso, sin `.venv`, caché ni bytecode.
- `PYTHONPATH` apunta a la copia; comprobé que `invoicing` e `infra` se importan desde ella.
- Suite completa sin integración, con `-x`.
- Controles sin mutación: 1.278 aprobadas en #182 y 1.279 en #183.

| Caso | Mutación | Resultado | Primera prueba que falla |
|---|---|---|---|
| S2 | No exigir la admisión ACTIVE | Detectada | `…deletes_versions[inactive-owner-126]` |
| S3a | Un anchor sin decisión nunca vence | Detectada | `…deletes_versions[abandoned-anchor-97]` |
| S3b | Una decisión ABANDONED o SUPERSEDED nunca vence | Detectada | `…deletes_versions[abandoned-decision-110]` |
| S5 | La corrección no retira `finalAt` | Detectada | `test_correction_clears_final_at` |
| S6 | El poller no escribe `finalAt` | Detectada | `test_terminal_transitions_record_final_at[authorized]` |
| S8 | Quitar la denegación del bypass en `admissions/*` | Detectada | `test_admission_retention_cannot_be_bypassed` |
| S9 | Dar también `DeleteObjectVersion` a `api` | Detectada | `test_only_the_sweeper_deletes_admission_versions` |
| S12 | Réplica de `admissions/` a 90 días | Detectada | `test_replicated_admissions_outlive_object_lock_and_pitr` |
| S13 | El conflicto de serie no escribe `finalAt` | Detectada | `test_terminal_transitions_record_final_at[conflict]` |
| C3 | El cursor se escribe con el ETag recién leído | Detectada | `test_stale_enumerator_cannot_advance_the_restore_cursor` |
| E1 | El barrido llama a `_review` sin aislamiento | Detectada | `test_admission_sweep_isolates_an_unexpected_object` |
| Y1 | `_extend` cuenta aunque el puerto devuelva `False` | Detectada | `test_admission_sweep_reports_deleted_and_extended_versions` |
| **Y2** | El adaptador S3 devuelve `True` cuando la retención ya cubría la fecha | **Sobrevive** | Ninguna (F1) |
| Y3 | Un fallo del barrido emite `ReconcileRecordFailure` | Detectada | `test_admission_sweep_isolates_an_unexpected_object` |
| Y4 | El log del barrido registra la ruta en claro | Detectada | `test_admission_sweep_isolates_an_unexpected_object` |
| Y5 | Las métricas solo se publican si el recorrido termina sin excepción | Sobrevive | Aceptada (O2) |
| Y6 | Alarma de `Errors` con periodo de una hora | Detectada | `test_admission_sweep_alarms_notify_operations` |
| **Y7** | `_delete` cuenta antes de confirmar el borrado | **Sobrevive** | Ninguna (F2) |
| N1 | WATCH llama a `_watch_record` sin aislamiento | Detectada | `test_watch_page_isolates_a_failing_admission` |

Las diez supervivientes del dictamen anterior y el control de E1 quedan detectados. Y1–Y7 son mutaciones mías sobre el código nuevo; Y2 e Y7 dan lugar a F1 y F2.

## #182 · E1–E5

| Hallazgo previo | Estado | Evidencia |
|---|---|---|
| E1 | **Resuelto, con F1 y F2** | Ver el detalle a continuación |
| E2 | Resuelto | Ver el detalle a continuación |
| E3 | Resuelto | Ver el detalle a continuación |
| E4 | Resuelto | Ver el detalle a continuación |
| E5 | Resuelto | Ver el detalle a continuación |

**E1 · aislamiento, observabilidad y alarmas.**

- **Aislamiento.** `isolate_record` ([reconcile_failure.py:14-24](../../src/invoicing/application/reconcile_failure.py)) generaliza el aislamiento que WORK ya tenía.
  - `DueReconciler` lo usa sin cambiar su comportamiento: mismo evento, métrica y devolución, y vuelve a propagar `InjectedFault`.
  - El barrido aísla cada grupo ([admission_sweep.py:72-74](../../src/invoicing/application/admission/admission_sweep.py)).
  - El listado, la reanudación y `available()` quedan fuera del aislamiento y siguen propagando. Esos fallos los cubre la alarma de `Errors`.
- **Borrado parcial.** Si un borrado parcial falla a mitad de grupo, la siguiente pasada vuelve a evaluar las versiones que quedan. El orden por clave borra `anchor.json` antes que `decision.json`. Por eso nunca queda un anchor sin su decisión mientras esta siga presente, y no hay estado intermedio que adelante el borrado.
- **Concurrencia.** El barrido tiene concurrencia reservada 1, así que no puede correr en paralelo consigo mismo ni chocar en la condición de `retentionObservedAt`.
- **Sanitización.** Solo se registran `pathHash` (12 hexadecimales) y `error_type`. Y4 lo confirma.
- **Métricas.**
  - `AdmissionVersionsDeleted` y `AdmissionRetentionExtended` se publican una vez por invocación, incluso con cero, mediante `single_metric`. No hace falta un flush aparte.
  - `extend_retention` devuelve `True` solo cuando escribe ([s3_object_store.py:201-216](../../src/invoicing/adapters/s3/s3_object_store.py)). Reutiliza la lectura `GetObjectRetention` que ya hacía, así que no añade otra lectura S3.
  - Los dos consumidores restantes (`manifest_admission.py:65` y `:92`, y `batch_lifecycle.py:97`) ignoran el valor devuelto y no cambian.
  - El doble ahora replica la semántica del adaptador:
    - devuelve `False` cuando la fecha vigente ya cubre la pedida;
    - escribe y devuelve `True` cuando la vigente es anterior o no hay ninguna en `admissions/`;
    - falla sin retención fuera de `admissions/`.
- **Alarmas.** Ambas son diarias con umbral 1, notifican al tópico operativo y quedan cubiertas por `require_alarms_ok`, porque llevan el nombre de la stack.

Faltan dos pruebas (F1 y F2): el valor devuelto por el adaptador real y el conteo de borrados confirmados.

**E2 · `finalAt`.**
- `test_terminal_transitions_record_final_at` cubre los cuatro escritores con transiciones reales: poller AUTHORIZED, NOT_AUTHORIZED, conflicto de serie y cierre sin corrección.
- `test_correction_clears_final_at` cubre la retirada.
- S5, S6 y S13 quedan detectadas.

**E3 · controles de infraestructura.**
- **Bypass:** la denegación de `BypassGovernanceRetention` sobre `admissions/*` se verifica en Foundation de dev y producción y en las dos réplicas de Evidence.
- **Borrado:** la exclusividad de `DeleteObjectVersion` se verifica en Stage 2 de dev. Mi síntesis confirma que certificación y producción generan lo mismo.
- **Réplica:** la regla de 120 días se contrasta con `INITIAL_RETENTION` y con PITR de 35 días.
- S8, S9 y S12 quedan detectadas.

**E4 · casos del barrido.** Nuevos casos parametrizados:
- anchor abandonado (día 97);
- decisión ABANDONED y SUPERSEDED (día 110);
- propietario no ACTIVE (sigue renovando).

S2, S3a y S3b quedan detectadas.

**E5 · cursor.** Un enumerador obsoleto intenta escribir después de que otro completara la pasada. Recibe `PreconditionFailed` y el cursor conserva `3`. C3 queda detectada.

### Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| F1 | Menor | `src/invoicing/adapters/s3/s3_object_store.py:201-216`; `tests/unit/adapters/test_manifest_store.py:106-125` | Ninguna prueba comprueba el valor que devuelve el adaptador S3 real. Si devolviera `True` sin escribir (Y2), `AdmissionRetentionExtended` sumaría cada renovación ya cubierta y la métrica dejaría de reflejar escrituras efectivas. El doble sí está probado; la equivalencia con el adaptador real no. | Sin cambio de producto. En `test_extend_retention_guards_version_without_governance_bypass_or_shortening`: `assert store.extend_retention(TARGET, UNTIL) is False` en la primera llamada y `assert store.extend_retention(TARGET, later) is True` en la segunda. | La misma prueba ampliada. Y2 debe quedar detectada. |
| F2 | Menor | `src/invoicing/application/admission/admission_sweep.py:107-109`; `tests/acceptance/test_admission_retention.py` | El reporte afirma que solo se suman operaciones confirmadas aunque otra versión del grupo falle. Ninguna prueba lo demuestra: contar antes de borrar (Y7) no rompe nada. | Sin cambio de producto. Añadir `test_admission_sweep_counts_only_confirmed_deletions`, descrita en la columna siguiente. | Grupo vencido con anchor y decisión, listo para borrar, y `delete_version` del doble parcheado para lanzar `ObjectUnavailable` en la segunda versión. Tras `scan`: `deleted == 1`, `observer.metrics == ["AdmissionSweepFailure"]` y solo queda `decision.json`. Una segunda pasada con el doble intacto deja el prefijo vacío y `deleted == 1`. Y7 debe quedar detectada. |

Ninguno de los dos afecta a la retención ni a un invariante; solo afectan a la observabilidad prometida en E1. Basta añadir las dos pruebas.

No hace falta otra revisión mía si se cumplen tres condiciones:
- las dos pruebas existen;
- Y2 e Y7 se detectan en una copia limpia con control positivo;
- Quality pasa.

### Observaciones

- **O1 · Despacho por tipo en `isolate_record`.** El evento, el campo del hash y la métrica se eligen según la clave sea `str` o `StateKey`. Con dos consumidores es aceptable. Si aparece un tercer tipo de registro aislado, el canal de fallo debe pasar a ser un parámetro explícito, en lugar de añadir otra rama `isinstance`.
- **O2 · Y5, aceptada.**
  - Si el listado falla, la invocación termina en error antes del `finally`. Las operaciones de esa invocación ya se habían confirmado en grupos anteriores, pero no se publican. Aun así, cuentan en la siguiente pasada como ausencias, nunca como dobles.
  - La alarma de `Errors` cubre ese caso.
  - No pido prueba: el `finally` es la implementación más simple y una mutación que lo quite no cambia la retención.
- **O3 · Alarmas diarias.** Con periodo de un día, un solo fallo mantiene la alarma en ALARM hasta 24 h, y `require_alarms_ok` bloquea cualquier ventana de carga durante ese tiempo. Es el comportamiento esperado. Recién creadas, las alarmas empiezan en `INSUFFICIENT_DATA`, y la escalera solo empieza cuando las dos estén en OK. Si no pasan a OK en 24 h, se informa; no se excluyen de la compuerta.

### Respuesta a la pregunta del reporte

> ¿Es suficiente el aislamiento por grupo y la evidencia de operaciones confirmadas para cerrar E1–E5 antes del ensayo de etapa 5?

Sí, con F1 y F2. El aislamiento por grupo, las dos métricas y las dos alarmas cumplen E1 tal como se pidió. E2–E5 quedan cerrados.

La evidencia operativa no la sustituye ninguna prueba local y sigue pendiente:
- primera ejecución del barrido en dev;
- retención efectiva de anchor y decisión;
- conciliación de huérfanos y coste (criterio de dev de T5.13).

## #183 · N1

**Dictamen: Aprobado.** El cambio propio es `git diff c1c7464 94c3fc3`: 4 archivos, +38 −1.

- **Reutilización.** `_watch_admissions` ([reconcile.py:115-119](../../src/invoicing/composition/reconcile.py)) envuelve cada clave con la misma `isolate_record` que usan WORK (`DueReconciler`) y el barrido. No hay un segundo mecanismo de aislamiento.
- **Alcance.**
  - No cambian la consulta del shard, el checkpoint, `PAGE_BUDGET`, el `lookahead` ni la reanudación de `ReconciliationWindow`.
  - WATCH es de solo lectura sobre el estado: mide, alerta e invoca al activador. Un registro aislado no se pierde; vuelve a evaluarse en el siguiente ciclo programado.
  - `InjectedFault` sigue propagándose.
- **Página.** La prueba demuestra tres cosas:
  - una admisión ilegible no detiene la página: se consultan las tres claves en orden;
  - se emite una sola `ReconcileRecordFailure`;
  - el log contiene solo `keyHash` y `error_type`, sin el mensaje de la excepción ni la clave de admisión.
- **Mutación.** Quitar el aislamiento rompe la prueba en mi copia independiente.
- **Prueba de función privada.** La prueba importa `_watch_admissions`. Hay precedente en el repositorio (`_uploads`, `_observe` y `_mail_senders`) y es el nivel más bajo que prueba el comportamiento.
- **Alarma.** Un fallo masivo de WATCH, por ejemplo con DynamoDB degradado, ya no tumba la invocación. En su lugar sube `ReconcileRecordFailure`, cuya alarma de 5 minutos y umbral 1 ya existe. Es el mismo contrato que WORK.

**Respuesta a la pregunta del reporte.** Sí. El mismo aislamiento en WATCH, WORK y el barrido cubre N1 sin alterar los límites de una pasada. #181 puede cerrarse al fusionar.

## Recuperación de dev · pendiente

Sin evidencia nueva, no hay nada que dictaminar. La revisión queda abierta hasta que se entregue el PR de evidencia con `docs/reports/stage-4-dev-evidence.md`, sección «Drenaje del lote anterior».

Cuando llegue, comprobaré todas las condiciones de [block-4d.md](block-4d.md) (primera y segunda revisión) y de [stage-5-delta-1e21bdd.md](stage-5-delta-1e21bdd.md#condiciones-para-el-despliegue-de-recuperación):

1. **SHA desplegado `4f88466`.**
   - El `aws:asset:path` de una función de Stage 2 debe coincidir.
   - #182 y #183 deben estar ausentes. Si `AdmissionSweepFailure` o `AdmissionSweepErrors` aparecen en el `cdk diff`, se desplegó el SHA equivocado y se detiene.
2. **Fotografía previa ampliada.**
   - Cabecera del lote con `admissionKey`.
   - Anchor y decisión presentes (HeadObject).
   - Profundidad de colas y DLQ.
   - Estado de las alarmas y del control de correo.
3. **Diferencias CDK** exactamente iguales a la lista autorizada desde `1e21bdd`. Cualquier otra diferencia detiene.
4. **Conservación de anchor y decisión.** Las mismas versiones antes y después, con `GetObjectRetention` ≥ `closedAt + 90 días` al cerrar el lote.
5. **Drenaje sin pérdidas ni duplicados.**
   - Conteos por estado que cuadren con el lote.
   - Un solo envío por documento autorizado.
   - Ninguna intención huérfana.
   - El paso de 100 con como máximo 3 envíos por autorizado.
6. **DLQ sin `PurgeQueue`.** Cada mensaje reconducido o conciliado debe tener registro sanitizado.
7. **Alarmas.**
   - `require_alarms_ok` en verde.
   - `BulkPressure` sin ALARM sostenida durante más de 15 minutos.
8. **Primera ejecución del barrido en 24 h.**
   - Invocaciones, `Errors`, duración y número de objetos de `admissions/` con más de 96 días.
   - Si hay `Errors`, la regla se deshabilita y se conserva la evidencia.
9. **Retención** hasta `closedAt + 90 días` comprobada en el anchor y la decisión del lote.

La escalera 100/500/1.000/5.000 y P-15 siguen bloqueadas hasta que yo apruebe esa evidencia.

## Qué falta para cerrar técnicamente 5a y 5b

**Código.**
1. F1 y F2 en #182, y su fusión.
2. Fusión de #183.

Con eso, los hallazgos E1–E5 y N1 quedan cerrados y el código de 5a (T5.1–T5.8) y 5b (T5.9–T5.13) queda técnicamente aprobado.

**Evidencia operativa que no se da por superada:**
- T5.13 en dev:
  - primera ejecución del barrido;
  - retención efectiva por versión;
  - conciliación de huérfanos;
  - coste real frente al §13.
- Despliegue en dev de #182 y #183, con las alarmas del barrido en OK.
- T5.1 en dev: contraste de admisión y replay individual y por lote. Queda cubierto por la recuperación y la escalera de 4d, si su evidencia lo registra.
- Criterios de dev de T5.2–T5.12. Se acreditan en T5.15 (ensayo en tabla aislada, dos veces desde el mismo corte), que pertenece a 5c.

#124 sigue abierto hasta T5.15.

## Orden de integración compatible con la recuperación

Los despliegues de dev son manuales desde un worktree fijado; ningún workflow despliega al fusionar en `dev`. Por eso fusionar #182 y #183 no altera la recuperación, siempre que esta se haga explícitamente desde `4f88466`.

1. Registrar este dictamen en `dev` (PR documental).
2. **#182:** añadir F1 y F2 (solo pruebas), demostrar Y2 e Y7 y fusionar con merge commit.
3. **#183:** actualizar con `dev` mediante merge, ejecutar los controles y fusionar con merge commit. Cierra #181.
4. **Recuperación (paso 3 ya planificado):** solo con «autorizo la recuperación de dev» de Francisco.
   - Worktree `--detach` en `4f88466`, nunca la cabeza de `dev`.
   - Mismo `cdk diff` autorizado. Las dos alarmas nuevas no deben aparecer.
5. Yo reviso la evidencia de recuperación.
6. **Tras aprobarla, segundo despliegue en dev** desde el merge de #183.
   - Diff esperado, solo en Stage 2 de dev:
     - `AdmissionSweepFailure` y `AdmissionSweepErrors`;
     - `Code` y metadato de 17 funciones.
   - Nada en Foundation, OIDC ni simuladores.
   - Cualquier otra diferencia detiene.
   - Las dos alarmas deben estar en OK antes de seguir.
7. Escalera y P-15 sobre ese SHA, con `require_alarms_ok` incluyendo las alarmas nuevas. Así la escalera prueba el código que pasará a certificación y no hay que repetirla.

## Propuestas de cambio de arquitectura

Ninguna.

## Para Francisco

- Puedes autorizar la recuperación cuando quieras. Se hace desde `4f88466` y no depende de #182 ni #183.
- Fusionar #182 (con F1 y F2) y #183 no requiere tu intervención y no despliega nada.
- La escalera necesita dos cosas, en este orden:
  1. mi dictamen sobre la evidencia de recuperación;
  2. el segundo despliegue de dev con las guardas.
- Ninguna prueba local demuestra capacidad ni retención efectivas en AWS.
