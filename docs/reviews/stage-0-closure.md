# Revisión de cierre de la etapa 0

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

> Nota de vigencia. Las referencias históricas a GitHub Pro o a la protección de `master` quedaron sustituidas por la [barrera de despliegue de A6](../architecture/ADDENDUM_02_infra_specs.md#a6--despliegue-de-producción-con-oidc).

**Dictamen.** Etapa 0 cerrada el 10 de diciembre de 2026. Se cumple el criterio de avance de §16. La solicitud de acceso de producción a SES sigue pendiente y bloquea solo el correo real en `prod`.

## Cierre formal

| Criterio de §16 | Evidencia |
| --- | --- |
| Factura autorizada en `CERTIFICATION` | Francisco firmó con el candidato Python (`SriProfileSigner`) y su certificado real, envió a `celcer` y la consulta de autorización devolvió `AUTORIZADO`. Factura generada con `prepare`, sin leyenda RIMPE. La clave y el certificado quedan fuera del repositorio. |
| Pruebas negativas de `dev` | Casos a–g aprobados sobre `dev` desplegado ([reporte T0 operativo](../reports/T0-operations.md)). Stacks y parámetro de control verificados en modo lectura en la [segunda revisión](T0-operations.md#segunda-revisión--79e1baf). |

| Entregable de §16 | Estado |
| --- | --- |
| Cuatro cuentas | `dev`, `evidence` y `prod` en la OU `Workloads`, con la de administración. |
| OIDC | `invoicing-dev-oidc` desplegado. El OIDC de `prod` queda suspendido por GitHub Free; `prod` se despliega a mano con SSO (A6). |
| Simuladores | `invoicing-dev-simulators` desplegado. |
| Spike del firmante | Python `AUTORIZADO`. Java sin ejecutar. |
| Solicitud de SES | Pendiente. Bloquea el correo real en `prod`, no el avance. |
| Parámetro SSM de control | `/invoicing/dev/email/control` creado. `certification` y `production` se crean con el primer despliegue de `prod`. |

**Seguimiento:**
- **T2.4.** Recomiendo fijar Python como firmante, porque es el único candidato con `AUTORIZADO`. Java queda como alternativa sin ejecutar; es decisión de Francisco.
- **Antes de T2.4.** Enviar a `celcer` una factura con la leyenda de negocio popular, para resolver la divergencia entre la ficha v2.34 y el XSD 2.1.0 publicado.
- **Antes del primer correo real en `prod`.** Registrar la solicitud de SES.

## Estado anterior al cierre

T2.1 puede empezar con fakes. Lo que sigue describe el estado al iniciar la revisión de cierre.

Francisco confirmó esta interpretación de §16 el 10 de diciembre de 2026. El cierre formal exige una factura autorizada en `CERTIFICATION` y pruebas negativas sobre `dev` desplegado. T2.1 implementa la admisión y su handler con fakes. Esas pruebas no requieren firma, SRI ni AWS. [Arquitectura §16](../architecture/ARCHITECTURE_v3_4.md#16-plan-de-implementación) · [Plan de implementación](../IMPLEMENTATION_PLAN.md)

## Aprobado e integrado en `dev`

Base revisada `fcfcce2`. Quality pasó en el merge del PR #7. En una copia de `dev` pasaron Ruff, formato, mypy y 132 pruebas. El PR #7 integró los tres dictámenes de T0.5 y T0.6.

| Tarea | PR | Dictamen final | Criterio del plan |
| --- | --- | --- | --- |
| T0.1 · Repositorio y calidad | [#1](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/1) | Aprobado en segunda revisión | Cumplido |
| T0.2 · Núcleo de dominio | [#2](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/2) | Aprobado en tercera revisión | Cumplido |
| T0.3 · Puertos y fakes | [#3](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/3) | Aprobado en segunda revisión | Cumplido. Pruebas de contrato en `tests/contracts/` |
| T0.4 · Infraestructura CDK | [#4](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/4) | Aprobado en tercera revisión | Cumplido en el repositorio. La operación sigue pendiente |
| T0.5 · Evaluación del firmante | [#5](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/5) | Aprobado en segunda revisión | Parcial. Falta la evidencia de Francisco de `RECIBIDA` y `AUTORIZADO` |
| T0.6 · Simuladores | [#6](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/6) | Aprobado en segunda revisión | Usables en pruebas y sintetizados para `dev`. Despliegue pendiente |

## Pendientes operativos

| Pendiente | Evidencia requerida | Dónde empieza a bloquear |
| --- | --- | --- |
| T0.4 · Cuentas `dev` y `evidence`, bootstrap acotado, `EvidenceStage` y control de correo en SSM | Stacks desplegadas y verificación del parámetro con `get-parameter` | Primeras integraciones de adaptadores en `dev`. A más tardar, T2.10 |
| T0.4 · GitHub Pro, ruleset de `master`, cuatro claims y `ProdStage/invoicing-prod-oidc` | Registro del despachador en modo verificación y aprovisionamiento del rol | Primer despliegue en la cuenta `prod`, incluida `CERTIFICATION` |
| T0.6 · Simuladores desplegados en `dev` | `403` sin firma y `AUTORIZADO` después de `RESPONSE_LOST_AFTER_RECEIPT` | Integración de T2.5 y T2.8 en `dev` |
| T0.5 · Dos envíos a `celcer` | Estado y códigos de Python y Java | Elección del firmante en T2.4. §15 exige comprobante autorizado por tipo para la salida a producción |
| Pruebas negativas de `dev` (§16) | Resultados sobre `dev` desplegado | Cierre formal de etapa 0 e integración de T2.10 |
| Solicitud de acceso de producción a SES (§16) | Constancia de la solicitud, aún sin registrar en repositorio ni runbooks | Correo real en `prod`, incluida certificación en T2.8 si aplica |

## Decisiones y dependencias de la etapa 2

| Tema | Decisión o responsable | Antes de |
| --- | --- | --- |
| `WriteConflict` en admisión | Respuesta `409 ADMISSION_IN_PROGRESS` con `Retry-After`. Valor inicial propuesto y pruebas en el [dictamen de T2.1](T2.1.md) | T2.1 |
| `GSI_DUE` como índice único de vencimientos | Decisión de Francisco | T2.2 |
| Python 3.12 del repositorio y Python 3.14 de la capa Codelabs | Decisión de Francisco para el runtime de Lambda | T2.10 |
| Zona `Pacific/Galapagos` en Lambda | Verificar `tzdata` en el runtime | T2.10 |
| Listado por prefijo en `ObjectStore` | Incorporarlo cuando lo necesiten supresiones o restauración | T2.8 o etapa 5 |
| GitHub Pro y la regla de costo cero | Decidido: GitHub Free y despliegue manual de `prod` con SSO. A6 actualizado en el PR #11 | Primer despliegue en `prod` |
| Región de `evidence` frente a la SCP `region-guard` | Decidido: `us-east-1`. `EvidenceStage` desplegado ([T0 operativa](T0-operations.md)) | Primer despliegue en `prod` |

## Orden propuesto

T2.1, T2.2, T2.3 y T2.7 pueden construirse con fakes mientras se completan las validaciones. T2.4 requiere los resultados de `celcer` para escoger el firmante. La integración de T2.5 y T2.8 en `dev` requiere los simuladores desplegados. T2.10 requiere completar el aprovisionamiento y registrar las pruebas negativas de `dev`.
