# #77 · Etiquetado de la etapa HTTP de certificación

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Evidencia

CloudTrail registró AccessDenied en CreateStage con las etiquetas de CloudFormation. El evento de la pila identificó la acción apigateway:TagResource sobre la colección de etapas. Access Analyzer calificó esa acción como INVALID_ACTION. Tras UPDATE_ROLLBACK_COMPLETE se comprobaron los 172 recursos originales, seis consumidores y tres reglas apagados y cero rutas. El grupo de registros retenido no tiene nombre fijo en la plantilla y se conserva.

## Decisión

La [reproducción publicada en AWS re:Post](https://repost.aws/questions/QUMw9zvPe8RQ6SiE7YDEKmRQ/http-api-createstage-denies-tagresource-but-iam-access-analyzer-says-the-action-is-invalid) documenta el mismo desacuerdo entre el validador y la autorización durante el alta. La [guía de permisos](../runbooks/certification_permissions.md) limita la excepción al piloto. El generador concede una acción sobre la colección de etapas de la API identificada por CloudFormation en su región. No habilita etiquetado de otras API ni de etapas individuales. La política inicial permanece intacta.

## Verificación

La prueba comprueba la ausencia del permiso en la preparación y su alcance exacto en el modo desplegado. La validación local no acredita la aceptación en AWS. El control operativo exige comprobar el cambio de política, el estado de la pila y las rutas protegidas antes de iniciar tráfico fiscal.

Ruff, formato y mypy estricto pasaron. La suite local completó 1.326 pruebas sin integración. En diez plantillas sintetizadas solo difieren las referencias de empaquetado local de Lambda. El código de las funciones permanece intacto y se utiliza el ensamblado verificado de master. El simulador del rol permitió la acción con el recurso exacto y confirmó el permiso de la organización. Se verificó que el rol de ejecución no tiene límite adicional. Los límites de los roles de aplicación permanecen intactos.
