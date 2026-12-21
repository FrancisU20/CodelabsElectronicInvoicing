# Issue #40 · Barrera de producción para GitHub Free

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Resumen

La consulta de reglas de `master` devolvía HTTP 403 para este repositorio privado en GitHub Free. El despacho conserva el interruptor de producción y la validación del evento manual, la rama y la ruta del caller. La barrera consulta la evidencia de fusión y vigencia que ofrece GitHub Free.

## Decisión para revisión independiente

| Aspecto | Decisión y evidencia |
| --- | --- |
| Señal de change-design | Señal 3. Cambia la aceptación de artefactos para el workflow de producción y el procedimiento SSO. GitHub es propietario del ref, los PR y la evidencia de Quality. Francisco conserva la decisión de habilitar y ejecutar producción. |
| Contrato de build | `infra/deployment/fetch_prod_assembly.sh` conserva las comprobaciones de repositorio, ID de workflow, evento `push`, rama `master`, estado y conclusión de Quality. También exige que el SHA sea el HEAD actual y el `merge_commit_sha` de un PR cerrado y fusionado al `master` de este repositorio, usando el endpoint de PR asociados a un commit. |
| Workflow | `.github/workflows/deploy-prod.yml` conserva el interruptor `INVOICING_PROD_DEPLOY_ENABLED=true` y exige que el build corresponda al SHA de la ejecución manual. Vuelve a consultar el HEAD antes de ejecutar CDK. Una respuesta ausente, inválida o negativa bloquea el despliegue. |
| Permisos | El workflow y su caller conceden `actions: read`, `contents: read` y `pull-requests: read` al token de GitHub. El permiso `id-token: write` se utiliza para solicitar el token OIDC. El trust de AWS y los roles existentes se conservan. |
| Artefacto y operación | El workflow y SSO comparten el mismo verificador, que conserva la pertenencia, unicidad y SHA-256 del ZIP. SSO conserva sus dos argumentos y también exige HEAD actual y PR fusionado. Si se necesita revertir, un PR de reversión genera un HEAD nuevo con su propia ejecución de Quality. |
| Riesgo residual | GitHub Free privado no impide pushes directos o forzados. Un SHA previamente fusionado puede regresar a HEAD y pasar si genera un nuevo build válido. Quien tenga escritura en `master` puede cambiar el workflow bajo el trust existente. Solo Francisco tiene escritura. El trust OIDC sigue anclado a `master` y la última comprobación no bloquea físicamente un cambio concurrente durante CDK. |

El contrato y los procedimientos se registran en §1.2, Anexo 02 A6 y los runbooks de despliegue y cuentas. Los dictámenes anteriores mantienen su contenido histórico y enlazan a la decisión vigente.

## Verificación

`tests/unit/infrastructure/test_prod_deployment_gate.py` ejecuta el verificador con una API simulada y un ZIP real. Cubre el flujo del dispatcher y SSO, Quality fallido, SHA obsoleto, dispatcher obsoleto, PR ausente o sin fusionar, destino distinto, SHA de fusión distinto y error de la API. También verifica que el workflow llama al verificador antes de solicitar credenciales, revalida el HEAD antes de CDK y carece de la consulta a las reglas de rama. La verificación local no ejecuta el dispatcher ni accede a AWS.

## Preguntas para el arquitecto

1. ¿Apruebas exigir el HEAD actual y el commit de fusión exacto tanto en el dispatcher como en SSO, con un PR de reversión para volver al contenido de una versión anterior?
2. ¿Apruebas mantener la validación inicial y la última lectura de `master` antes de CDK, con el riesgo residual identificado para pushes forzados, cambios al workflow y concurrencia después de la última lectura?
