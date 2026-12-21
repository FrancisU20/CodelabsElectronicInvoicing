# Revisión de la etapa 5 · Plan (#126) y T5.1 (#127)

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

**Dictamen:**

| Elemento | Dictamen | Condición |
|---|---|---|
| Plan, #126, merge `4b9edfa` | Cambios menores | El plan se actualiza con las decisiones R1–R3 en el PR de T5.2 |
| T5.1, #127, merge `116bd31` (commit `7cee21e`) | Aprobado | Desplegable en dev |
| T5.2 | Autorizado | — |

**Commits revisados:** `4b9edfa` y `7cee21e`. Base de T5.1: `4b9edfa`.

## Verificación ejecutada

- **Comprobaciones sobre `116bd31`:**

  | Comprobación | Resultado |
  |---|---|
  | `ruff check` | Sin hallazgos |
  | `ruff format --check` | 744 archivos |
  | `mypy --strict src infra simulators tests` | 614 archivos sin errores |
  | `pytest -m "not integration"` | 1.088 aprobadas, 37 excluidas |
  | `cdk synth --no-lookups` con `infra/targets.example.json`, sin credenciales | Correcto |

- **Dependencias (AST de `src/`, antes y después):**
  - El paquete `application.admission` ya no importa `application.batches`. Antes lo hacía y `batches` también importaba `admission`.
  - A nivel de módulo, el único ciclo es preexistente y no cambia: `admission_journal` ↔ `batch_content` ↔ `manifest_admission`.
  - D5 se cumple en el sentido pedido: los workers de lotes consumen admisión.
  - Los módulos compartidos (`import_row`, `batch_checkpoint`, `batch_counters`, `batch_schedule`) importan registros de admisión y admisión los importa a ellos. Es la misma dirección que en el resto de la capa `application`. No forma un ciclo de módulos.
- **Pruebas conservadas:**

  | Medida | Antes | Después |
  |---|---|---|
  | Funciones `test_*` | 631 | 632 (se añade la prueba de dependencias) |
  | `assert` en todo `tests/` | 2.259 | 2.260 |
  | Aserciones por llamada (`raises`, `assert_called*`, `assert_not_called`) | 326 | 326 |

  - El diff de líneas de aserción solo muestra renombres de auxiliares trasladados a `tests/fakes` y reformateos.
  - Las dos aserciones de `PRE_SEND_FAILURE` de `test_batch_order.py` se conservan en formato multilínea.
- **Contratos:**
  - Sin cambios en rutas, handlers, infraestructura ni serialización.
  - Las primitivas transaccionales de admisión no cambian: 2 `ABSENT`, 1 `StateCondition(equal=previous)`, 3 `transact`, y el mismo tratamiento de `PreconditionFailed` y `WriteConflict`.
  - Las lecturas fuertes son las mismas: el `get_strong` adicional de `activation_writes.py:109` sustituye al antiguo `self.header()`, que hacía la misma lectura.

**Mutaciones**, en copias aisladas con control previo:

| ID | Mutación | Resultado |
|---|---|---|
| D1 | Importar `application.batches` desde `admission_writes.py` | Detectada por `test_admission_and_shared_operations_do_not_depend_on_batch_workers` |
| D2 | Activar un lote sin encolar el turno `IMPORT` | Detectada por `test_batch_activation.py` |
| D3 | Quitar `decision.digest != anchor.digest` en `admission_resolution.py:107` | Sobrevive a la suite completa. También sobrevivía en `4b9edfa` (`admission_service.py:362`). Es una brecha preexistente: ver S1. |

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| S1 | Menor, preexistente | `src/invoicing/application/admission/admission_resolution.py:107` | Ninguna prueba cubre una decisión `COMMITTED` con el mismo `documentId` y un digest distinto del anchor. La restauración (R1) se apoya en esta comparación. | Sin cambio de código. Añadir la prueba en el PR de T5.4. | `test_resolution_rejects_decision_digest_that_differs_from_anchor`: anchor y `decision.json` `COMMITTED` con igual `documentId` y otro `digest`. La consulta o el replay devuelven `503` con código `UNAVAILABLE`, sin activación ni escritura de reserva. La mutación D3 debe romperla. |
| S2 | Menor | `admission_state.py` (343 líneas) | Supera el umbral de unas 300 líneas. El reporte lo justifica por la cohesión de reserva, activación y abandono condicionados. | Aceptado. No dividir más salvo que T5.5 o T5.6 lo amplíen. | — |
| S3 | Menor | `tests/acceptance/test_batch_budget.py:38–42,192` | D6 sigue parcial. Quedan imports de auxiliares privados entre pruebas (`_cipher`, `_control`, `_authorize_received`, `_generate_identity`) y la llamada a `worker._prepare`. Los imports entre módulos de prueba bajaron de 172 a 143. | Trasladar los auxiliares de firma y correo a `tests/fakes` en el PR de T5.9, que ya toca esas pruebas. Sin PR propio. | Las mismas pruebas pasan sin importar nombres con `_` de otros módulos de prueba. |
| S4 | Menor, plan | `docs/IMPLEMENTATION_PLAN.md`, tabla «Opciones que requieren dictamen» | Las opciones quedan decididas en R1–R3. | En el PR de T5.2, sustituir esa tabla por un enlace a R1–R3 y ajustar T5.4, T5.12 y T5.13 según este dictamen. | `fab guard` y revisión del diff documental. |

