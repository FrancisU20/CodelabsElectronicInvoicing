# T0 · Verificación operativa de la etapa 0

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Estado

**Etapa 0 cerrada.** Pasaron las siete pruebas negativas sobre `dev` desplegado y se obtuvo una factura con estado `AUTORIZADO` en `CERTIFICATION`. Los despliegues de `dev` y `evidence` quedaron verificados en `us-east-1`.

## Cuentas y acceso

| Orden | Cuenta | Verificación |
|---|---|---|
| 1 | `codelabs-invoicing-dev` | `SUCCEEDED`, OU `Workloads`, perfil SSO verificado con STS. |
| 2 | `codelabs-invoicing-evidence` | `SUCCEEDED`, OU `Workloads`, perfil SSO verificado con STS. |
| 3 | `codelabs-invoicing-prod` | `SUCCEEDED`, OU `Workloads`, perfil SSO verificado con STS. El alcance de producción terminó con el aprovisionamiento y la verificación de acceso. |

Se confirmó la recepción de un mensaje de prueba por cada alias en el buzón de administración. Las tres cuentas tienen la asignación `AdministratorAccess` en IAM Identity Center. El repositorio continúa en GitHub Free. Francisco desplegará las stacks fiscales de `prod` con el [procedimiento manual con SSO](../runbooks/deploy_prod.md#despliegue-manual-con-sso).

## Infraestructura

| Cuenta | Región | Stack o recurso | Resultado |
|---|---|---|---|
| `dev` | `us-east-1` | `CDKToolkit` | Desplegada. Protección contra terminación y política acotada `InvoicingCdkExecution` verificadas. |
| `evidence` | `us-east-1` | `CDKToolkit` | Desplegada con protección contra terminación. Versión `v2` de `InvoicingCdkExecution` verificada como predeterminada y adjunta al rol de ejecución mediante la política administrada. |
| `evidence` | `us-east-1` | `invoicing-evidence` | `CREATE_COMPLETE`. Se obtuvieron dos `ReplicaKeyArn` distintos, uno para cada ambiente fiscal. Se guardaron en la configuración privada. |
| `dev` | `us-east-1` | `invoicing-dev-foundation` | `CREATE_COMPLETE`. `DevStage` opera sin destino de réplica y puede desplegarse antes de `evidence`. |
| `dev` | `us-east-1` | `invoicing-dev-oidc` | `CREATE_COMPLETE`. |
| `dev` | `us-east-1` | `invoicing-dev-simulators` | `CREATE_COMPLETE` con el rol `InvoicingDevSimulatorsExecution`. |
| `dev` | `us-east-1` | `/invoicing/dev/email/control` | Creado sin sobrescritura y verificado. Modo `OPEN` con SES y Brevo deshabilitados. |

El intento inicial en `us-west-2` terminó con `AccessDenied` para `cloudformation:DescribeStacks` sobre `stack/CDKToolkit/*`. La SCP `region-guard` limita los servicios regionales a `us-east-1`. El intento se detuvo antes de crear la stack de `evidence`.

La prueba CDK verifica el destino S3 y la condición regional de KMS para la réplica en `us-east-1`. La prueba con un objeto queda para el primer despliegue de los orígenes fiscales. `INVOICING_PROD_DEPLOY_ENABLED` sigue sin definir en GitHub.

## Pruebas negativas de `dev`

| Caso | Criterio | Resultado |
|---|---|---|
| a | URL SOAP sin firma SigV4 devuelve HTTP `403`. | Aprobada. La URL sin firma devolvió HTTP `403`. |
| b | Recepción con ambiente `2` devuelve `ENVIRONMENT_REJECTED` y figura en `calls`. | Aprobada. Fault `ENVIRONMENT_REJECTED` y un rechazo registrado en `calls`. |
| c | Destinatario fuera del patrón sintético rechazado sin escribir `MESSAGE#`. | Aprobada. El simulador rechazó el destinatario y la consulta devolvió cero mensajes. |
| d | `RESPONSE_LOST_AFTER_RECEIPT` tarda unos 21 s y luego da `AUTORIZADO`. `TIMEOUT_BEFORE_RECEIPT` deja cero coincidencias con otra clave. | Aprobada. HTTP `504` tras 22,2 s y consulta `AUTORIZADO`. El timeout previo devolvió HTTP `504` y la otra clave tuvo cero coincidencias. |
| e | `PROCESSING` devuelve `70`, luego `AUTORIZADO` y `43` ante reenvío. | Aprobada. Secuencia `70` → `AUTORIZADO` → `43`. |
| f | `GithubDeployDev` carece de acceso a roles y recursos de `evidence` y `prod`. | Aprobada. La simulación de IAM desde `dev` denegó asumir roles y leer recursos de S3, DynamoDB, KMS y CloudFormation en ambas cuentas. |
| g | Las stacks de `dev` carecen de certificados y parámetros con material real. | Aprobada. Se inspeccionaron las tres plantillas desplegadas. El bucket de certificados carecía de versiones y SSM solo tenía el parámetro de control operativo bajo `/invoicing/`. |

Se eliminaron los 13 registros sintéticos de la ejecución y se verificó con lectura fuerte que ambas particiones quedaron vacías.

## `celcer`

Francisco generó la factura de certificación con `prepare`, sin `--rimpe`, y la firmó y envió a `celcer` con el candidato Python. La consulta `authorize` devolvió `AUTORIZADO`. Java quedó sin ejecutar en `celcer`. [Resultado de T0.5](T0.5.md#resultado-en-celcer)

La solicitud de acceso de producción a SES sigue pendiente para el correo real en `prod`. [Revisión de cierre](../reviews/stage-0-closure.md)
