# Bloque 3a · Despliegue en dev

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

El 14 de diciembre de 2026 se desplegó el bloque 3a desde `origin/dev@3d85463`. `aws sso login` y `aws sts get-caller-identity` con el perfil `codelabs-invoicing-dev` confirmaron la cuenta terminada en **8156**, en `us-east-1`. El worktree de despliegue estaba limpio. La [revisión del bloque](../reviews/block-3a.md#diff-de-stage-2-en-dev--cambios-fuera-de-la-lista-esperada) aprobó los cambios adicionales y la eliminación de la versión Lambda anterior en dev.

## Fase A · Verificaciones previas

- **O3.** Se reconstruyó el inventario privado a partir de la plantilla desplegada de Stage 2. Conserva la configuración del publicador, el adaptador, SES y las dos audiencias de `M2mJwt`. El diff de Stage 2 y la comparación de las propiedades de `M2mJwt` confirmaron que ambas audiencias permanecen.
- **Diff completo.** Se compararon fundación, simuladores y Stage 2 con el inventario privado y `cdk diff --no-lookups --method template`. La segunda comparación de Stage 2, justo antes del despliegue, coincidió con la plantilla y el diff revisados. `--method template` mantuvo la revisión en lectura, sin preparar un change set.
- **Protección de recursos.** El diff no mostró reemplazos o eliminaciones de tablas, buckets, colas, claves KMS, user pool o rol de simuladores. El único retiro fue la versión anterior del adaptador, marcado `destroy` y aprobado expresamente.

| Stack | Cambios | Clasificación |
|---|---|---|
| `invoicing-dev-foundation` | Diff vacío. | Sin cambios. |
| `invoicing-dev-simulators` | Diff vacío. | Sin cambios. |
| `invoicing-dev-stage2` | Rutas POST de reentrega, solicitud de anulación y corrección. | Esperado para 3a. |
| `invoicing-dev-stage2` | Lambda `close-rejected-case`, log group, rol, política, alarma de throttling y output. Ajustes de IAM en la API y el reconciliador. Actualización del paquete de las Lambdas, incluidos el publicador de plantillas y el adaptador. | Esperado para 3a. |
| `invoicing-dev-stage2` | Ruta POST de notas de crédito incorporada en #44. | Esperado según la ampliación aprobada. |
| `invoicing-dev-stage2` | `M2mEvents` incluye al segundo cliente y se crea `M2mClient1`. | Esperado al cerrar O3. |
| `invoicing-dev-stage2` | Publicación de la nueva versión del adaptador, cambio del alias `active` y `destroy` de la versión anterior. | Esperado y aprobado en dev. |
| `invoicing-dev-stage2` | Metadatos de CDK. | Sin cambio de propiedades de los recursos correspondientes. |

Se enumeraron los perfiles `CERTIFICATION` y se comprobó cada uno con `DynamoDB.GetItem` en lectura fuerte. Se omiten los identificadores de emisor.

| Perfil | `creditNoteEnabled` | `correctionEnabled` | `activationGeneration` | `providerRuc` con 13 dígitos |
|---|---|---|---:|---|
| 1 | Ausente | Ausente | 1 | Sí |
| 2 | Ausente | Ausente | 1 | Sí |

## Fase B · Despliegue y humo

Se desplegó únicamente `DevStage/invoicing-dev-stage2` con acceso humano por SSO y el ensamblado local revisado. CDK terminó con código 0. `DescribeStacks` confirmó `UPDATE_COMPLETE` a las 00:05:58 del 14 de diciembre, hora de Ecuador. Fundación y simuladores quedaron fuera del comando por tener diff vacío.

| Caso | Resultado |
|---|---|
| 6a · Factura sintética de Codelabs | POST 202. Llegó a `AUTHORIZED` por el simulador fiscal sin intervención. El simulador registró una recepción y una consulta de autorización. Huella corta del ID sintético: `a3229ad8dea5`. |
| 6b · Nota de crédito con perfil deshabilitado | `403 CREDIT_NOTE_DISABLED`, según el contrato de #44 y su prueba. |
| 6c · Corrección de factura `AUTHORIZED` | `422 DOCUMENT_NOT_CORRECTABLE`. |
| 6d · Reentrega | POST 202. El replay devolvió el mismo cuerpo y `Idempotent-Replay: true`. Se usó un destinatario sintético fuera de la lista de SES. |
| 6e · Cierre sin `operatorRef` | La invocación devolvió `ValueError`. Las lecturas fuertes antes y después confirmaron que no se creó `CLOSE#rev-1`. |
| 6f · Token de otro emisor | GET del documento y POST de reentrega, corrección y anulación devolvieron 404. En los cuatro casos el cuerpo coincidió con el de un documento inexistente. |

### Cronología del despacho · #38

Los tiempos usan la zona de Ecuador. La evidencia de S3 distingue la preparación de la solicitud del resultado. La hora de preparación es una marca previa a SOAP.

| Punto | Hora | Evidencia |
|---|---|---|
| POST nuevo | 00:06:26 | Inicio de la solicitud que devolvió 202. |
| Escritura de la intención de despacho | 00:06:42 | Tiempo codificado en el ULID de la intención fiscal, confirmada por consulta fuerte. El instante exacto del commit de DynamoDB no quedó registrado. |
| Transición a `PUBLISHED` | Sin marca exacta | La intención se observó en `PUBLISHED` con `publishCount=1` mientras el documento estaba en `SUBMITTING`. La lectura de DynamoDB Streams no recuperó una marca de esa transición. |
| Consumo en SQS | Sin marca exacta | El worker avanzó a `SUBMITTING` y archivó la solicitud fiscal. Los logs consultados no permiten correlacionar el consumo con el ID del mensaje. |
| Firma | 00:06:43 | Hora de escritura del XML firmado de revisión 1 en S3. La transición exacta a `SIGNED` no quedó capturada. |
| Primer envío | 00:06:43.369 | `createdAt` de la solicitud archivada antes de SOAP. El control del simulador confirmó un único ingreso de recepción. |
| Resultado de recepción | 00:07:37 | Hora de escritura en S3 del resultado asociado a esa solicitud. |
| `AUTHORIZED` | 00:07:46 | Primera lectura fuerte que observó el estado. |

La corrida confirma el avance sin reproceso manual y una sola recepción, pero no identifica la causa del caso histórico de #38. Faltan las marcas exactas de publicación y consumo de SQS. El issue sigue abierto.

### Alias `active` del adaptador de Codelabs

| Momento | Versión | `CodeSha256` |
|---|---:|---|
| Antes del despliegue | 3 | `yrghPLW5TqMDXitlOc8MoS0ICOPWlSyM7JdyNOlbCd8=` |
| Después del despliegue | 4 | `Wu6dioqVV2yuGycxCpLBLzRzB9G6lx3gBIXOzwSt4i8=` |

Se usaron `lambda get-alias` y `lambda get-function --qualifier` para ambos registros.

**Reversión documentada.** En un worktree limpio en `9c41d29`, cargar la misma configuración privada y repetir el diff de `DevStage/invoicing-dev-stage2`. Tras revisar y autorizar la reversión, desplegar solo Stage 2 con SSO en la misma cuenta de dev. Ese despliegue vuelve a publicar el código anterior en una nueva versión y actualiza `active`. Verificar la nueva asignación con `get-alias` y comprobar su código con `get-function --qualifier`. No se ejecutó la reversión.

### Métricas, alarmas y DLQ

- **Adaptador.** La métrica `AWS/Lambda Invocations` registró una invocación en la dimensión `Resource=invoicing-dev-client-codelabs:active` durante el humo. La configuración de la API vincula al cliente gestionado de Codelabs con ese alias y el emisor sintético probado.
- **Segundo cliente.** El endpoint OAuth devolvió 200 con `client_credentials`. El primer POST, con autenticación Basic y sin `client_id` en el formulario, aparece en CloudTrail con `additionalEventData.clientId`. La regla actual filtra por `additionalEventData.requestParameters.client_id`, que estaba ausente en ese evento. Una segunda solicitud, con `client_id` explícito en el formulario, devolvió 200 y produjo un evento en la regla y una muestra de `M2mTokensIssued` con incremento **1** en la dimensión del segundo cliente. `M2mClient1` quedó en `OK`. No se cambió la regla durante el humo.
- **6g, diferencia.** CloudWatch mostró cero alarmas nuevas en `ALARM`. `StaleGenerationWork` e `IntentConsumerFailure` no registraron muestras en la ventana del humo. Los atributos de SQS mostraron **0 mensajes en la DLQ de outbox y 1 en la DLQ del reconciliador**. La métrica histórica `ApproximateNumberOfMessagesVisible` ya registraba mensajes en la DLQ del reconciliador a las 00:03:00, antes del despliegue. La cola no se consumió, redirigió ni purgó durante la verificación.

### Controles de la rama de evidencia

Ruff pasó. El formato pasó sobre 616 archivos y mypy pasó sobre 527 fuentes. Pytest ejecutó 760 pruebas aprobadas y deseleccionó 26 pruebas marcadas. `fab guard --target origin/dev` pasó. El humo de este reporte se ejecutó por separado contra dev.
