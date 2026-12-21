# T5.17 · Aislamiento de la base productiva de #259

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Resumen

La promoción #267 se integró con [Quality aprobado](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/50816742941). El ensamblado de master de ese build antecede a esta corrección. Su diferencial de solo lectura comprendió 13 altas y ninguna baja. Las dos pilas de certificación comparten un ejecutor sin permisos de alta para los recursos productivos. La revisión detectó que faltaban las etiquetas de ambas claves y el límite externo de réplica.

## Cambio

La [decisión de aislamiento](../architecture/decisions/production_foundation.md) reserva el ejecutor a una pila administrada por SSO. La [guía](../runbooks/production_foundation.md) separa importación, instalación y verificación. El generador verifica la identidad, los comprobantes originales, el propósito y la rotación. Después de importar exige la relación física con la pila protegida y el rol previsto. El límite de réplica cubre diario y fiscal. Los sufijos de objeto solo se usan bajo esos depósitos. El nombre físico de la política de inventario incluye un sufijo generado por CloudFormation, restringido al prefijo de esa política en la pila productiva.

## Archivos

| Archivo | Cambio |
|---|---|
| `infra/app.py`, `infra/certification_resources.py` | Aplicación del límite de réplica y etiquetas de las dos claves. |
| `infra/foundation_scope.py`, `infra/certification_*.py` | Reutilización del inventario, permisos de base y recursos según el ambiente. |
| `infra/production_*.py` | Verificación de identidad y claves y generación por modo. |
| `docs/runbooks/`, `docs/architecture/` | Excepción al ejecutor compartido, despliegue con plantilla directa y trazabilidad. |
| `tests/unit/infrastructure/test_production_permissions.py` | Trece casos nuevos con datos ficticios. |

## Invariantes de AGENTS.md tocados

| Número | Garantía | Prueba |
|---|---|---|
| 7 | Rechazo de cuenta, perfil, propósito, recibos, estado o rol ajenos. | `test_production_policy_rejects_unverified_ownership` |
| 7, 10 | Separación de claves y límite externo para diario y fiscal. | `test_production_resources_require_separate_key_purposes_and_replica_limit`, `test_installed_executor_cannot_reach_certification_data_or_change_the_boundary` |
| 7 | La importación solo consulta metadatos y permite etiquetar dos claves identificadas. | `test_import_can_only_read_and_tag_the_two_owned_keys` |

## Pruebas

La síntesis con datos ficticios comparó ocho plantillas. Solo cambiaron las etiquetas de las dos claves y el límite del rol de réplica de la base productiva. El total de recursos de la base se mantiene en 13. Los 36 casos específicos cubren permisos, inventario y regresiones de certificación y fundación.

La revisión independiente comprobó 39 casos de infraestructura. Se retiró la escritura de ciclo de vida en certificados. La plantilla directa evita permisos de publicación en el bootstrap. El selector manual se comprobó sin servicios externos con dos entradas válidas y cuatro rechazos. La cobertura adicional de P-06 y P-07 es parcial y se limita a la configuración.

Salida local con objetivos ficticios y las pruebas de integración excluidas.

```text
Guard: no findings.
All checks passed!
1014 files already formatted
Success: no issues found in 497 source files
Success: no issues found in 784 source files
SYNTH_OK
1896 passed, 37 deselected in 120.10s (0:02:00)
```

## Desviaciones de la arquitectura

Excepción de ejecución por SSO aprobada para la base productiva. Las pilas de certificación mantienen su rol. Sin cambios en OIDC ni Stage 2.

## Preguntas para el arquitecto

Ninguna.

## Pendiente para Francisco

C090 y C105 siguen parciales. Quedan la verificación de IAM en AWS, un build nuevo de master, la incorporación de las claves, la comprobación de las once altas restantes y la réplica física. El despliegue de la API y la autorización para emitir tienen controles independientes. Se conservan los recursos ante cualquier discrepancia. No se autoriza crear recursos mediante este reporte.