## Decisiones

### R1 · Descubrimiento de admisiones

Se adopta el barrido de S3 por emisor con un plan inmutable y un cursor durable. Se descartan un índice incremental y S3 Inventory:
- el índice añade escrituras y vive en la tabla que se está restaurando;
- el inventario llega con 24 a 48 h de retraso y omite justo las decisiones más recientes.

1. **Puerta.** Solo empieza con la congelación acreditada (T5.2). Entonces no aparecen decisiones nuevas.
2. **Emisores.** `ListObjectsV2` con `Delimiter="/"` sobre `admissions/<env>/` obtiene los emisores sin depender de la tabla.
3. **Candidatos.** Por emisor, `ListObjectsV2` paginado sobre `admissions/<env>/<issuerId>/`. La lista de S3 es fuertemente consistente.
   - Son candidatas las claves `…/decision.json` con `LastModified ≥ corte − 10 min`, donde `corte` = punto PITR − 5 min (§7.4.3) y el margen adicional cubre el desfase de reloj.
   - Para cada candidata se hace `GET` de la decisión y se conservan las que tengan `at ≥ corte`.
   - Las `COMMITTED` entran en el plan. `ABANDONED` y `SUPERSEDED` se leen bajo demanda al resolver una discrepancia de propietario (tabla de §7.4).
4. **Orden.** Por emisor, se ordena por `(at, admissionKey)`. Las claves de negocio son por emisor y ambiente, así que basta el orden dentro de cada emisor. Entre emisores se trabaja con concurrencia acotada, 4 por defecto; dentro de un emisor, en serie.
5. **Plan inmutable.** Trozos `restores/<runId>/<env>/<issuerId>/plan-<nnnn>.jsonl` en el bucket del diario, escritos con `If-None-Match: *`.
   - Cada línea lleva `decisionKey`, `admissionKey`, `at`, `documentId` y `digest`.
   - Sin payloads.
6. **Cursor.** Un `cursor.json` por emisor, actualizado con `If-Match` (ETag) después de aplicar cada línea. Cada aplicación es condicional e idempotente, así que repetir la última línea tras un corte no tiene efecto.
7. **Cierre de la enumeración.** Al terminar, se repite el listado y el número de decisiones debe coincidir. Si no coincide, se aborta: la congelación no fue efectiva.
8. **Retención y permisos.**
   - `restores/` tiene una regla de ciclo de vida de 400 días y no se incluye en los resúmenes legibles. Esos resúmenes usan huellas SHA-256 truncadas.
   - Solo el `restore-orchestrator` recibe `s3:ListBucket` sobre `admissions/` y `restores/`, `s3:GetObject` sobre `admissions/*` y `s3:PutObject` sobre `restores/*`.
9. **Costo.** A 10.000 admisiones diarias y 90 días de retención hay unos 1,8 M de claves, es decir, unos 1.800 `LIST`, alrededor de 0,01 USD por ensayo, más un `GET` por decisión de la ventana. No hay costo fijo.

T5.4 incorpora además la prueba S1.

