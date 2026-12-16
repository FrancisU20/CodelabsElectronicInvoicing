# #115 · Permisos del inventario de restauración

## Alcance

[Segunda revisión, §9](../reviews/stage-4-dev-recovery.md#9-incorporar-al-bootstrap-la-corrección-iam-h-r5). El generador de bootstrap incluye el ciclo de vida de la política de inventario en las Foundation de dev y de certificación y producción según la cuenta. Evidence queda excluida. Los nombres se obtienen de las constantes de deployment_names compartidas con infra/app.py. El permiso nuevo limita las diez acciones al prefijo generado de RestoreInventoryAccess de cada stack. No concede vinculación ni desvinculación.

## Antecedente operativo y desviación

El 15 de diciembre de 2026, hora de Ecuador, Francisco pidió corregir y reintentar tras el rechazo de CreatePolicy. Se aplicó en dev una política en línea limitada al rol de ejecución de CloudFormation y al nombre físico previsto. No hubo autorización explícita separada que nombrara la escritura IAM ni sus diez acciones. Se registra esa falta de precisión como desviación. El [reporte de recuperación](stage-4-dev-evidence.md#reintento-de-recuperación--16-de-diciembre-de-2026-utc) conserva el resultado de la simulación y del despliegue.

## Verificación

La prueba parametrizada `test_execution_policy_covers_foundation_managed_policies` contrasta las políticas sintetizadas sin nombre fijo, el conjunto exacto de acciones y un identificador de control. En la base fallaron dev y prod y pasó Evidence. En una copia del árbol de Git, con origen de importación comprobado, PYTHONPATH local, sin bytecode ni caché de pytest, el control pasó las seis pruebas del archivo. Quitar el statement hizo fallar el caso dev con parada en el primer fallo.

Ruff y formato correctos, mypy estricto sin errores en 684 archivos, 1.283 pruebas aprobadas y 37 de integración excluidas. Síntesis sin credenciales con destinos de ejemplo. No se ha publicado el documento generado ni se ha retirado el permiso en línea.

## Revisión solicitada

Verificar alcance por cuenta, ausencia de vínculos y orden de sustitución. La intervención requiere cierre de la recuperación, revisión, fusión y autorización específica antes de publicar, simular, retirar el permiso en línea y volver a simular.
