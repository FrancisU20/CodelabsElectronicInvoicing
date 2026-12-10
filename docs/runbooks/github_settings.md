# Protección de master para despliegues de producción

Francisco habilita GitHub Pro y la protección de `master` en este repositorio privado antes de aprovisionar el rol `GithubDeployProd`. El flujo permanece deshabilitado hasta completar estas comprobaciones. [Disponibilidad de la protección de ramas](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

## Configurar el ruleset

1. En **Settings → Rules → Rulesets**, crear un ruleset de rama activo cuyo único destino sea `refs/heads/master`.
2. Activar **Require a pull request before merging** y **Block force pushes**. Mantener vacía la lista de excepciones, incluidos administradores, aplicaciones y llaves de despliegue.
3. Verificar que las reglas efectivas incluyen `pull_request` y `non_fast_forward`. El despliegue comprueba ambos tipos antes de solicitar credenciales. [Rulesets de repositorio](https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch)

```sh
gh api repos/FrancisU20/CodelabsElectronicInvoicing/rules/branches/master
gh api repos/FrancisU20/CodelabsElectronicInvoicing/actions/oidc/customization/sub
```

La segunda consulta debe mostrar `use_default: true`, `use_immutable_subject: true` y el prefijo `repo:FrancisU20@97714806/CodelabsElectronicInvoicing@1490581780`. La política usa `job_workflow_ref` como condición independiente de IAM. [Configuración OIDC de repositorios](https://docs.github.com/en/rest/actions/oidc) · [Claims de IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html)

## Habilitar producción

1. Configurar `INVOICING_CDK_TARGETS` a partir de [la plantilla de cuentas y regiones](../../infra/targets.example.json) y de los ARN de claves obtenidos al aprovisionar `EvidenceStage`. Los números de cuenta de ejemplo se reservan para synth y pruebas.
2. Ejecutar el modo de verificación de claims documentado en [despliegue de producción](deploy_prod.md). Comparar los cuatro valores con [A6](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc).
3. Tras confirmar el ruleset sin excepciones, el resultado de los claims y el alcance de las políticas de bootstrap, aprovisionar el rol de producción de acuerdo con [el runbook de cuentas](accounts.md). Activar `INVOICING_PROD_DEPLOY_ENABLED` con valor `true` para autorizar el despachador.