### R2 · Mecanismo de D4

Sigue vigente la regla de D4: `admissions/` se conserva al menos 90 días después del estado final, también en cierres tardíos, y nunca menos de los 35 días de PITR. Se descarta la expiración por ciclo de vida sobre las versiones actuales: deja marcadores de borrado por antigüedad de creación y oculta anchors que todavía se leen por clave.

1. **Retención en la escritura, sin peticiones extra.**
   - Los PUT condicionales de `anchor.json` y `decision.json` llevan `ObjectLockMode=GOVERNANCE` y `ObjectLockRetainUntilDate = creación + 97 días`, es decir, 90 días más 7 de gracia.
   - Requiere `s3:PutObjectRetention` en los roles que escriben en `admissions/*` y el checksum del SDK.
   - Si el estado final llega en los 7 días siguientes a la creación, el plazo ya cubre final + 90 días. Así ocurre con las admisiones abandonadas a los 15 min y con los documentos normales.
2. **`finalAt` en `HEADER`.**
   - Al alcanzar un estado fiscal terminal, la misma transición escribe `finalAt`. Se implementa en un único punto, la máquina de transiciones con su observador.
   - Los lotes usan su `closedAt` y las decisiones `ABANDONED` o `SUPERSEDED` usan su `at`.
   - No se añaden datos personales.
3. **Cierre de lote.** Al ampliar la retención del manifiesto, se amplían también `anchor.json` y `decision.json` del lote a `closedAt + 90 días`. Son 2 `PutObjectRetention` por lote, no por fila.
4. **Barrido diario de `admissions/`.** Un componente programado con concurrencia reservada 1.
   - **Candidatos.** Recorre con `ListObjectVersions` las versiones con `LastModified ≤ ahora − 96 días`. Para cada `anchor.json` candidato hace un `GetObjectRetention` y un `GetItem` fuerte del `ADMISSION#` y del `HEADER` del recurso.
   - **No final:** amplía la retención de anchor y decisión a `ahora + 30 días` y la revisa más adelante.
   - **Final con `F` conocido:** asegura `retain-until ≥ F + 90 días`. Si `F + 90 días ≤ ahora` y `retain-until < ahora`, borra con `DeleteObjectVersion` todas las versiones de `anchor.json` y `decision.json`. Es un borrado definitivo por versión, sin marcadores.
   - **Final sin `F`** (históricos anteriores a T5.13 o tabla restaurada sin `finalAt`): fija una vez `retain-until = ahora + 90 días`. Es la opción conservadora.
   - **Anchor sin decisión y con más de 1 día:** se trata como abandonado, con `F` = creación.
   - **Si falta el recurso en la tabla** (por ejemplo, tras PITR): no se borra; se amplía.
5. **Protección.**
   - La política del bucket deniega `s3:BypassGovernanceRetention` sobre `admissions/*`, igual que en `manifests/*`.
   - Solo el barrido recibe `s3:DeleteObjectVersion` sobre `admissions/*`.
6. **Réplica en `evidence`.** Su propósito es la recuperación dentro de la ventana PITR. `admissions/` tiene allí una regla de expiración de versiones actuales y no actuales a los 120 días de la creación, por encima de 97 y de 35. Las ampliaciones posteriores no se replican, y se acepta: la restauración solo necesita decisiones posteriores al punto PITR menos 5 min.
7. **Costo** a 10.000 documentos diarios:
   - unos 1.800 `LIST` diarios;
   - un `GET` de retención y una lectura fuerte por admisión cuyo plazo vence ese día;
   - `DeleteObjectVersion`, sin costo de petición;
   - 2 `PutObjectRetention` por lote.

   Del orden de 0,01 USD diarios, sin costo fijo. T5.13 registra la diferencia en §13 con fecha y precio.
8. **Lo que prueba T5.13:**
   - lote abierto más de 90 días con cierre tardío: sin expiración anticipada;
   - documento final al día 0: se borra el día 97;
   - documento atascado: ampliado, no borrado;
   - histórico sin `F`: conservado 90 días desde la primera observación;
   - recurso ausente: no se borra;
   - borrado definitivo de todas las versiones.

