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

1. Verificar cuenta y región tanto al sintetizar como al desplegar. Limitar el bootstrap de CDK a los destinos que reciban stacks. Aplicar la política de ejecución de CloudFormation aprobada y habilitar protección contra eliminación del bootstrap. [Bootstrap de AWS CDK](https://docs.aws.amazon.com/cdk/v2/guide/bootstrapping-env.html)
2. Provisionar los destinos de réplica y sus claves en `evidence` antes de conectar los orígenes. Verificar el versionado y Object Lock en origen y destino, así como el acceso entre cuentas al bucket y a la clave KMS administrada por el cliente. [Requisitos de réplica de S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-requirements.html) · [Réplica cifrada con KMS](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-config-for-kms-objects.html)
3. Antes de habilitar CI para producción, aplicar el sujeto OIDC y el control de aprobación que queden registrados en la decisión de T0.4. Comprobar que el rol de `dev` carece de acceso a `prod` y `evidence`.

## Evidencia de cierre

- IDs y regiones cotejados con la cuenta e inventario correctos.
- Acceso humano verificado por perfil y roles de CI con sus permisos por cuenta.
- Buckets de destino identificados para cada origen y réplica comprobada con un objeto sintético.
- Resultado de la prueba negativa del rol de `dev` guardado junto al registro del despliegue.

## Orden de aprovisionamiento de T0.4

1. Preparar el bootstrap en las cuentas y regiones que reciben stacks, con la política de ejecución aprobada para cada cuenta. Las stacks base usan el qualifier `hnb659fds`. Las stacks de producción pasan exclusivamente el rol de ejecución de CloudFormation de ese bootstrap. [Configuración del bootstrap](https://docs.aws.amazon.com/cdk/v2/guide/bootstrapping-customizing.html)
2. Sintetizar con el inventario de cuentas y regiones y seleccionar solo `EvidenceStage/invoicing-evidence` para el primer aprovisionamiento en `evidence`. Para ese primer synth, los dos ARN de réplica pueden tener IDs provisionales con la cuenta y región correctas. El stack de destino genera sus propias claves y no consume esos ARN. La selección de la stack es obligatoria para evitar desplegar un origen con valores provisionales.
3. Sustituir los ARN provisionales por los resultados `ReplicaKeyArn` de ambos ambientes fiscales en el inventario. Hacer el build de `master` con los valores definitivos solo después de proteger la rama.
4. Crear `DevStage/invoicing-dev-oidc` mediante el acceso humano de la cuenta de desarrollo. Crear `ProdStage/invoicing-prod-oidc` únicamente después de completar la [protección de GitHub](github_settings.md) y la [verificación de claims](deploy_prod.md). El despachador de producción despliega las stacks base fiscales. Los cambios del rol OIDC se hacen por el procedimiento autorizado de aprovisionamiento.
