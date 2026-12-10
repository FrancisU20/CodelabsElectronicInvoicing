# Preparación de cuentas AWS para facturación electrónica

La cuenta de administración existente gestiona AWS Organizations, IAM Identity Center y facturación. Las otras tres cuentas se aprovisionan como miembros, según la [arquitectura §1.1](../architecture/ARCHITECTURE_v3_4.md#11-cuentas-y-ambientes-fiscales).

| Cuenta lógica | Finalidad | Recursos de esta solución |
|---|---|---|
| Administración | Identidad, organización, políticas y facturación | Gestión de cuentas y acceso del personal |
| `dev` | Desarrollo y pruebas automatizadas | Aplicación y simuladores con certificados sintéticos |
| `prod` | Certificación y producción fiscal | Recursos propios por ambiente fiscal |
| `evidence` | Custodia de réplicas | Buckets de destino y claves KMS de réplica |

## Aprovisionar cuentas y acceso

1. Entrar a AWS Organizations desde la cuenta de administración de Codelabs mediante IAM Identity Center con MFA. Confirmar primero si las cuentas de facturación ya existen para evitar duplicarlas.
2. Aprovisionar las cuentas miembro `dev`, `prod` y `evidence` que falten, cada una con un correo corporativo exclusivo. Si la organización usa AWS Control Tower, usar su Account Factory. Colocar las cuentas en las unidades organizativas que autorice el administrador. [Creación de cuentas miembro en AWS Organizations](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_accounts_create.html)
3. Asignar acceso por cuenta mediante grupos y conjuntos de permisos de IAM Identity Center. Separar el acceso humano de los roles de CI. Las cargas y los certificados reales se mantienen en las cuentas y ambientes fiscales de la tabla. [Administración de cuentas AWS](https://docs.aws.amazon.com/accounts/latest/reference/getting-started.html)
4. Registrar los IDs de las cuentas, las regiones autorizadas y la correspondencia con cada perfil SSO en el inventario privado de operación. `CERTIFICATION` y `PRODUCTION` comparten la cuenta `prod` con despliegues distintos. La región de `evidence` se configura aparte.
5. Para cada cuenta, iniciar sesión con el perfil SSO asignado y comprobar el ID de la cuenta antes de aprovisionar recursos.

   ```sh
   aws sso login --profile "$invoicing_profile"
   aws sts get-caller-identity --profile "$invoicing_profile" --query Account --output text
   ```

## Preparar los despliegues

1. Verificar cuenta y región tanto al sintetizar como al desplegar. Limitar el bootstrap de CDK a los destinos que reciban stacks y usar la política de ejecución del apartado siguiente. [Bootstrap de AWS CDK](https://docs.aws.amazon.com/cdk/v2/guide/bootstrapping-env.html)
2. Provisionar los destinos de réplica y sus claves en `evidence` antes de conectar los orígenes. Verificar el versionado y Object Lock en origen y destino, así como el acceso entre cuentas al bucket y a la clave KMS administrada por el cliente. [Requisitos de réplica de S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-requirements.html) · [Réplica cifrada con KMS](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-config-for-kms-objects.html)
3. Antes de habilitar CI para producción, aplicar el sujeto OIDC y el control de aprobación que queden registrados en la decisión de T0.4. Comprobar que el rol de `dev` carece de acceso a `prod` y `evidence`.

## Ejecutar el bootstrap con permisos acotados

Entrar con el perfil SSO autorizado y verificar el ID de cuenta. Usar `invoicing_kind` igual a `dev`, `prod` o `evidence` según el destino. El generador local imprime la política de CloudFormation y no requiere credenciales.

```bash
set -euo pipefail

test "$(aws sts get-caller-identity --profile "$invoicing_profile" \
  --query Account --output text)" = "$invoicing_account"
invoicing_policy_file=$(mktemp)
uv run --locked python -m infra.bootstrap_policy \
  "$invoicing_account" "$invoicing_region" "$invoicing_kind" > "$invoicing_policy_file"
aws iam create-policy --policy-name InvoicingCdkExecution \
  --policy-document "file://$invoicing_policy_file" --profile "$invoicing_profile"
cdk bootstrap "aws://$invoicing_account/$invoicing_region" --profile "$invoicing_profile" \
  --cloudformation-execution-policies "arn:aws:iam::$invoicing_account:policy/InvoicingCdkExecution" \
  --termination-protection
```

Si `InvoicingCdkExecution` ya existe, revisar el JSON con su versión vigente y aplicar la revisión autorizada como nueva versión de la política. Confirmar que el rol de ejecución de CloudFormation tiene esta política y retirar cualquier `AdministratorAccess` heredado del bootstrap antes de usarlo. El primer despliegue autorizado valida los permisos contra AWS. Un rechazo exige identificar el permiso faltante y ajustar el generador y sus pruebas. [Personalización del bootstrap](https://docs.aws.amazon.com/cdk/v2/guide/bootstrapping-customizing.html)

## Crear el control de correo

Antes de habilitar workers o ingreso de eventos, ejecutar una vez para `dev`, `certification` y `production`. Usar el perfil de la cuenta correspondiente y su región escritora. El comando de creación falla si el parámetro ya existe. En ese caso, verificar el existente sin volver a inicializar su modo ni su generación.

```bash
set -euo pipefail

test "$(aws sts get-caller-identity --profile "$invoicing_profile" \
  --query Account --output text)" = "$invoicing_account"
case "$invoicing_environment" in
  dev|certification|production) ;;
  *) exit 1 ;;
esac

control_parameter="/invoicing/$invoicing_environment/email/control"
aws ssm put-parameter --name "$control_parameter" --type String \
  --value '{"mode":"OPEN","ses":false,"brevo":false,"ingressGeneration":1,"ingressMode":"S3_THEN_TABLE"}' \
  --profile "$invoicing_profile" --region "$invoicing_region"
aws ssm get-parameter --name "$control_parameter" --query 'Parameter.{Name:Name,Version:Version}' \
  --profile "$invoicing_profile" --region "$invoicing_region"
```

## Evidencia de cierre

- IDs y regiones cotejados con la cuenta e inventario correctos.
- Acceso humano verificado por perfil y roles de CI con sus permisos por cuenta.
- Buckets de destino identificados para cada origen y réplica comprobada con un objeto sintético.
- Resultado de la prueba negativa del rol de `dev` guardado junto al registro del despliegue.

## Orden de aprovisionamiento de T0.4

El repositorio permanece en GitHub Free. El orden numerado documenta el diseño de A6 para habilitar producción y queda en espera de un diseño compatible. Para `dev` y `evidence` se puede continuar con el inventario privado, acceso SSO, bootstrap acotado y aprovisionamiento de sus stacks. La activación del despliegue fiscal queda sujeta a la decisión de arquitectura de producción. [Plan de implementación](../IMPLEMENTATION_PLAN.md#etapa-0--fundaciones)

1. Habilitar GitHub Pro y aplicar el [ruleset de `master`](github_settings.md).
2. Ejecutar el [bootstrap con permisos acotados](#ejecutar-el-bootstrap-con-permisos-acotados) en cada cuenta y región. Las stacks base usan el qualifier `hnb659fds`. Las stacks de producción pasan exclusivamente el rol de ejecución de CloudFormation de ese bootstrap.
3. Sintetizar con el inventario de cuentas y regiones y aprovisionar solo `EvidenceStage/invoicing-evidence`. Para ese primer synth, los dos ARN de réplica pueden tener IDs provisionales con la cuenta y región correctas. El stack de destino genera sus propias claves y no consume esos ARN. La selección de la stack evita desplegar un origen con valores provisionales.
4. Sustituir los ARN provisionales por los resultados `ReplicaKeyArn` de ambos ambientes fiscales en `INVOICING_CDK_TARGETS`. Generar el build de `master` con los valores definitivos.
5. Verificar los cuatro claims con el [despachador](deploy_prod.md#verificar-los-claims-antes-de-aprovisionar-el-rol).
6. Aprovisionar `ProdStage/invoicing-prod-oidc` con el acceso humano autorizado de la cuenta de producción.
7. [Crear y verificar el control de correo](#crear-el-control-de-correo) para `dev`, `certification` y `production`.
8. Establecer `INVOICING_PROD_DEPLOY_ENABLED=true` para habilitar el despliegue de las stacks base fiscales.

Para habilitar los despliegues de desarrollo, aprovisionar `DevStage/invoicing-dev-oidc` tras el bootstrap de `dev`, mediante el acceso humano de esa cuenta.
