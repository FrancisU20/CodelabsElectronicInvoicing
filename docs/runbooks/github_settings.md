# Protección de master para despliegues de producción

**Estado vigente.** Este repositorio privado permanece en GitHub Free por decisión de Francisco. El flujo OIDC de producción de A6 queda deshabilitado. Las secciones siguientes describen los requisitos del diseño de A6 y quedan como referencia hasta que se apruebe un camino de despliegue compatible con GitHub Free. [Decisión en el plan](../IMPLEMENTATION_PLAN.md#etapa-0--fundaciones) · [Disponibilidad de la protección de ramas](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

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

Seguir el [orden de aprovisionamiento de T0.4](accounts.md#orden-de-aprovisionamiento-de-t04). Configurar `INVOICING_CDK_TARGETS` con [la plantilla de cuentas y regiones](../../infra/targets.example.json) y los ARN definitivos de `EvidenceStage`. Reservar los números de cuenta de ejemplo para synth y pruebas. Establecer `INVOICING_PROD_DEPLOY_ENABLED=true` al completar los pasos previos, incluida la verificación del control de correo.
