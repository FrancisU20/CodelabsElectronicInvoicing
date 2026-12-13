# Anexo 02 · Especificaciones de infraestructura

Este anexo precisa [la arquitectura v3.4](ARCHITECTURE_v3_4.md) para la infraestructura base.

## A6 · Despliegue de producción con OIDC

El repositorio privado permanece en GitHub Free. Francisco despliega en `prod` con su perfil SSO mediante el [procedimiento manual](../runbooks/deploy_prod.md#despliegue-manual-con-sso). `ProdStage/invoicing-prod-oidc` queda sin aprovisionar e `INVOICING_PROD_DEPLOY_ENABLED` queda sin definir.

La barrera OIDC es compatible con GitHub Free privado. Exige `INVOICING_PROD_DEPLOY_ENABLED=true`, una ejecución exitosa de `Quality` originada por push a `master`, y que su SHA sea a la vez el del dispatcher, el HEAD actual de `master` y el `merge_commit_sha` de un PR fusionado a `master` de este repositorio. El job vuelve a leer el HEAD antes de ejecutar CDK. El token de GitHub usa solo `actions: read`, `contents: read` y `pull-requests: read`. La emisión del token OIDC conserva el permiso específico `id-token: write`.

GitHub Free privado no impide pushes directos ni forzados. La evidencia de PR acredita el commit, y un SHA previamente fusionado puede volver a ser HEAD tras un push forzado y pasar si tiene un build válido. Quien tenga escritura en `master` también puede modificar el workflow bajo el mismo trust de AWS. Tampoco hay un bloqueo atómico del ref entre la última lectura y CDK. Las mitigaciones son el control de procedencia y vigencia, el trust de AWS fijado a `master` y la escritura exclusiva de Francisco. La [configuración de GitHub](../runbooks/github_settings.md) documenta las comprobaciones.

`deploy-prod-dispatch.yml` se ejecuta mediante `workflow_dispatch` y llama a `deploy-prod.yml`. El workflow reutilizable comprueba el evento manual, `refs/heads/master` y la ruta exacta del despachador antes de solicitar credenciales.

| Condición de `GithubDeployProd` | Valor exacto con `StringEquals` |
|---|---|
| `token.actions.githubusercontent.com:aud` | `sts.amazonaws.com` |
| `token.actions.githubusercontent.com:sub` | `repo:FrancisU20@97714806/CodelabsElectronicInvoicing@1490581780:ref:refs/heads/master` |
| `token.actions.githubusercontent.com:job_workflow_ref` | `FrancisU20/CodelabsElectronicInvoicing/.github/workflows/deploy-prod.yml@refs/heads/master` |
| `token.actions.githubusercontent.com:workflow` | `Deploy prod dispatch` |

CI normal carece de acceso al rol de producción. La cuenta `evidence` queda sin OIDC. El sujeto conserva los IDs inmutables y el workflow reutilizable usa `job_workflow_ref` como condición independiente. Antes de aprovisionar el rol OIDC, Francisco comprueba los claims con el modo de verificación del despachador. [Claims de IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html) · [OIDC en workflows reutilizables](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-with-reusable-workflows)

El despachador OIDC recibe el ID del build de `master`. El workflow y el procedimiento SSO usan el mismo verificador de ejecución, HEAD, fusión del PR y digest de `cdk.out`. El workflow publica el `cdk diff` en el resumen y despliega el mismo ensamblado.

## Índice de vencimientos

| Elemento | Contrato |
|---|---|
| Inventario | Un índice, `GSI_DUE`, compartido por intenciones y admisiones pendientes. |
| Clave de partición | `dueShard` (S) con formato `DUE#<fiscalEnvironment>#<00–15>`. |
| Clave de orden | `dueAt` (N) en milisegundos UTC desde la época UNIX. |
| Shard | `int(sha256(identifier).hexdigest()[:8], 16) % 16`. Usar `intentId` para intenciones y `admissionKey` para admisiones. Cambiar el reparto requiere migración. |
| Proyección | `KEYS_ONLY`. |
| Admisiones | La reserva indexa `ADMISSION#…/STATE` con `dueAt` igual al instante de reserva más 15 min. La activación o el abandono eliminan ambos atributos en su transacción. |
| Intenciones | La intención conserva ambos atributos mientras esté pendiente de publicar o completar. La transacción que marca `DONE` elimina ambos. |

El `reconciler` consulta de forma paginada los 16 shards de su ambiente con `dueAt <= now`. El índice disperso tiene consistencia eventual. El prefijo `ADMISSION#` de `PK` identifica una admisión y `INTENT#` de `SK` identifica una intención. El reconciliador registra e ignora claves desconocidas y sigue con la página.

Antes de actuar, releer el ítem base con lectura fuerte. Para admisiones exigir `PENDING` y `dueAt <= now`, y resolver la decisión inmutable antes de liberar o activar. Para intenciones verificar de nuevo estado y vencimiento, y escribir con condición de versión. La extensión a barreras de supresión y entregas inciertas se decide en sus tareas.

## Estado operativo del control de correo

El parámetro `/invoicing/<env>/email/control` de §10.4 se inicializa una vez mediante el [runbook de cuentas](../runbooks/accounts.md#crear-el-control-de-correo). CloudFormation no administra el parámetro. Las restauraciones y los cambios de proveedor modifican el estado operativo en SSM y conservan la progresión de `ingressGeneration`.

## Simuladores de `dev` (T0.6)

`DevStage/invoicing-dev-simulators` contiene el adaptador SOAP sintético y el simulador de correo. El SRI simulado expone las dos operaciones SOAP en una URL Lambda `AWS_IAM`. `DevDispatcherAuth` firma con SigV4 solo hacia la URL de `dev` configurada. El control de escenarios y el envío de correo se invocan directamente con IAM. La stack se despliega mediante un rol de CloudFormation propio. `GithubDeployDev` conserva su alcance anterior.

`invoicing-dev-simulators` es la tabla de los simuladores. El SRI usa `ISSUER#<ruc>` con RUC sintético, y correo usa `RUN#<runId>` con destinatarios `simulator.invalid`. La recepción se escribe condicionalmente antes de responder o perder la respuesta. Los intentos de correo aceptados se registran antes de responder `ACCEPTED` o `SERVER_ERROR`. La tabla tiene TTL de siete días y guarda claves, resultados y datos de prueba.

Los escenarios y el orden de los eventos se controlan desde la prueba. Correo produce fixtures de SES dentro de un sobre SNS y de Brevo como webhook, con `deliveryAttemptId` y ambiente. T2.8 conectará esos eventos al ingreso de correo. El [reporte T0.6](../reports/T0.6.md) documenta las operaciones disponibles.
