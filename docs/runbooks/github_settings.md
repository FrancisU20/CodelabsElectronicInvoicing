# Barrera de despliegue de producción

El repositorio privado sigue en GitHub Free. Francisco despliega mediante el [procedimiento manual con SSO](deploy_prod.md#despliegue-manual-con-sso) mientras el rol OIDC y `INVOICING_PROD_DEPLOY_ENABLED` estén pendientes de habilitación.

## Comprobar la procedencia del build

1. Confirmar que solo Francisco tiene escritura en el repositorio. GitHub Free privado permite pushes directos y forzados.
2. Fusionar el PR aprobado hacia `master` y elegir el build de `Quality` terminado con éxito por ese push. El SHA debe coincidir con el HEAD actual y con `merge_commit_sha` de un PR fusionado a `master` de este repositorio.
3. Comprobar que el build publicó `cdk.out`. El verificador valida su origen y digest. En OIDC también exige que el dispatcher tenga el mismo SHA y vuelve a consultar `master` antes del despliegue.

```sh
repo=FrancisU20/CodelabsElectronicInvoicing
master_sha=$(gh api "repos/$repo/git/ref/heads/master" --jq .object.sha)
gh api --paginate "repos/$repo/commits/$master_sha/pulls" --jq '.[] | {number, base: .base.ref, merged_at, merge_commit_sha}'
gh api "repos/$repo/actions/oidc/customization/sub"
```

La consulta OIDC debe mostrar `use_default: true`, `use_immutable_subject: true` y el prefijo `repo:FrancisU20@97714806/CodelabsElectronicInvoicing@1490581780`. La política usa `job_workflow_ref` como condición independiente de IAM. [Configuración OIDC de repositorios](https://docs.github.com/en/rest/actions/oidc) · [PR asociados a un commit](https://docs.github.com/en/rest/commits/commits#list-pull-requests-associated-with-a-commit) · [Claims de IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html)

## Preparar el ensamblado de producción

Seguir el [orden de aprovisionamiento de T0.4](accounts.md#orden-de-aprovisionamiento-de-t04). Configurar `INVOICING_CDK_TARGETS` con [la plantilla de cuentas y regiones](../../infra/targets.example.json) y los ARN definitivos de `EvidenceStage` en `us-east-1`. Reservar los números de cuenta de ejemplo para synth y pruebas. Quality publica el ensamblado de `master` que usa el procedimiento manual.
