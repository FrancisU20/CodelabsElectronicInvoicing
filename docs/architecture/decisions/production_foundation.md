# Ejecución aislada de la fundación productiva

## Contexto

Las dos pilas retiradas de certificación compartían el rol de CloudFormation. Sus permisos se retiraron. El bootstrap compartido permanece separado del ejecutor fiscal. Una persona autorizada a actuar sobre una pila puede aprovechar su [rol de servicio](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-iam-servicerole.html). Ampliarlo expondría recursos fiscales a las operaciones de certificación.

## Decisión

Para T5.17, Codelabs separa la ejecución manual por SSO de `invoicing-production-foundation`. Solo esa pila puede usar `InvoicingProductionFoundationExecution`. Operaciones controla quién puede pasar el rol y operar la pila. La excepción al bootstrap se limita a esta ruta. La confianza incluye exclusivamente a CloudFormation. El ejecutor solo puede delegar a S3 el rol de réplica productivo, sujeto a un límite externo que él mismo no puede modificar.

La [incorporación de claves](../../runbooks/production_foundation.md) se limita al primer alta de la base fiscal. Operaciones verifica los dos comprobantes originales, el ámbito productivo, el propósito, la región, la rotación y la correspondencia física. La importación permite consultar metadatos y etiquetar esas dos claves. Tras incorporarlas se retira el etiquetado y el ejecutor conserva únicamente la consulta de metadatos de KMS.

## Consecuencias

El [procedimiento](../../runbooks/production_foundation.md) separa importación y altas restantes. La política de réplica reúne solo diario y fiscal, con contexto KMS por depósito. Los permisos efectivos son la intersección con la política del rol. Se preservan los destinos de evidencia y la custodia exclusiva de Codelabs. El despachador solo verifica identidad o build. La decisión excluye Stage 2, ERP, entrega de correo y apertura fiscal. Cada operación real sigue sujeta a autorización.
