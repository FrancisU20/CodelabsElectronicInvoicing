# Revisión T0 · Verificación operativa de la etapa 0

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

> Nota de vigencia. Las referencias históricas a GitHub Pro o a la protección de `master` quedaron sustituidas por la [barrera de despliegue de A6](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc).

**Dictamen:** Cambios requeridos
**Commit revisado:** `8593a10` (PR #11, borrador hacia `dev`)

## Verificación ejecutada

- El PR solo agrega `docs/reports/T0-operations.md`. Quality terminó en `SUCCESS` sobre `8593a10`.
- Leí la política `p-qh4vpgaw` en modo lectura desde la cuenta de administración (`organizations describe-policy` y `list-targets-for-policy`). Se llama `region-guard` y su descripción es "Regional services only in us-east-1". Está adjunta a la OU `Workloads`, donde quedaron las tres cuentas nuevas. Niega toda acción fuera de `us-east-1` salvo una lista de servicios globales (`iam:*`, `kms:*`, `sts:*`, `organizations:*`, `cloudfront:*`, `route53:*` y otros). `cloudformation`, `s3`, `ssm` y `dynamodb` no figuran en la lista.
- Contrasté el reporte con `infra/app.py`, `infra/settings.py`, `infra/bootstrap_policy.py`, `docs/runbooks/accounts.md`, `docs/runbooks/github_settings.md`, el Anexo 02 y la arquitectura §1.1, §13 y §15.

## Hallazgos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 1 | Bloqueante | `infra/targets.example.json:6` · `docs/runbooks/accounts.md:17` | La región de `evidence` (`us-west-2`) choca con `region-guard`. Ninguna stack de `evidence` puede existir fuera de `us-east-1`. Además, la réplica desde `prod` (`us-east-1`) escribe en buckets de la otra región con un rol de `prod`, que también está en `Workloads`. Una excepción solo para la cuenta `evidence` podría no bastar; hay que verificarlo antes de elegir esa vía. La arquitectura deja abierta la región de `evidence` (§13, líneas 738 y 747; §15, línea 794), y el código acepta la misma región: `Targets` no exige regiones distintas, y los nombres de bucket llevan cuenta y región. | Requiere decisión de Francisco (ver propuesta). Con la opción recomendada, `evidenceRegion = "us-east-1"`: (a) regenerar la política con `uv run --locked python -m infra.bootstrap_policy <evidence> us-east-1 evidence` y publicarla como nueva versión predeterminada de `InvoicingCdkExecution` con `aws iam create-policy-version --set-as-default`, porque la versión actual contiene ARN de `us-west-2`; (b) ejecutar `cdk bootstrap` de `evidence` en `us-east-1`; (c) cambiar `evidenceRegion` y los dos ARN de ejemplo a `us-east-1` en `infra/targets.example.json`; (d) en `accounts.md`, agregar que la OU `Workloads` solo admite `us-east-1` por `region-guard`. | `test_prod_replicates_to_same_region_evidence`, en `tests/unit/infrastructure/test_foundations.py`. Con `evidence_region="us-east-1"`, el destino de réplica es `invoicing-production-fiscal-333333333333-us-east-1` y la clave de réplica usa `kms:ViaService = s3.us-east-1.amazonaws.com`. |
| 2 | Mayor | `docs/reports/T0-operations.md:24` | El reporte afirma que el orden de operación exige desplegar `invoicing-evidence` antes de las stacks de `dev`. Es falso. `DevStage` no tiene destino de réplica (`infra/app.py:20-22`, `FoundationTarget` sin `ReplicationTarget`), y `accounts.md:92` solo pide el bootstrap de `dev`. Detenerse ante un `AccessDenied` inesperado fue correcto, pero el reporte atribuye el bloqueo de `dev` a una dependencia que no existe. | Reescribir la fila: "`invoicing-dev-foundation`, `invoicing-dev-oidc`, `invoicing-dev-simulators`: pendientes de autorización. No dependen de `evidence`". Con autorización de Francisco, desplegar `dev`, crear el control de correo `/invoicing/dev/email/control` y ejecutar las pruebas a–e y g sin esperar a `evidence`. La prueba f puede comprobar ya que `GithubDeployDev` no asume roles en `prod` ni en `evidence`, porque las cuentas existen. | Las filas a–g del reporte con resultado real sobre `dev`. |
| 3 | Mayor | `docs/architecture/ADDENDUM_02_infra_specs.md:7` · `docs/runbooks/github_settings.md:3` · `docs/runbooks/accounts.md:83,87-88,90` | Los tres documentos exigen GitHub Pro antes del rol de producción. Francisco decidió mantener GitHub Free, y el propio reporte lo registra (línea 15). La decisión no consta en la arquitectura, así que el orden de aprovisionamiento sigue pidiendo pasos que no se ejecutarán: 1, 5, 6 y 8. | Requiere decisión de Francisco (ver propuesta). Mientras tanto, en `accounts.md` §Orden, marcar los pasos 1, 5, 6 y 8 como "suspendidos: el repositorio sigue en GitHub Free; A6 pendiente de nueva decisión". En `github_settings.md:3`, indicar que el flujo `GithubDeployProd` permanece deshabilitado por esa decisión. | No aplica; es documental. |
| 4 | Menor | `docs/runbooks/accounts.md:5-10` | El runbook usa solo nombres lógicos (`dev`, `prod`, `evidence`). El reporte usa los nombres reales de Organizations. Falta la correspondencia. | Agregar a la tabla la columna "Nombre en Organizations", con `codelabs-invoicing-dev`, `codelabs-invoicing-prod` y `codelabs-invoicing-evidence`. En el paso 2, documentar el patrón de correo `aws-codelabs-invoicing-<cuenta>@<dominio corporativo>` sin el dominio, y la OU `Workloads`. Sin IDs de cuenta. | No aplica. |
| 5 | Menor | `docs/reports/T0-operations.md:15` | "El renombrado de cuentas existentes se gestiona fuera de esta tarea" quedó desactualizado: el renombrado terminó el 10 de diciembre de 2026. Además, no afecta a este repositorio. | Eliminar la oración. | No aplica. |
| 6 | Menor | `docs/reports/T0-operations.md:40` | El reporte dice que faltan los dos XML, el XSD 2.1.0 y el `.p12`. El mensaje de entrega dice que faltan solo la carpeta local y el nombre del `.p12`. | Dejar en el reporte la lista real de lo que falta, la misma que se pide a Francisco. | No aplica. |
| 7 | Menor | `docs/IMPLEMENTATION_PLAN.md:28` | El plan dice "Francisco despliega `dev` y `evidence`". El bootstrap lo ejecutó Codex con el perfil SSO de Francisco. | Cambiar a "Francisco autoriza cada operación en AWS de `dev` y `evidence`; Codex la ejecuta con su perfil SSO". | No aplica. |

## Respuestas a las preguntas del reporte

El reporte no trae preguntas para el arquitecto. Sobre lo que plantea el mensaje de entrega:

- **T2.1 con fakes.** Se mantiene: el bloqueo de `evidence` no la afecta.
- **`dev`.** Puede continuar ya, con autorización de Francisco (hallazgo 2).
- **`celcer`.** Depende solo de los datos locales de Francisco.

## Propuestas de cambio de arquitectura

1. **Región de `evidence` (cierra el `[COT]` de §13 y §15).** Recomiendo `us-east-1`:
   - Es lo que permite la organización.
   - Coincide con ADR 012 ("Una región") y §12 ("Una región escritora").
   - Elimina la transferencia entre regiones (§13, línea 738).
   - La protección de las réplicas se apoya en la cuenta separada y en Object Lock, no en la región.
   - Se pierde la custodia ante la caída de una región completa, un riesgo que §12 ya acepta para la escritura.

   La alternativa es modificar `region-guard` para permitir `us-west-2` en la cuenta `evidence` y en el rol de réplica de `prod`. Exige verificar cómo evalúa la SCP la réplica entre regiones, y mantener a mano una política que no vive en ningún repositorio.
2. **A6 con GitHub Free.** Hay que registrar la decisión y su consecuencia. Propuesta:
   - Los despliegues de `prod` se hacen con el [procedimiento manual](../runbooks/deploy_prod.md), con el perfil SSO de Francisco.
   - `ProdStage/invoicing-prod-oidc` no se aprovisiona.
   - `INVOICING_PROD_DEPLOY_ENABLED` queda sin definir.
   - A6 conserva el diseño OIDC para cuando haya protección de `master`.

## Para Francisco

1. Decidir la región de `evidence`. Con `us-east-1`, Codex aplica los pasos (a) a (d) del hallazgo 1 y despliega `EvidenceStage`. Antes no hay que borrar nada: en `us-west-2` no se creó ninguna stack, y la política IAM es global.
2. Decidir cómo queda A6 con GitHub Free. Esa decisión cierra el hallazgo 3.
3. Autorizar a Codex a continuar con `dev` sin esperar a `evidence`: stacks, control de correo y pruebas a–g.
4. Pasar a Codex la carpeta local y el nombre del `.p12` para `celcer`. La contraseña la escribes tú.

---

# Segunda revisión · `79e1baf`

**Dictamen:** Cambios menores
**Commits revisados:** `a0d631d` (correcciones del dictamen anterior y operación en AWS) y `79e1baf` (`prepare`)

## Verificación ejecutada

- Ruff y formato limpios. `mypy src infra simulators tests`, el mismo alcance que Quality, sin errores. 134 pruebas pasaron.
- `mypy --strict --explicit-package-bases` sobre `tools/spike_sign_and_send.py` y `tools/xades_spike/certification_invoice.py`: sin errores.
- `prepare` con un RUC sintético, contra el XSD oficial 2.1.0, con salida fuera del repositorio:
  - sin RIMPE: válido;
  - `--rimpe entrepreneur`: válido;
  - `--vat 0 --accounting-required`: válido;
  - `--rimpe popular`: `DocumentInvalid`, como declara el reporte;
  - un RUC de tres dígitos: `ValueError` de `AccessKey`.
- En AWS, solo lectura con los perfiles de cada cuenta:
  - `dev`: `CDKToolkit`, `invoicing-dev-foundation`, `invoicing-dev-oidc` e `invoicing-dev-simulators` en `CREATE_COMPLETE`, con protección contra terminación;
  - `evidence`: `CDKToolkit` e `invoicing-evidence` en `us-east-1`, en `CREATE_COMPLETE` y con protección;
  - `/invoicing/dev/email/control` en versión 1, con modo `OPEN` y los dos proveedores deshabilitados.

## Hallazgos anteriores

| # | Estado | Evidencia |
|---|---|---|
| 1 | Resuelto | `evidenceRegion` en `us-east-1`. `test_prod_replicates_to_same_region_evidence` verifica el bucket de destino y la condición `kms:ViaService`. `accounts.md` documenta `region-guard`. §13 y §15 cierran la región. |
| 2 | Resuelto | `DevStage` se desplegó antes de `evidence`, y el reporte lo registra. Las pruebas a–g tienen resultado. |
| 3 | Resuelto | A6, `github_settings.md`, `deploy_prod.md` y `accounts.md` registran GitHub Free y el despliegue manual con SSO. Los pasos OIDC figuran como suspendidos. |
| 4 | Resuelto | `accounts.md` incluye los nombres en Organizations, el patrón de correo y la OU, sin IDs. |
| 5 | Resuelto | La oración del renombrado ya no está en el reporte. |
| 6 | Resuelto en `a0d631d`; desactualizado otra vez por `79e1baf` | Ver el hallazgo 8. |
| 7 | Resuelto | `IMPLEMENTATION_PLAN.md:28`. |

## Hallazgos nuevos

| # | Severidad | Archivo:línea | Problema | Corrección exacta | Prueba que debe demostrarlo |
|---|---|---|---|---|---|
| 8 | Menor | `docs/reports/T0-operations.md`, sección `celcer` | Sigue diciendo "Python y Java siguen pendientes. Falta la carpeta local y el nombre del archivo `.p12`". Con `79e1baf`, el flujo es solo Python, `prepare` genera la factura y la carpeta privada ya tiene los XSD. | Reemplazar por: "`prepare` genera la factura de certificación. Falta que Francisco ejecute prepare → sign --send → authorize con Python. Java queda para después del resultado de Python." | No aplica. |

## Respuestas a lo que plantea la entrega

- **Negocio popular y XSD.** `contribuyenteRimpe` es opcional en el XSD 2.1.0 (`minOccurs="0"`). La prueba de `celcer` mide la aceptación de la firma XAdES. Para ese fin, conviene enviar sin `--rimpe` y dejar la leyenda fuera de esa variable. No se conoce un XSD oficial que la admita.
- **La leyenda en el producto.** La divergencia entre la ficha v2.34 (Anexo 22) y el XSD publicado afecta a los emisores de negocio popular y debe resolverse antes de T2.4. Propuesta: después del `AUTORIZADO` de Python, enviar una segunda factura con la leyenda de negocio popular. Se valida localmente con una copia privada del XSD que admita ambas leyendas, para observar si `celcer` la acepta o devuelve un error de estructura. El resultado se registra en §15.
- **Alcance de mypy en Quality.** `quality.yml:36` no incluye `tools/`. Es preexistente y no bloquea, porque `tools/` es un experimento local, pero el tipado de los spikes no queda protegido en CI.

## Para Francisco

Ejecutar el flujo de T0.5 sin `--rimpe` y con `obligadoContabilidad` en `NO`, que es el valor por defecto. Compartir solo los estados y códigos. Con `AUTORIZADO`, la etapa 0 queda lista para el cierre formal.
