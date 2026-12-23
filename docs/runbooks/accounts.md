# Preparación de cuentas AWS para facturación electrónica

La cuenta de administración existente gestiona AWS Organizations, IAM Identity Center y facturación. Las otras tres cuentas son miembros, según la [arquitectura §1.1](../architecture/ARCHITECTURE_v3_4.md#11-cuentas-y-ambientes-fiscales).

| Cuenta lógica | Nombre en Organizations | Finalidad | Recursos de esta solución |
|---|---|---|---|
| Administración | — | Identidad, organización, políticas y facturación | Gestión de cuentas y acceso del personal |
| `dev` | `codelabs-invoicing-dev` | Certificación y pruebas | Solo Celcer con custodia de Codelabs |
| `prod` | `codelabs-invoicing-prod` | Producción fiscal | Ambiente 2 |
| `evidence` | `codelabs-invoicing-evidence` | Custodia de réplicas | Buckets de destino y claves KMS de réplica |

## Aprovisionar cuentas y acceso

1. Entrar a AWS Organizations desde la cuenta de administración de Codelabs mediante IAM Identity Center con MFA. Confirmar primero si las cuentas de facturación ya existen para evitar duplicarlas.
2. Aprovisionar las cuentas miembro que falten en el orden `dev`, `evidence`, `prod`. Usar un correo exclusivo con el patrón `aws-codelabs-invoicing-<cuenta>@<dominio corporativo>` y colocar las cuentas en la OU `Workloads`. [Creación de cuentas miembro en AWS Organizations](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_accounts_create.html)
3. Asignar acceso por cuenta mediante grupos y conjuntos de permisos de IAM Identity Center. Separar el acceso humano de los roles de CI. Las cargas y los certificados reales se mantienen en las cuentas y ambientes fiscales de la tabla. [Administración de cuentas AWS](https://docs.aws.amazon.com/accounts/latest/reference/getting-started.html)
4. Registrar los IDs de las cuentas, las regiones autorizadas y la correspondencia con cada perfil SSO en el inventario privado de operación. `CERTIFICATION` se opera en dev-celcer y `PRODUCTION` en prod. La SCP `region-guard` de `Workloads` limita los servicios regionales a `us-east-1`. Configurar tanto la región escritora como la región de `evidence` en `us-east-1`.
5. Para cada cuenta, iniciar sesión con el perfil SSO asignado y comprobar el ID de la cuenta antes de aprovisionar recursos.

   ```sh
   aws sso login --profile "$invoicing_profile"
   aws sts get-caller-identity --profile "$invoicing_profile" --query Account --output text
   ```

## Preparar los despliegues

1. Consultar primero el [mapa operativo](../architecture/decisions/dev_celcer.md#mapa-operativo) e inventariar las pilas, el bootstrap, la auditoría y los destinos existentes. Si existen, omitir el alta. Si hay deriva o falta un recurso, detenerse y conciliar antes de proponer cambios. Verificar cuenta y región tanto al sintetizar como al desplegar. Limitar el bootstrap de CDK a los destinos que reciban stacks y usar la política de ejecución del apartado siguiente. [Bootstrap de AWS CDK](https://docs.aws.amazon.com/cdk/v2/guide/bootstrapping-env.html)
2. Comprobar los destinos de réplica y sus claves en `evidence` antes de conectar los orígenes. Verificar el versionado y Object Lock en origen y destino, así como el acceso entre cuentas al bucket y a la clave KMS administrada por el cliente. [Requisitos de réplica de S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-requirements.html) · [Réplica cifrada con KMS](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-config-for-kms-objects.html)
3. Comprobar que el rol de `dev` carece de acceso a `prod` y `evidence`. Francisco despliega las stacks fiscales de `prod` mediante el [procedimiento manual con SSO](deploy_prod.md#despliegue-manual-con-sso).

## Ejecutar el bootstrap con permisos acotados

Entrar con el perfil SSO autorizado y verificar el ID de cuenta. Reservar este ejemplo exclusivamente para el alta inicial autorizada de evidencia sin bootstrap existente. Para dev, [el generador local](../reports/issue-259-celcer-bootstrap.md) conserva el argumento `dev` y selecciona la base de `dev-celcer`. Verificar la tabla, los cuatro depósitos y el prefijo de restauración contra la plantilla del destino. Si falta el bootstrap o difiere la política instalada, detenerse y revisar los permisos efectivos antes de autorizar cambios. No instalar automáticamente el resultado. La base de producción requiere su [ejecutor exclusivo](production_foundation.md). No volver a adjuntar permisos al ejecutor compartido. El generador local imprime la política de CloudFormation y no requiere credenciales.

```bash
set -euo pipefail

test "$(aws sts get-caller-identity --profile "$invoicing_profile" \
  --query Account --output text)" = "$invoicing_account"
case "$invoicing_kind:$invoicing_profile:$invoicing_region" in
  evidence:codelabs-invoicing-evidence:us-east-1) ;;
  *) exit 1 ;;
esac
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

Solo en el alta inicial autorizada de `dev-celcer` o `production`, verificar primero la ausencia del parámetro. El prefijo histórico `/invoicing/dev/` está retirado. Usar el perfil de la cuenta correspondiente y su región escritora. El comando de creación falla si el parámetro ya existe. En ese caso, verificar el existente sin volver a inicializar su modo ni su generación.

```bash
set -euo pipefail

test "$(aws sts get-caller-identity --profile "$invoicing_profile" \
  --query Account --output text)" = "$invoicing_account"
case "$invoicing_environment:$invoicing_profile:$invoicing_region" in
  dev-celcer:codelabs-invoicing-dev:us-east-1|production:codelabs-invoicing-prod:us-east-1) ;;
  *) exit 1 ;;
esac

control_parameter="/invoicing/$invoicing_environment/email/control"
aws ssm put-parameter --name "$control_parameter" --type String \
  --value '{"mode":"OPEN","ses":false,"brevo":false,"ingressGeneration":1,"ingressMode":"S3_THEN_TABLE"}' \
  --profile "$invoicing_profile" --region "$invoicing_region"
aws ssm get-parameter --name "$control_parameter" --query 'Parameter.{Name:Name,Version:Version}' \
  --profile "$invoicing_profile" --region "$invoicing_region"
```

Antes de cambiar `brevo` a `true` en producción, comprobar que `BackupMailAtRisk` esté desplegada y en `OK` (arquitectura §11) y que el remitente esté verificado en Brevo.

## Evidencia de cierre

- IDs y regiones cotejados con la cuenta e inventario correctos.
- Acceso humano verificado por perfil y roles de CI con sus permisos por cuenta.
- Buckets de destino identificados para los orígenes productivos y réplica comprobada con la evidencia disponible. Una prueba nueva requiere aprobación independiente.
- Resultado de la prueba negativa del rol de `dev` guardado junto al registro del despliegue.

## Orden de aprovisionamiento de T0.4

La operación de producción se realiza mediante SSO. El [despachador](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc) únicamente verifica identidad y builds.

1. Comprobar la [barrera de producción](github_settings.md) y confirmar que solo Francisco tiene escritura en el repositorio.
2. Verificar el [bootstrap existente](#ejecutar-el-bootstrap-con-permisos-acotados). Las stacks base usan el qualifier `hnb659fds`. La [fundación productiva por SSO](production_foundation.md) exige su propio ejecutor. Stage 2 requiere su propia autorización y diferencial. No combinar las políticas de certificación con las de producción ni instalar la política genérica de ambos ambientes en el ejecutor compartido.
3. Verificar los destinos existentes de `EvidenceStage/invoicing-evidence`. Conservar las claves y políticas de las réplicas históricas. No crear otros destinos ni reactivar orígenes retirados.
4. Contrastar los ARN definitivos de `ReplicaKeyArn` con el inventario. El esquema conserva la referencia de certificación por compatibilidad. Solo el origen de producción se conecta a la réplica. Rechazar identificadores provisionales.
5. Verificar los claims con el [despachador](deploy_prod.md#verificar-los-claims-antes-de-aprovisionar-el-rol) si corresponde.
6. Mantener sin aprovisionar el rol OIDC de producción. No instalar políticas históricas de certificación.
7. [Verificar el control de correo](#crear-el-control-de-correo) para `dev-celcer` y `production`.
8. Comprobar el ensamblado. ProdStage solo admite la base y el servicio de ambiente 2 y la definición de identidad de GitHub. No ejecutar pilas de certificación.

En dev, verificar los permisos efectivos para las pilas de Celcer y utilizar el acceso SSO autorizado. `DevStage` opera sin destino de réplica. Usar exclusivamente el [procedimiento de Celcer](dev_celcer.md). Los simuladores se limitan a pruebas locales y CI.
