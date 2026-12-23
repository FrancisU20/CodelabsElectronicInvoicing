# Despliegue de producción

El repositorio sigue en GitHub Free. Francisco usa el [despliegue manual con SSO](#despliegue-manual-con-sso). El despachador de GitHub solo verifica identidad o build. [Configuración de GitHub](github_settings.md)

## Verificar los claims antes de aprovisionar el rol

Ejecutar el despachador en modo de verificación desde `master`. El job ejecuta el depurador de OIDC fijado por SHA y muestra los claims decodificados. No se solicitan credenciales de AWS.

```sh
gh workflow run deploy-prod-dispatch.yml \
  --repo FrancisU20/CodelabsElectronicInvoicing --ref master \
  -f build_run_id=0 -f verify_oidc=true
```

Comparar `aud`, `sub`, `job_workflow_ref` y `workflow` con la tabla de [A6](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc). Si hay una diferencia, corregir la política y su aserción CDK antes de habilitar producción. Conservar solo los claims necesarios para el registro de la verificación.

## Despachar un build

Seleccionar una ejecución exitosa de Quality por push al HEAD actual de master. Con el ID de ese build y `verify_oidc=false`, el despachador comprueba la procedencia, el digest, la fusión y la vigencia del SHA. El despliegue requiere la operación manual independiente descrita a continuación.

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

Configurar `invoicing_profile`, `invoicing_prod_account`, `invoicing_prod_region` y `invoicing_stack` desde el inventario privado. Usar exclusivamente `ProdStage/invoicing-production-foundation` para esta operación y comprobar cuenta y región en la salida de `cdk list --long`.

```bash
: "${invoicing_profile:?Define el perfil SSO de producción}"
: "${invoicing_prod_account:?Define la cuenta AWS de producción}"
: "${invoicing_prod_region:?Define la región autorizada}"
: "${invoicing_stack:?Define el ID exacto de la stack autorizada}"

test "$invoicing_stack" = "ProdStage/invoicing-production-foundation"
test "$invoicing_profile" = "codelabs-invoicing-prod"
test "$invoicing_prod_region" = "us-east-1"
aws sso login --profile "$invoicing_profile"
test "$(aws sts get-caller-identity --profile "$invoicing_profile" \
  --region "$invoicing_prod_region" --query Account --output text)" = "$invoicing_prod_account"
cdk list --app "$invoicing_assembly" --long "$invoicing_stack"
cdk diff --app "$invoicing_assembly" --exclusively --profile "$invoicing_profile" \
  --method template "$invoicing_stack" 2>&1 | tee "$invoicing_workdir/cdk-diff.txt"
```

Conservar el diff con el ID del build, el commit y el digest. Las instrucciones que siguen cubren exclusivamente el alta inicial. Si la base ya está instalada, detenerse aquí. No repetir la importación ni las once altas. Para una modificación, exigir un diferencial y una autorización específicos. En una instalación inicial, completar primero la [importación de claves y comprobación del ejecutor exclusivo](production_foundation.md). Repetir el diferencial tras la importación y aprobar únicamente las once altas restantes sobre el mismo paquete. El siguiente selector admite solo identificadores completos. Stage 2 productivo sigue fuera de este procedimiento. No sustituir el [perfil privado del piloto](../architecture/decisions/production_pilot.md) por el ensamblado general. La excepción de instalación no autoriza una actualización ni la emisión.

```bash
case "$invoicing_stack" in
  ProdStage/invoicing-production-foundation)
    execution_role="arn:aws:iam::$invoicing_prod_account:role/InvoicingProductionFoundationExecution"
    production_stage="$invoicing_assembly/assembly-ProdStage"
    template_file=$(jq -er '
      [.artifacts[] | select(.type == "aws:cloudformation:stack")]
      | select(map(.properties.stackName) | sort == [
          "invoicing-prod-oidc", "invoicing-production-foundation", "invoicing-production-stage2"
        ])
      | map(select(.properties.stackName == "invoicing-production-foundation"))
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
  *) exit 1 ;;
esac
```

Para la base productiva el comando solo prepara el conjunto UPDATE. Esperar CREATE_COMPLETE y verificar mediante DescribeChangeSet el ARN, la pila y las once altas exactas. Comprobar el rol que consta en la solicitud autorizada y en DescribeStacks. Cotejar la plantilla original del conjunto con la del paquete. Antes de autorizar y ejecutar ese ARN concreto, reconfirmar HEAD, digest, identidad y protección contra eliminación. Si la plantilla supera los [51.200 bytes de TemplateBody](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_CreateChangeSet.html), detener la maniobra sin publicar en el depósito compartido.

Registrar el resultado de CloudFormation junto con el registro de aprobación. Rechazar paquetes que incluyan pilas de certificación en ProdStage. [CDK diff](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-diff.html) · [CDK deploy](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-deploy.html)

## Cambiar la modalidad de una serie

Operación administrativa para una serie de cualquier tipo, inicializada y sin uso. Requiere autorización expresa del titular para la cuenta y la serie. No abre la emisión.

1. Verificar por STS la cuenta y que las funciones usen el paquete aprobado. Confirmar el ingreso cerrado, es decir, la API sin ruta de emisión, el conector sin concesión del emisor y el perfil sin generación fiscal. Confirmar colas y DLQ vacías. Si la API admitía escrituras, cerrar el acceso y esperar al menos el mayor plazo de ejecución de los escritores.
2. Leer con consistencia fuerte la partición de la serie. Exigir un único registro `COUNTER` con el corte aprobado, siguiente número igual a corte más uno, versión cero, sin congelar, sin turno ni hueco. Exigir ausencia de `NUMBER#`, `GRANT#` y cabeceras con ese `seriesKey`. Exigir cero versiones y marcadores de borrado en `claim/` desde el siguiente número. En un reintento o una reversión también se espera `NUMBERING`. Detener la operación ante cualquier diferencia.
3. Registrar la autorización en el inventario privado con una referencia opaca. Invocar `initialize-series` con los mismos `seriesKey`, `cutSequential`, `cutDate` y `cutEvidence` del alta, más `operation=change_numbering`, `numberingMode=AUTOMATIC` y `authorization` con esa referencia. El resultado `changed=true` confirma el cambio. Repetir la misma invocación devuelve `changed=false`. `SERIES_NUMBERING_LOCKED` indica uso previo, otro corte, otra referencia o una escritura concurrente. No se escribió nada. Repetir el inventario antes de otro intento. `SERIES_NUMBERING_REVIEW_REQUIRED` indica que la modalidad cambió y que apareció una reserva durante el cambio. Mantener el ingreso cerrado y conciliar ese documento antes de cualquier otra operación.
4. Repetir el inventario. Exigir `COUNTER` con el mismo corte y siguiente número, `numberingMode=AUTOMATIC` y `NUMBERING` con la referencia. Mantener el ingreso cerrado si aparece otra diferencia.
5. Registrar la hora UTC del cambio. Antes de abrir la emisión, esperar a que `LatestRestorableDateTime` de la tabla la supere. No restaurar a un punto anterior una serie que ya emitió en la modalidad nueva. La conciliación rechaza esa copia con `Incompatible restored numbering mode` y el contador congelado impide repetir el cambio.

Para volver antes de la primera reserva, repetir los pasos con `numberingMode=EXTERNAL` y otra referencia. Tras la primera reserva no hay retorno de modalidad. Pausar el acceso y conciliar. No borrar ni recrear el contador. No instalar un paquete anterior a la numeración automática mientras exista una serie en esa modalidad.

## Piloto interactivo en Celcer

El [ADR 013](../architecture/decisions/dev_celcer.md) traslada esta operación al [procedimiento de dev](dev_celcer.md). Queda retirado el procedimiento del piloto de certificación en la cuenta productiva.
