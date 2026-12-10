# Despliegue de producción

El repositorio sigue en GitHub Free. Francisco usa el [despliegue manual con SSO](#despliegue-manual-con-sso). Los pasos del despachador se reservan para una futura habilitación de OIDC con protección efectiva de `master`. [Configuración de GitHub](github_settings.md)

## Verificar los claims antes de aprovisionar el rol

Ejecutar el despachador en modo de verificación desde `master`. El job ejecuta el depurador de OIDC fijado por SHA y muestra los claims decodificados. En ese modo el job de despliegue no se inicia.

```sh
gh workflow run deploy-prod-dispatch.yml \
  --repo FrancisU20/CodelabsElectronicInvoicing --ref master \
  -f build_run_id=0 -f verify_oidc=true
```

Comparar `aud`, `sub`, `job_workflow_ref` y `workflow` con la tabla de [A6](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc). Si hay una diferencia, corregir la política y su aserción CDK antes de habilitar producción. Conservar solo los claims necesarios para el registro de la verificación.

## Despachar un build

Seleccionar un ID de una ejecución de `Quality` exitosa por push a `master` después de activar la protección. Verificar que publicó el artefacto `cdk.out`. Iniciar **Deploy prod dispatch** desde `master` con ese ID y el modo de verificación desactivado. El job comprueba la rama, el origen del build, su digest y los destinos del ensamblado, publica el diff y despliega las stacks de infraestructura fiscal de `prod` a partir del mismo artefacto.

## Despliegue manual con SSO

Francisco ejecuta este procedimiento con autorización de producción e IAM Identity Center. Configurar `invoicing_run_id` con el ID de un build de `master` aprobado y usar la versión del CLI de CDK definida por `Quality`.

```bash
set -euo pipefail

: "${invoicing_run_id:?Define el ID del build de master}"
invoicing_workdir=$(mktemp -d)
invoicing_release="$invoicing_workdir/release"
bash infra/deployment/fetch_prod_assembly.sh "$invoicing_run_id" "$invoicing_release"
invoicing_assembly="$invoicing_release/cdk.out"
```

El procedimiento aplica el mismo verificador que el workflow. El script valida el build, la pertenencia del artefacto y el SHA-256 del ZIP antes de extraerlo. [API de ejecuciones de GitHub Actions](https://docs.github.com/en/rest/actions/workflow-runs) · [API de artefactos de GitHub Actions](https://docs.github.com/en/rest/actions/artifacts)

Configurar `invoicing_profile`, `invoicing_prod_account`, `invoicing_prod_region` y `invoicing_stack` desde el inventario privado. Usar el ID de una stack fiscal de `prod` y comprobar cuenta y región en la salida de `cdk list --long`.

```bash
: "${invoicing_profile:?Define el perfil SSO de producción}"
: "${invoicing_prod_account:?Define la cuenta AWS de producción}"
: "${invoicing_prod_region:?Define la región autorizada}"
: "${invoicing_stack:?Define el ID exacto de la stack autorizada}"

aws sso login --profile "$invoicing_profile"
test "$(aws sts get-caller-identity --profile "$invoicing_profile" \
  --region "$invoicing_prod_region" --query Account --output text)" = "$invoicing_prod_account"
cdk list --app "$invoicing_assembly" --long "$invoicing_stack"
cdk diff --app "$invoicing_assembly" --exclusively --profile "$invoicing_profile" \
  --method template "$invoicing_stack" 2>&1 | tee "$invoicing_workdir/cdk-diff.txt"
```

Conservar el diff con el ID del build, el commit y el digest. Después de aprobar el diff, desplegar ese mismo ensamblado con el rol de ejecución de CloudFormation del bootstrap de la cuenta.

```bash
execution_role="arn:aws:iam::$invoicing_prod_account:role/cdk-hnb659fds-cfn-exec-role-$invoicing_prod_account-$invoicing_prod_region"
cdk deploy --app "$invoicing_assembly" --exclusively --profile "$invoicing_profile" \
  --role-arn "$execution_role" --require-approval any-change "$invoicing_stack"
```

Registrar el resultado de CloudFormation junto con el registro de aprobación. `--app` conserva el ensamblado verificado y `--exclusively` limita la operación a la stack elegida. [CDK diff](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-diff.html) · [CDK deploy](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-deploy.html)
