# Fundación de producción por SSO

**Alta inicial ya realizada.** En una base instalada verificar la identidad de recursos y permisos. No repetir las altas, regenerar claves ni importar de nuevo. Para cualquier cambio preparar el diferencial específico y obtener autorización.

Aplicar únicamente a `ProdStage/invoicing-production-foundation`, con el [ensamblado de master acreditado](deploy_prod.md#despliegue-manual-con-sso) y autorización por operación. [Decisión de aislamiento](../architecture/decisions/production_foundation.md). La entrega de una rama no habilita recursos.

## Antes del alta

1. Iniciar SSO con el perfil `codelabs-invoicing-prod`. Cotejar identidad, región y destinos físicos con el inventario. Repetir con el perfil de evidencia para confirmar el cifrado y la política de los destinos. Usar la configuración privada de `INVOICING_CDK_TARGETS` que produjo el paquete verificado. Mantener el inventario y las salidas fuera del repositorio, con permisos privados.
2. Exigir el diferencial exclusivo de 13 altas antes de la primera importación. Comprobar que las claves llevan `InvoicingScope=invoicing-production` y `InvoicingPurpose` según su función. El rol de réplica debe tener el límite `InvoicingProductionReplication`. Rechazar revisiones anteriores, cambios en otras pilas, orígenes o claves preexistentes sin conciliar. Comprobar que el rol y la política de restauración no existan. El inventario de destinos debe estar vacío o conciliado.
3. Preparar fuera de la pila el rol `InvoicingProductionFoundationExecution` en la ruta raíz. Exigir como única confianza `Allow sts:AssumeRole` para el servicio `cloudformation.amazonaws.com`. Denegar su delegación desde certificación y OIDC. Separar la verificación del inventario y el alta de claves de la sesión que ejecuta los cambios. Limitar esa sesión de CloudFormation a la pila exacta, al ARN del ejecutor y a `iam:PassRole` con `iam:PassedToService=cloudformation.amazonaws.com`. Comprobar quién puede actualizar la pila o ejecutar sus conjuntos de cambios. Si los controles efectivos permiten otra pila o delegación, detenerse. No adjuntar permisos administrativos ni modificar el bootstrap.

## Importación de las dos claves

Operaciones extrae del paquete solo los dos recursos KMS conservando identificadores lógicos, políticas, etiquetas, rotación y Retain. Antes de crear, verificar la admisión de KeyId para importación. Crear por separado las claves simétricas regionales con origen AWS_KMS, uso ENCRYPT_DECRYPT y atributos del paquete, una para `data` y otra para `certificates`. Resolver las referencias con el inventario verificado. Usar un único intento de creación y conciliar manualmente cualquier respuesta incierta antes de volver a solicitar un alta. Confirmar la rotación. Conservar los ARN de los recibos originales en dos líneas, datos primero, certificados después. Nunca reconstruir ese archivo a partir de la pila.

El generador de permisos solo consulta STS, KMS y, después de la importación, CloudFormation. Usa el perfil productivo. Ejecutarlo con autorización de lectura y con el código del mismo build en un directorio de trabajo privado.

```bash
set -euo pipefail
umask 077
: "${key_inventory:?Define el inventario privado}"
policy_directory=$(mktemp -d)
uv run --locked python -m infra.production_policy import < "$key_inventory" > "$policy_directory/import.json"
```

Revisar el documento `ProductionKeyImport` con IAM Access Analyzer. Autorizar solo esa política temporal en el ejecutor. Preparar el conjunto IMPORT de las dos claves con ese rol mediante TemplateBody, sin publicar el archivo en S3. Comprobar que la plantilla de importación cabe en 51.200 bytes y exigir dos importaciones, ninguna otra acción y correspondencia de KeyId por propósito. Tras aprobación y ejecución, comprobar IMPORT_COMPLETE, habilitar protección contra eliminación y comprobar IN_SYNC en ambas claves. Retirar la política temporal incluso ante una detención. Detenerse ante cualquier diferencia y conservar recibos e identificadores.

## Instalación

```bash
uv run --locked python -m infra.production_policy installed < "$key_inventory" > "$policy_directory/installed.json"
```

Revisar los tres documentos por separado con IAM Access Analyzer. Rechazar cualquier hallazgo sin resolver, versión inesperada, privilegio adicional o permiso de alterar el límite. Comprobar las políticas y la confianza instaladas con una segunda lectura antes del cambio.

| Documento | Instalación autorizable |
|---|---|
| InvoicingProductionReplication | Límite administrado externo en la ruta raíz para `invoicing-replicate-production`. Nunca adjuntarlo al ejecutor. |
| ProductionFoundation | Ejecutor de la base. Cubre configuración de los cuatro depósitos sin escritura de ciclo de vida en certificados, tabla y metadatos de dos claves. |
| ProductionIdentities | Mismo ejecutor. Rol de réplica limitado, delegación exclusiva a S3 y política de inventario de restauración. |

Repetir `cdk diff --method template --exclusively` con el mismo build. Exigir once altas y cero cambios o bajas de claves. Revisar por separado los permisos de la pila y el destino de la réplica. Volver al [selector del despliegue manual](deploy_prod.md#despliegue-manual-con-sso) solo con la aprobación del diferencial y el mismo HEAD. Si CloudFormation rechaza una acción, identificarla antes de cambiar el generador. No recurrir a permisos generales.

## Verificación y retorno

Confirmar las 13 identidades, protección de la pila y tabla, PITR, cifrado, bloqueo y las dos reglas de réplica. Para C090, con autorización independiente escribir evidencia sintética inocua por origen y verificar llegada, versiones, cifrado, retención y lectura de recuperación en destino. Evitar prefijos de trabajo de la API. La evidencia fiscal puede quedar retenida siete años. No forzar su borrado.

Ante un error, detener la instalación, retirar permisos temporales y conservar el inventario de recursos retenidos. No borrar ni recrear claves, depósitos o tabla. Conciliar las importaciones y consultar el estado y los eventos de la pila antes de una nueva decisión. La aceptación de Stage 2 en C105 se comprueba por separado contra el inventario conciliado. No emitir ni habilitar consumidores durante esta operación.
