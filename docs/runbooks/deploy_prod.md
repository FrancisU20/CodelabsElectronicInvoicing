# Despliegue de producción

El repositorio sigue en GitHub Free. Francisco usa el [despliegue manual con SSO](#despliegue-manual-con-sso). El despachador OIDC requiere su aprovisionamiento y habilitación explícitos. [Configuración de GitHub](github_settings.md)

## Verificar los claims antes de aprovisionar el rol

Ejecutar el despachador en modo de verificación desde `master`. El job ejecuta el depurador de OIDC fijado por SHA y muestra los claims decodificados. En ese modo el job de despliegue no se inicia.

```sh
gh workflow run deploy-prod-dispatch.yml \
  --repo FrancisU20/CodelabsElectronicInvoicing --ref master \
  -f build_run_id=0 -f verify_oidc=true
```

Comparar `aud`, `sub`, `job_workflow_ref` y `workflow` con la tabla de [A6](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc). Si hay una diferencia, corregir la política y su aserción CDK antes de habilitar producción. Conservar solo los claims necesarios para el registro de la verificación.

## Despachar un build

Seleccionar una ejecución exitosa de `Quality` por push al HEAD actual de `master`, que debe ser el commit de fusión del PR aprobado. Verificar que publicó `cdk.out`. Con OIDC habilitado, iniciar **Deploy prod dispatch** desde `master` con ese ID y el modo de verificación desactivado. El job coteja el SHA con la revisión del dispatcher, el HEAD y el PR, valida el digest y los destinos, y publica el diff. Antes de desplegar el mismo ensamblado vuelve a consultar el HEAD. Si `master` avanzó, elegir el nuevo build aprobado y despachar de nuevo.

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

El procedimiento aplica el mismo verificador de build, HEAD actual, commit de fusión del PR, pertenencia del artefacto y SHA-256 del ZIP antes de extraerlo. Tras aprobar el diff y antes de ejecutar CDK, cotejar que el SHA que informó el verificador siga siendo el HEAD de `master`. [API de ejecuciones de GitHub Actions](https://docs.github.com/en/rest/actions/workflow-runs) · [API de artefactos de GitHub Actions](https://docs.github.com/en/rest/actions/artifacts)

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

Conservar el diff con el ID del build, el commit y el digest. Para la base productiva, completar primero la [importación de claves y comprobación del ejecutor exclusivo](production_foundation.md). Repetir el diferencial tras la importación y aprobar únicamente las once altas restantes sobre el mismo paquete. El siguiente selector admite solo identificadores completos. Stage 2 productivo sigue fuera de este procedimiento.

```bash
case "$invoicing_stack" in
  ProdStage/invoicing-production-foundation)
    execution_role="arn:aws:iam::$invoicing_prod_account:role/InvoicingProductionFoundationExecution"
    production_stage="$invoicing_assembly/assembly-ProdStage"
    template_file=$(jq -er '
      [.artifacts[] | select(.type == "aws:cloudformation:stack"
        and .properties.stackName == "invoicing-production-foundation")]
      | select(length == 1) | .[0].properties.templateFile
      | select(test("^ProdStageinvoicingproductionfoundation[A-F0-9]{8}[.]template[.]json$"))
    ' "$production_stage/manifest.json")
    template_path="$production_stage/$template_file"
    test -s "$template_path" && test "$(wc -c < "$template_path")" -le 51200 || exit 1
    aws cloudformation create-change-set --profile "$invoicing_profile" --region "$invoicing_prod_region" \
      --stack-name invoicing-production-foundation --change-set-type UPDATE \
      --change-set-name "production-foundation-$invoicing_run_id" \
      --role-arn "$execution_role" --capabilities CAPABILITY_NAMED_IAM \
      --template-body "file://$template_path"
    ;;
  ProdStage/invoicing-certification-foundation|ProdStage/invoicing-certification-stage2)
    execution_role="arn:aws:iam::$invoicing_prod_account:role/cdk-hnb659fds-cfn-exec-role-$invoicing_prod_account-$invoicing_prod_region"
    cdk deploy --app "$invoicing_assembly" --exclusively --profile "$invoicing_profile" \
      --role-arn "$execution_role" --require-approval any-change "$invoicing_stack"
    ;;
  *) exit 1 ;;
esac
```

Para la base productiva el comando solo prepara el conjunto UPDATE. Esperar CREATE_COMPLETE y verificar mediante DescribeChangeSet el ARN, la pila y las once altas exactas. Comprobar el rol que consta en la solicitud autorizada y en DescribeStacks. Cotejar la plantilla original del conjunto con la del paquete. Antes de autorizar y ejecutar ese ARN concreto, reconfirmar HEAD, digest, identidad y protección contra eliminación. Si la plantilla supera los [51.200 bytes de TemplateBody](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_CreateChangeSet.html), detener la maniobra sin publicar en el depósito compartido.

Registrar el resultado de CloudFormation junto con el registro de aprobación. `--app` conserva el ensamblado verificado y `--exclusively` limita la operación a la stack elegida. [CDK diff](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-diff.html) · [CDK deploy](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-deploy.html)

## Piloto interactivo en Celcer

El [ADR 013](../architecture/decisions/dev_celcer.md) traslada esta operación al [procedimiento de dev](dev_celcer.md). Queda retirado el procedimiento del piloto de certificación en la cuenta productiva.
