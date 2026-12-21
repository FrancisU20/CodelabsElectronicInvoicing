# T5.17 · C090. Lectura de ACL por versión

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Resumen

Los dos objetos sintéticos de la base se conservaron en el origen con estado FAILED y sin copia en evidencia. El simulador de permisos de IAM confirmó una denegación implícita de `s3:GetObjectVersionAcl` en el rol de réplica y en su límite. [Amazon S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/setting-repl-config-perm-overview.html) incluye la lectura de ACL en los permisos de origen. El diagnóstico por sí solo no acredita que el cambio resuelva el fallo.

## Archivos

| Archivo | Cambio |
|---|---|
| `infra/replication.py` | Define las acciones de lectura por versión y añade la ACL solo en producción. |
| `infra/certification_boundaries.py` | Usa la misma lista al construir el límite. |
| `tests/unit/infrastructure/test_production_permissions.py` y trazabilidad | Verifican el permiso y sus dos únicos destinos de lectura. |

## Invariantes de AGENTS.md tocados

| Número | Garantía | Prueba |
|---|---|---|
| 7, 10 | El rol y el límite leen la ACL de versiones de diario y fiscal del origen productivo. Quedan fuera certificados, preparación y certificación. | `test_version_acl_read_matches_only_production_replication_sources` |

## Pruebas

La prueba nueva falló antes de la corrección. Cobertura parcial de P-06. Se exige comparar las plantillas, el límite administrado y el contenido recuperado por versión en evidencia.

Se compararon las ocho plantillas y se comprobó que solo se añade la lectura de la ACL en el rol de réplica productivo. La revisión independiente confirmó el mismo cambio en el límite y que las políticas de certificación permanecen idénticas.

```text
Guard: no findings.
All checks passed!
1015 files already formatted
Success: no issues found in 497 source files
Success: no issues found in 784 source files
SYNTH_OK
1897 passed, 37 deselected in 72.73s (0:01:12)
```

## Desviaciones de la arquitectura

Ninguna. Se preservan el cifrado, la retención, el destino y la confianza del rol.

## Preguntas para el arquitecto

Ninguna.

## Pendiente para Francisco

La autorización operativa cubre solo el permiso en ambos documentos y una versión sintética adicional por origen. Una nueva denegación requiere conciliación antes de cualquier ampliación. La emisión sigue cerrada.
