# T0 · Verificación operativa de la etapa 0

## Estado

Verificación parcial. El bootstrap de `dev` terminó. Una política de AWS Organizations bloqueó el bootstrap de `evidence`. Las validaciones de `dev` en AWS y la evidencia de `celcer` siguen pendientes.

## Cuentas y acceso

| Orden | Cuenta | Verificación |
|---|---|---|
| 1 | `codelabs-invoicing-dev` | `SUCCEEDED`, OU `Workloads`, perfil SSO verificado con STS. |
| 2 | `codelabs-invoicing-evidence` | `SUCCEEDED`, OU `Workloads`, perfil SSO verificado con STS. |
| 3 | `codelabs-invoicing-prod` | `SUCCEEDED`, OU `Workloads`, perfil SSO verificado con STS. El alcance de producción terminó con el aprovisionamiento y la verificación de acceso. |

Se confirmó la recepción de un mensaje de prueba por cada alias en el buzón de administración. Las tres cuentas tienen la asignación `AdministratorAccess` en IAM Identity Center. El renombrado de cuentas existentes se gestiona fuera de esta tarea. El repositorio continúa en GitHub Free.

## Infraestructura

| Cuenta | Región | Stack o recurso | Resultado |
|---|---|---|---|
| `dev` | `us-east-1` | `CDKToolkit` | Desplegada. Protección contra terminación y política acotada `InvoicingCdkExecution` verificadas. |
| `evidence` | `us-west-2` | `CDKToolkit` | Política `InvoicingCdkExecution` creada. El bootstrap se detuvo en la consulta de la stack, antes de crearla. |
| `evidence` | `us-west-2` | `invoicing-evidence` | Pendiente del bootstrap. Queda pendiente obtener los `ReplicaKeyArn`. |
| `dev` | `us-east-1` | `invoicing-dev-foundation`, `invoicing-dev-oidc`, `invoicing-dev-simulators` | Pendientes. El orden de operación exige desplegar `invoicing-evidence` primero. El parámetro de correo y el rol de simuladores quedan pendientes. |

CloudFormation devolvió `AccessDenied` para `cloudformation:DescribeStacks` sobre `stack/CDKToolkit/*` en `us-west-2`, con el mensaje `with an explicit deny in a service control policy`. Se detuvo la operación. El fallo ocurrió antes de crear la stack de `evidence` y antes de crear datos temporales de las pruebas.

## Pruebas negativas de `dev`

| Caso | Criterio | Resultado |
|---|---|---|
| a | URL SOAP sin firma SigV4 devuelve HTTP `403`. | Pendiente de despliegue. |
| b | Recepción con ambiente `2` devuelve `ENVIRONMENT_REJECTED` y figura en `calls`. | Pendiente de despliegue. |
| c | Destinatario fuera del patrón sintético rechazado sin escribir `MESSAGE#`. | Pendiente de despliegue. |
| d | `RESPONSE_LOST_AFTER_RECEIPT` tarda unos 21 s y luego da `AUTORIZADO`. `TIMEOUT_BEFORE_RECEIPT` deja cero coincidencias con otra clave. | Pendiente de despliegue. |
| e | `PROCESSING` devuelve `70`, luego `AUTORIZADO` y `43` ante reenvío. | Pendiente de despliegue. |
| f | `GithubDeployDev` carece de acceso a roles y recursos de `evidence` y `prod`. | Pendiente del rol en `dev`. |
| g | Las stacks de `dev` carecen de certificados y parámetros con material real. | Pendiente de despliegue. |

## `celcer`

Python y Java siguen pendientes. Faltan las rutas locales de los dos XML, el XSD 2.1.0 con el esquema de firma y el certificado `.p12`. La ejecución interactiva y el formato de evidencia están en [T0.5](T0.5.md#pendiente-para-francisco).

La etapa 0 sigue abierta. Se mantiene el dictamen que permite retomar T2.1 con fakes. [Revisión de cierre](../reviews/stage-0-closure.md)