**P1 (T5.12), que depende de `finalAt` y va después de T5.13:**
- La admisión de una reentrega o corrección compara de forma determinista `finalAt` (o `closedAt` en filas) + 90 días con el reloj.
- Si el plazo venció, responde 409 `SOURCE_PAYLOAD_EXPIRED` aunque el objeto exista todavía. El retraso del barrido no cambia el contrato.
- Si el plazo no venció y falta el payload, responde 503 `UNAVAILABLE` con métrica de alarma: es un incidente de integridad, no una expiración.
- El replay ya resuelto se conserva.

### R3 · Orden de restauración entre DynamoDB y S3

Se adopta la opción paralela del plan con estas compuertas. S3 nunca se rebobina: es la verdad posterior al corte.

1. **T5.2 · Congelación acreditada.** Es la compuerta manual 1.
2. **En paralelo:**
   - T5.3: restauración PITR a una tabla nueva;
   - T5.4: enumeración de S3 en solo lectura, que genera los planes de R1.
3. **T5.3 · Validación de la tabla nueva:** índices, TTL, Streams, IAM, PITR y nueva generación del feed. Es la compuerta 2. Hasta aquí la tabla antigua sigue intacta y la reversión consiste en descongelar sobre ella.
4. **Admisiones y claves de negocio** en orden `at` (T5.5 y T5.6), y después referencias (T5.8).
5. **Identidad fiscal y series** (T5.7). Va después de las activaciones, porque estas encolan turnos.
6. **Entregas, supresiones C1 y C2, y reapertura del correo** (T5.9–T5.11).
7. **Cambio de los workers a la tabla nueva** con su generación y reapertura serie por serie (T5.14). Es la compuerta 3 y la última con retorno.

El tiempo de restauración de la tabla oculta el tiempo de enumeración. Cada paso registra inicio, fin y conteos en `restores/<runId>/`. El ensayo T5.15 mide RPO y RTO.

## Autorización y paralelismo

**T5.2 queda autorizada.** Crea el esqueleto del `restore-orchestrator`: `runId`, pasos reanudables, evidencia en `restores/` y compuertas manuales. Las demás tareas se apoyan en él.

| Carril | Tareas | Puede empezar |
|---|---|---|
| A · Restauración | T5.2 → (T5.3 en paralelo con T5.4) → T5.5 → T5.6 → T5.7 → T5.8 | T5.2 ya. T5.3 y T5.4 al fusionar T5.2. |
| B · Correo | T5.9 → T5.10 → T5.11 | Al fusionar T5.2, en paralelo con el carril A |
| C · Retención | T5.13 → T5.12 | T5.13 ya, en paralelo con T5.2. T5.12 al fusionar T5.13. |
| D · Cierre | T5.14 → revisión del bloque de la etapa 5 → T5.15 → T5.16 → T5.17 | Al terminar A, B y C |

- **Worktrees:** cada tarea en su propio worktree y rama, con un PR por tarea de hasta unas 700 líneas.
- **Revisiones de bloque:**
  - 5a = T5.2–T5.8;
  - 5b = T5.9–T5.13;
  - 5c = T5.14–T5.16.
- **Despliegue:** el código de la etapa 5 posterior a T5.1 no se despliega en dev hasta la revisión de su bloque. T5.1 está aprobado y puede viajar en el SHA de despliegue de la etapa 4.
- **Producción:** T5.17 requiere la revisión de la etapa aprobada y el «sí» de Francisco.

## Para Francisco

- **Etapa 4 en dev:** se reintenta el despliegue desde el merge de #122, que incluye la corrección de rutas, y se ejecutan las pruebas previas. Las condiciones están en [block-4c.md](block-4c.md#segunda-revisión-de-4c--pr-a-121-pr-b-122-y-rutas-123).
- **P-15:** queda autorizada en cuanto se cumplan sus condiciones, sin otra revisión previa. Sus resultados sí se revisan antes de cerrar #115.
- **Riesgos que vigilar:**
  - **Retraso de CloudTrail:** se mitiga con H16.
  - **Duración de PITR del ensayo:** puede ser larga. T5.15 la mide.
  - **Réplica de `admissions/`:** conserva 120 días por antigüedad, no por estado final. Se acepta, porque su función es restaurar dentro de la ventana PITR.
