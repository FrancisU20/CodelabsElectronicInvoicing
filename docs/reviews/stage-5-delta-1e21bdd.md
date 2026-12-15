# Revisión del tramo de etapa 5 ya fusionado · `1e21bdd..45ea783` (H2)

**Dictamen del tramo:** Cambios requeridos. Todos los hallazgos mayores son de pruebas o de observabilidad. El comportamiento desplegable es correcto.

**Despliegue de recuperación de 4d:** **autorizado técnicamente**. El tramo puede acompañarlo, con las condiciones de la sección «Condiciones para el despliegue de recuperación». E1–E3 no cambian lo que se despliega. Deben corregirse antes de cerrar la etapa 5 y antes de cualquier despliegue en certificación o producción.

**Rango revisado:** `git diff 1e21bdd 45ea783 -- src infra`. Son 69 archivos, con 2.792 inserciones y 173 eliminaciones. Coincide con el [inventario](../reports/stage-5-delta-1e21bdd.md).

**PRs incluidos:** #131 (T5.2), #132 (T5.13), #136 (T5.3), #137 (T5.12), #138 (T5.9), #141 (T5.10), #142 (T5.4), #143 (T5.11), #144 (T5.5), #145 (T5.6) y #147 (T5.7).

**Alcance de este dictamen.** Hace de revisión de bloque 5a (T5.2–T5.7) y 5b (T5.9–T5.13) para el código ya fusionado, según el [plan de etapa 5](stage-5-plan.md#autorización-y-paralelismo). Las dos tareas posteriores se revisan aparte, al final:
- T5.8 (#178);
- T5.14 (#179).

## Verificación ejecutada

- **Comprobaciones sobre `45ea783`:**

  | Comprobación | Resultado |
  |---|---|
  | `ruff check` | Sin hallazgos |
  | `ruff format --check` | 806 archivos |
  | `mypy --strict src infra simulators tests` | 664 archivos sin errores |
  | `pytest -m "not integration"` | 1.180 aprobadas, 37 excluidas |

- **Inventario.**
  - Los conteos de archivos y líneas coinciden.
  - Las 36 pruebas que el inventario atribuye a las tareas existen en `45ea783`, una vez cada una.
  - El código de `application/restore/` no se usa desde `composition/` ni desde `handlers/` (búsqueda de imports fuera del paquete: ninguno). Viaja en el paquete de las funciones, pero ningún handler lo ejecuta. En tiempo de ejecución solo actúa lo listado en «Código que corre al desplegar».

- **Síntesis CDK** de ambos extremos, sin credenciales y con `infra/targets.example.json`. La comparación por identificador lógico coincide con la tabla del inventario. En dev, los cambios de `1e21bdd` a `45ea783` son:

  | Stack | Cambio |
  |---|---|
  | Foundation | Se añade `RestoreInventoryAccess`, una política administrada que no está vinculada a ningún rol y cuyo efecto exige además `aws:PrincipalArn` del orquestador de restauración. En el bucket `Journal`, nueva regla de ciclo de vida de 400 días para `restores/` y `Deny s3:BypassGovernanceRetention` sobre `admissions/*`. |
  | Stage 2 | Función `admission-sweeper` (reserva 1, 840 s) con su rol, su política, su registro, la regla diaria `AdmissionSweep` y una alarma de throttling. Se añade la alarma `SourcePayloadUnavailable`. Cambian las políticas de `api` (`PutObjectRetention` en `admissions/*`) y del reconciliador (`PutObjectRetention` y `GetObjectRetention` en `admissions/*`). Cambia el código de 16 funciones. |
  | Evidence | Réplicas del diario: `admissions/` expira a los 120 días (versiones actuales y no actuales) y se deniega el bypass. No forma parte de un despliegue de dev. |
  | OIDC y simuladores | Sin cambios |

- **Política del barrido**, revisada sobre la plantilla. Mínimo privilegio correcto:
  - `GetItem` sobre `DOC#`, `BATCH#` y `ADMISSION#`;
  - `UpdateItem` solo sobre `ADMISSION#` y solo dentro de transacciones;
  - en `admissions/*`, lectura, `Get/PutObjectRetention` y `DeleteObjectVersion`. Ningún otro rol tiene `DeleteObjectVersion` en `admissions/*`;
  - `ListBucketVersions` condicionado a `admissions/*`;
  - `kms:Decrypt` limitado a S3 y al bucket del diario;
  - invocarse a sí mismo.

  El `ListBucket` con `StringLikeIfExists` es el patrón común que permite responder 404 en vez de 403, no algo nuevo.

- **Mutaciones**, con el mismo procedimiento que en 4d:
  - una copia `git archive` limpia por caso;
  - `PYTHONPATH` dirigido a la copia y origen de importación comprobado;
  - sin bytecode ni caché;
  - control positivo antes de mutar.

  Los seis controles de Codex se reproducen con otra formulación independiente, salvo T5.4, que se endureció.

| Caso | Mutación | Resultado | Detección |
|---|---|---|---|
| C1 · T5.2 | Congelar sin esperar el drenaje de la caché | Detectada | `test_freeze_requires_pause_cache_drain_and_manual_evidence` |
| C2 · T5.3 | Aceptar un índice que no está ACTIVE | Detectada | `test_restore_gate_requires_the_complete_destination_inventory[index]` |
| C3 · T5.4 | Guardar el cursor con el ETag recién leído en lugar del ETag del cursor que se tenía (enumerador obsoleto) | **Sobrevive** | Ninguna (E5) |
| C4 · T5.9 | No recuperar las solicitudes | Detectada | `test_restore_authorized_redelivery_reconciles_lost_reply_by_attempt_tag[expired]` |
| C5 · T5.12 | Aceptar un origen vencido | Detectada | `test_source_payload_rejection_precedes_action_anchor[90-409-…]` |
| C6 · T5.13 | El barrido no amplía la retención | Detectada | `test_admission_sweep_preserves_the_final_window_and_deletes_versions[historical-186]` |
| S1 | Borrar sin comprobar la retención vigente | Detectada | `…deletes_versions[normal-97]` |
| S2 | No exigir la admisión ACTIVE | **Sobrevive** | Ninguna (E4) |
| S3a | No borrar nunca un anchor sin decisión | **Sobrevive** | Ninguna (E4) |
| S3b | No borrar nunca una decisión ABANDONED o SUPERSEDED | **Sobrevive** | Ninguna (E4) |
| S4 | No ampliar el anchor y la decisión al cerrar el lote | Detectada | `test_batch_origin_writes_match_catalog_budget[base-inline]` (por presupuesto de escrituras, no por retención) |
| S5 | Una corrección no retira `finalAt` | **Sobrevive** | Ninguna (E2) |
| S6 | El poller no escribe `finalAt` en AUTHORIZED o NOT_AUTHORIZED | **Sobrevive** | Ninguna (E2) |
| S7 | Límite de P1 con `>` en lugar de `>=` | Detectada | `test_source_payload_rejection_precedes_action_anchor[90-…]` |
| S8 | Quitar `Deny BypassGovernanceRetention` sobre `admissions/*` | **Sobrevive** | Ninguna (E3) |
| S9 | Dar `DeleteObjectVersion` también a `api` | **Sobrevive** | Ninguna (E3) |
| S10 | Quitar la condición de principal de la política de inventario | Detectada | `test_inventory_policy_is_scoped_to_restore_coordinator` |
| S11 | Quitar la idempotencia de `ledger_effect` ante un evento ya aplicado | Detectada | `test_restore_authorized_redelivery_reconciles_lost_reply_by_attempt_tag[expired]` |
| S12 | Réplica de `admissions/` a 90 días | **Sobrevive** | Ninguna (E3) |
| S13 | El conflicto de serie no escribe `finalAt` | **Sobrevive** | Ninguna (E2) |

Resultado: 10 de 20 mutaciones detectadas. Las diez supervivientes, una de cada diez, se concentran en dos temas: la retención (`finalAt`, el barrido y la infraestructura) y el cursor de T5.4.

## Código que corre al desplegar

| Área | Cambio | Evaluación |
|---|---|---|
| Retención al escribir (R2.1) | `anchor.json` y `decision.json` llevan GOVERNANCE hasta la creación más 97 días. Las decisiones ABANDONED y SUPERSEDED registran `at`. | Correcto. Mismo PUT, sin peticiones extra. Las decisiones antiguas sin `at` se siguen leyendo. |
| `finalAt` (R2.2) | Se escribe en el poller (AUTHORIZED y NOT_AUTHORIZED), en `SeriesTurns._conflict` (CONFLICT) y en `CloseRejectedCase` (CLOSED). Una corrección lo retira. | Cubre todos los estados terminales de documentos individuales: las filas usan `closedAt` del lote, y VOIDED, DUPLICATE y REJECTED no son estados de cabecera de documento individual. Se desvía de R2.2, que pedía un único punto, pero se acepta: los tres sitios usan el mismo `terminal_fields`. Si falta `finalAt`, el barrido usa la primera observación más 90 días, que es la opción conservadora. Sin pruebas (E2). |
| Cierre de lote (R2.3) | Amplía el anchor y la decisión del lote hasta `closedAt` más 90 días. | Correcto. Si el anchor o la decisión faltan, el cierre falla. Afecta a la recuperación: ver las condiciones. |
| Barrido diario (R2.4) | Ver la sección siguiente. | Correcto en lo que borra. Faltan observabilidad y aislamiento (E1). |
| P1 (T5.12) | Corrección o reentrega con `finalAt` (o `closedAt`) más 90 días vencido: 409 `SOURCE_PAYLOAD_EXPIRED`. Payload ausente dentro del plazo: 503 `UNAVAILABLE` y alarma. | Correcto y conforme a R2. Toda corrección lee ahora el payload de origen. Es una lectura S3 por corrección y era lo pedido. |
| Entregas (T5.9) | `ledger_effect` no falla si un evento del proveedor ya movió el intento a un estado ordinario posterior. | Correcto. Elimina un falso conflicto cuando el evento llega antes que el resultado (S11). |
| Admisión (T5.5 y T5.6) | Estado SUPERSEDED. Las escrituras de abandono se trasladan a `abandonment_writes.py`. | Equivalente al anterior. La liberación de la reserva sigue condicionada a RESERVED, al dueño y al recurso. |
| Firma (T5.7) | Solo cambia la visibilidad de `validate_access_key`. | Sin cambio de comportamiento |

### Barrido de admisiones

- **Solo borra si se cumplen todas estas condiciones:**
  - todas las versiones del grupo tienen más de 96 días;
  - la fecha final F es conocida y F + 90 días ≤ ahora;
  - ninguna versión tiene retención vigente (`GetObjectRetention`).
- **Ampliación.** `extend_retention` nunca acorta, porque compara antes de escribir. Además, la política del bucket deniega el bypass. Con esas dos barreras, un error lógico del barrido no puede borrar nada antes del día 97.
- **Cuándo no hay F conocida** (no se borra, se amplía):
  - documento sin `finalAt`: usa la primera observación;
  - recurso ausente en la tabla;
  - admisión que no está ACTIVE;
  - lote abierto.
- **Reanudación.** La paginación de `ListObjectVersions` y la reanudación por `KeyMarker` son correctas: un grupo interrumpido se vuelve a procesar entero.
- **Defectos:**
  - un objeto inesperado en `admissions/` lanza una excepción y detiene la pasada en ese punto cada día;
  - no hay alarma de errores ni destino de fallo, solo de throttling;
  - no hay métricas de lo borrado y lo ampliado.

  Es un fallo que detiene el trabajo sin dañar datos, pero silencioso (E1).
- **Escala.** Cada día lista todas las versiones de la ventana. A 10.000 documentos diarios son del orden de 2.000 páginas por día. A 10M al mes, unas 64.000 páginas por día y varias invocaciones encadenadas. El costo es menor de USD 0,002 por mil documentos. El tiempo se vigila en A6 (#176).

## Invariantes de AGENTS.md §5 tocados

| Inv. | Evaluación |
|---|---|
| 1, 2 (admisión e idempotencia) | Las decisiones conservan el formato anterior y añaden `at`. La reconstrucción (T5.5 y T5.6) exige COMMITTED, el dueño original y escrituras condicionales; el doble commit se bloquea. |
| 3–7 (series, número, turno) | T5.7 reconstruye el cursor solo con historia verificada. Una serie sin evidencia de su último envío queda congelada. No hay adjudicación nueva. La interacción con T4.19 está analizada en [4d](block-4d.md#respuestas-a-los-diez-puntos-pedidos), punto 9. |
| 8, 12 (correo) | T5.9–T5.11 conservan UNCERTAIN y bloquean el reenvío ciego. C1 y C2 exigen pasadas completas (matrices históricas y C4). |
| 9 (feed) | T5.3 rota la generación del feed en el destino una sola vez. |
| 10 (evidencia y retención) | Correcto en el código. Sin pruebas en los puntos de E2 y E3. |
| 11 (TTL) | T5.3 rechaza TTL sobre cabeceras y claves de negocio en el destino. |
| 13 (efectos idempotentes) | Pasos reanudables, cursores condicionales y conteos repetidos. Queda E5. |

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| E1 | Mayor | `src/invoicing/application/admission/admission_sweep.py:54-72`, `infra/stage2_stack.py` (`_wire_sweep`) | El componente con permiso de borrado definitivo falla en silencio. Un objeto inesperado (`ValueError` en `_review`) o un error de S3 o DynamoDB detiene la pasada en el mismo punto cada día, y no hay alarma de errores. Tampoco se sabe cuántas versiones borra o amplía. Si la ampliación se detiene, las admisiones no finales pierden Object Lock después del día 97. | (a) Aislar cada grupo en `process`. Ante una excepción: registrar `admission_sweep_failure` con `pathHash` (sha256, 12 hexadecimales) y `error_type`, incrementar `AdmissionSweepFailure` y continuar con el siguiente grupo. Reutilizar el patrón de `reconcile_failure.py` generalizándolo; no duplicarlo. (b) Emitir `AdmissionVersionsDeleted` y `AdmissionRetentionExtended` por invocación. (c) Alarmas al tópico de operaciones: `AdmissionSweepFailure` ≥ 1 en 1 día y `Errors` de la función ≥ 1 en 1 día. (d) El observador entra por la composición, como en el reconciliador. | `test_admission_sweep_isolates_an_unexpected_object`: tres grupos, el del medio con un tercer objeto. Los otros dos se procesan, la métrica sube una vez y `scan` devuelve `None`. `test_admission_sweep_reports_deleted_and_extended_versions`. Una prueba de infraestructura exige las dos alarmas. Mutación de control: quitar la captura debe hacer fallar la primera prueba. |
| E2 | Mayor | `src/invoicing/application/authorization/authorization_poller.py:217`, `src/invoicing/application/series/series_turns.py:419`, `src/invoicing/application/admission/correction_reservation.py:133` | `finalAt` sostiene el contrato P1 y el plazo del barrido, pero ninguna prueba exige que las transiciones reales lo escriban o lo retiren: S5, S6 y S13 sobreviven. Una regresión no perdería datos, pero tendría dos efectos: (1) P1 respondería 503 con alarma de integridad en lugar de 409; (2) el barrido usaría la primera observación más 90 días. | Sin cambio de producto. Añadir pruebas a nivel de transición con los dobles existentes. | `test_terminal_transitions_record_final_at[authorized\|not_authorized\|conflict\|closed]`: tras la transición real, la cabecera contiene `finalAt` igual al reloj. `test_correction_clears_final_at`: tras admitir una corrección sobre un NOT_AUTHORIZED, `finalAt` no existe. S5, S6 y S13 deben quedar detectadas. |
| E3 | Mayor | `infra/storage.py:37, 62-69`, `infra/stage2_permissions.py:172-186` | Tres controles de R2 no tienen prueba de infraestructura: S8, S9 y S12 sobreviven. Son: (1) la denegación del bypass sobre `admissions/*` en el diario y en sus réplicas; (2) que solo el barrido tenga `DeleteObjectVersion` en `admissions/*`; (3) que la réplica expire `admissions/` a los 120 días, por encima de 97 y de 35. Son los controles que hacen inofensivo un error lógico del barrido. | Sin cambio de producto. | `test_admission_retention_cannot_be_bypassed` (Foundation y Evidence). `test_only_the_sweeper_deletes_admission_versions`: recorre todas las políticas de Stage 2 y exige que la única con `s3:DeleteObjectVersion` sobre `admissions/*` sea la del barrido. `test_replicated_admissions_outlive_object_lock_and_pitr`: expiración 120, mayor que 97 y que 35. S8, S9 y S12 deben quedar detectadas. |
| E4 | Menor | `tests/acceptance/test_admission_retention.py:38-41` | Los casos de borrado por abandono no están probados: anchor sin decisión, ABANDONED y SUPERSEDED. Tampoco la exigencia de admisión ACTIVE. S2, S3a y S3b sobreviven. | Ampliar la parametrización. | Casos `abandoned-anchor` (borrado el día 97 desde la creación), `abandoned-decision` y `superseded` (F = `at`) e `inactive-owner` (ampliado, nunca borrado). S2, S3a y S3b deben quedar detectadas. |
| E5 | Menor | `src/invoicing/application/restore/admission_discovery.py:182-193` | R1 exige que un enumerador obsoleto no pueda adelantar la pasada. El código lo cumple con `If-Match` sobre el ETag del cursor que tenía, pero escribir con el ETag recién leído (C3) no rompe ninguna prueba. | Sin cambio de producto. | `test_stale_enumerator_cannot_advance_the_restore_cursor`: dos enumeradores leen el cursor, uno avanza y el otro intenta escribir con el ETag anterior. Recibe `WriteConflict` o `PreconditionFailed` y el cursor conserva el avance del primero. C3 debe quedar detectada. |

**Observaciones sin corrección:**

- **O1 · Códigos 503.** La API tiene ahora dos códigos 503: `ADMISSION_UNAVAILABLE` y `UNAVAILABLE` (payload de origen ausente). El segundo lo pedía el plan (T5.12). Debe figurar en el contrato público para clientes cuando se publique la documentación de la API.
- **O2 · Reentregas.** P1 rechaza reentregar por correo un comprobante autorizado hace más de 90 días. Es conforme a R2, y el comprador siempre puede descargarlo desde el portal del SRI. Si un cliente lo necesita, la reentrega puede reconstruirse desde el XML autorizado, que se conserva 7 años, sin depender del payload de admisión. Es una decisión de producto, no fiscal.
- **O3 · Inventario de las tareas.** El informe declara sin matriz histórica a T5.2, T5.3, T5.4, T5.9, T5.12 y T5.13. Con esta revisión quedan contrastadas por C1–C6 y S1–S13. T5.5, T5.6, T5.7, T5.10 y T5.11 tienen matrices históricas coherentes con sus pruebas actuales. No las repetí todas: las cubren las pruebas de aceptación que pasan en `45ea783`.

## Dictamen por tarea

| Tarea | PR | Dictamen | Motivo |
|---|---|---|---|
| T5.2 | #131 | Aprobado | Congelación con drenaje, evidencia y aprobación (C1) |
| T5.13 | #132 | Cambios requeridos | E1, E2 (en parte), E3 y E4 |
| T5.3 | #136 | Aprobado | Destino aislado e inventario completo (C2) |
| T5.12 | #137 | Aprobado | P1 conforme (C5, S7). O1 y O2. |
| T5.9 | #138 | Aprobado | C4 y S11 |
| T5.10 | #141 | Aprobado | Matriz histórica completa |
| T5.4 | #142 | Cambios menores | E5 |
| T5.11 | #143 | Aprobado | Matriz histórica completa |
| T5.5 | #144 | Aprobado | Matriz histórica coherente |
| T5.6 | #145 | Aprobado | Matriz histórica completa, liberación condicional |
| T5.7 | #147 | Aprobado | Reconstrucción solo con evidencia. Compatible con T4.19. |

E1–E5 se corrigen en un PR nuevo, `fix/issue-124-retention-guards`, con `Refs #124`. Antes de fusionarlo necesita mi revisión, porque E1 cambia producto e infraestructura.

## Revisión separada · #178 (T5.8) y #179 (T5.14)

**#178 · `f2f3fac` · T5.8 Referencias tras restaurar: Aprobado.**

- **Comprobaciones:** ruff y formato correctos (812 archivos), mypy en 667 archivos y 1.189 pruebas aprobadas con 37 excluidas.
- **Mutaciones:** las tres del informe, reproducidas de forma independiente, quedan detectadas.
  - Omitir la corrección: `…replay_at_day_thirty_and_after_restore[correction]`.
  - Omitir la acción: `…[cancellation-requests]`.
  - Omitir la escritura del predecesor: `test_correction_restores_from_before_the_original_admission`.
- **Cambios de producto:**
  - Extraer `correction_digest` es equivalente al cálculo anterior: los mismos cuatro componentes, en el mismo orden.
  - `baseRevision` ya se escribía en el anchor; ahora además se lee.
  - Tanto `restore_action` como `_correction` reutilizan las transacciones de reserva y activación existentes. No crean un mecanismo paralelo.
- **Respuesta a la pregunta del reporte.** El inventario del predecesor es suficiente y no permite una segunda adjudicación.
  - `recover_predecessor` exige el índice de la serie, la clave de acceso existente y la evidencia verificada de esa revisión.
  - Escribe solo campos de esa evidencia. No toma número, no escribe en `claim/` y no crea permisos.
  - El paso SERIES sigue siendo obligatorio y comprueba toda la historia.
- **Fusión:** puede fusionarse después de la cadena de 4d.

**#179 · `a318e0a` · T5.14 Guía de recuperación: Cambios menores.**

- **R1.** La guía no menciona el barrido de admisiones. Durante la congelación, el barrido escribiría `retentionObservedAt` en la tabla de origen. No es grave, porque solo amplía la retención, pero rompe la regla de no escribir en el origen congelado. Además, tras el cambio el barrido debe apuntar a la tabla nueva. Corrección:
  - en la compuerta 1, deshabilitar la regla `AdmissionSweep` junto con los publicadores;
  - en la compuerta 3, habilitarla solo cuando la función ya use la tabla y la generación nuevas.
- **R2.** La guía dice que se drena g «durante 90 segundos», pero T5.10 define ese plazo como el timeout de la función de ingreso más 60 s. La guía debe expresarlo así, para que no quede mal si cambia el timeout.
- **Respuesta a la pregunta del reporte.** La evidencia de destino único de la tercera compuerta no puede ser el propio registro del orquestador. Tras el cambio, y antes de la aprobación, deben registrarse:
  - la configuración efectiva de cada función de Stage 2 (tabla y generación), leída con `GetFunctionConfiguration`;
  - el valor vigente del control de correo (`ingressGeneration` e `ingressMode`).

  El punto de retorno queda fijado en «antes de la primera admisión en destino». La tabla de la guía lo refleja correctamente.

## Condiciones para el despliegue de recuperación

Se suman a las de [4d](block-4d.md#condiciones-exactas-para-recuperar-el-incidente-de-dev) y a las de su segunda revisión.

1. **SHA desplegable.** Es el merge final en `dev` después de la cadena de 4d, y opcionalmente de #178. Todo su producto está revisado con estos dos dictámenes. #179 es documental. El PR de E1–E5 no se incluye hasta tener su revisión.
2. **`cdk diff` desde la revisión desplegada en dev** (`1e21bdd`). Debe contener solo:
   - Foundation de dev: `RestoreInventoryAccess` (sin vincular), la regla de 400 días en `restores/` y la denegación de bypass sobre `admissions/*` en `Journal`. Las propiedades de Object Lock y de cifrado del bucket no deben cambiar.
   - Stage 2 de dev: `admission-sweeper` con su rol, política, registro, permiso de invocación, regla y alarma de throttling; las alarmas `SourcePayloadUnavailable`, `BulkPressure` y `ReconcileRecordFailure`; las políticas de `api` y del reconciliador descritas arriba y en 4d; el código de las funciones, más la versión y el alias `active` de `client-codelabs`.
   - Nada en OIDC ni en simuladores. Evidence no se despliega.

   Cualquier otra diferencia detiene el despliegue.
3. **Barrido.** Se despliega habilitado. Es la línea base revisada y no interviene en el lote. Dentro de las 24 horas siguientes, Codex registra en la evidencia, solo con lecturas:
   - las invocaciones, los `Errors` y la duración de su primera ejecución;
   - el número de objetos de `admissions/` en dev con más de 96 días, contados antes del despliegue con `ListObjectVersions`, sin leer contenido.

   Si hay `Errors`, la regla se deshabilita, lo cual es reversible y está autorizado en dev, hasta corregir E1. Borrar admisiones abandonadas con más de 90 días es el comportamiento acordado en R2.
4. **Lote del incidente.** Ver la fotografía previa ampliada en la segunda revisión de 4d (`admissionKey`, anchor y decisión). Al cerrarse el lote, comprobar que la retención de ambos objetos llega a `closedAt` más 90 días (`GetObjectRetention`).
5. **Alarmas.** `require_alarms_ok` incluye `SourcePayloadUnavailable` y la alarma de throttling del barrido. Ambas deben estar en OK.

## Para Francisco

- El código de etapa 5 ya fusionado puede viajar con la recuperación de 4d. Lo que cambia en ejecución es pequeño y correcto:
  - Object Lock de 97 días en las admisiones;
  - fecha final en los comprobantes terminados;
  - el 409 o 503 de P1;
  - un barrido diario que solo borra lo que ya cumplió 90 días desde su estado final.

  La herramienta de restauración no se ejecuta en el despliegue: no hay nada que la invoque.
- Faltan pruebas que blinden la retención y alarmas para el barrido (E1–E3). No impiden la recuperación en dev, pero sí cerrar la etapa 5 y cualquier paso hacia certificación o producción.
- **Producto:** las reentregas por correo se limitan a 90 días después del estado final (O2). Si un cliente lo pide, se puede extender reconstruyendo desde el XML autorizado.
