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

Conservar el diff con el ID del build, el commit y el digest. Después de aprobar el diff, desplegar ese mismo ensamblado con el rol de ejecución de CloudFormation del bootstrap de la cuenta.

```bash
execution_role="arn:aws:iam::$invoicing_prod_account:role/cdk-hnb659fds-cfn-exec-role-$invoicing_prod_account-$invoicing_prod_region"
cdk deploy --app "$invoicing_assembly" --exclusively --profile "$invoicing_profile" \
  --role-arn "$execution_role" --require-approval any-change "$invoicing_stack"
```

Registrar el resultado de CloudFormation junto con el registro de aprobación. `--app` conserva el ensamblado verificado y `--exclusively` limita la operación a la stack elegida. [CDK diff](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-diff.html) · [CDK deploy](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-deploy.html)

## Piloto interactivo en Celcer

El piloto de #77 usa el ambiente fiscal 1. El primer build usa la audiencia predeterminada `certification-disabled`. Crear primero la API y el pool sin autorizador, etapa HTTP, rutas ni integraciones. Una vez verificado el identificador físico y autorizados los permisos de sus recursos, generar otro build con `stage2.certificationAudiences` igual a `["managed-certification-client"]`. Se rechaza cualquier otra audiencia de certificación. La audiencia administrada es exclusiva. No copiar el inventario local completo a GitHub. Excluir datos de contacto, perfiles de desarrollo y secretos. Verificar las claves definitivas de réplica y el modo de auditoría de la cuenta antes de generar el build. Sin `INVOICING_CDK_TARGETS`, Quality omite el ensamblado de publicación.

1. Antes de crear recursos, comprobar que la concurrencia regional libre de Lambda cubra las reservas adicionales más las [100 unidades sin reservar](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html). Incluir las funciones con consumidores desactivados. Verificar el bootstrap y el rol de ejecución de CloudFormation. La política de `infra/bootstrap_policy.py` cubre la base y carece de permisos para Stage 2, entre ellos Lambda, SQS, Cognito y API Gateway. Detener el despliegue hasta que exista una política específica revisada y autorizada. Verificar la réplica y aplicar el procedimiento manual con SSO de este documento a `ProdStage/invoicing-certification-foundation`. El despachador combinado incluye producción y queda fuera del piloto.
2. Antes de activar Stage 2, verificar ausencia de trabajo anterior y configurar en certificación los parámetros SecureString cifrados con la clave de datos de `feed/hmac` y `email/recipient-hmac` y el [control de correo](accounts.md#crear-el-control-de-correo).
3. Revisar el diff y aplicar exclusivamente `ProdStage/invoicing-certification-stage2` del mismo ensamblado. Pasar el parámetro protegido `AlarmEmail` por un canal privado, sin registrarlo, y confirmar la suscripción. Comprobar que la primera publicación conserva el pool y la API sin recursos hijos ni consumidores activos. Verificar el identificador físico de la API y autorizar los permisos de sus recursos. Verificar la procedencia y el digest del segundo ensamblado con el piloto activo, revisar su diff y volver a desplegar exclusivamente `ProdStage/invoicing-certification-stage2`. Exigir que se conserven la API y el pool. El reconciliador comienza automáticamente en este segundo despliegue. Confirmar alarmas con acción y ausencia de simulador. Detenerse si hay actividad en lotes, otro destino fiscal o recursos compartidos imprevistos.
4. Verificar el cliente del pool de certificación y su dominio, con los permisos de lectura y escritura de documentos. Autorizarlo solo para el emisor de prueba. Verificar certificado vigente mediante el procedimiento seguro del emisor, perfil fiscal, generación y corte de serie propio. Mantener fuera del repositorio y de las trazas las credenciales y el certificado.
5. Usar el contrato canónico sin `deliveryEmail`. Comprobar una emisión individual y consultar el documento hasta su resultado fiscal. Un 202 acredita admisión. Exigir evidencia de RECIBIDA y AUTORIZADO de Celcer para cada caso de T3.12. Confirmar entrega física sin correo, conciliación y ausencia de duplicados antes del siguiente caso. No ejecutar lotes ni pruebas de estrés.
6. Para cerrar, retirar primero el acceso del emisor. Esperar a que terminen los intentos pendientes, incluidas las entregas. Ante incertidumbre conservar clave y secuencial. Verificar colas y conciliación, restaurar la audiencia predeterminada `certification-disabled` sin rutas y revisar el diff del nuevo build antes de aplicar solo Stage 2 de certificación. Conservar la evidencia y las series.
