# Permisos de despliegue para Celcer

## Preparación

Este procedimiento corresponde al despliegue manual de #77 y sustituye únicamente la selección de la política de ejecución genérica en el [bootstrap](accounts.md#ejecutar-el-bootstrap-con-permisos-acotados). Requiere autorización antes de modificar AWS. Verificar la identidad SSO, la región y los destinos de réplica del inventario privado. Exigir un ensamblado verificado de master que incluya el piloto y el apagado sin recursos dependientes de la API. La audiencia inicial es `certification-disabled`. No desplegar si aparecen recursos de producción fiscal en el diff de las stacks exclusivas.

Comprobar antes del primer despliegue si existe [AWSServiceRoleForAPIGateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/using-service-linked-roles.html). Si falta, detenerse hasta que operaciones autorice y verifique su alta por separado. El rol es compartido en la cuenta y el ejecutor fiscal carece de permiso para crearlo.

El modo `deployed` consulta únicamente el perfil `codelabs-invoicing-prod` que aloja certificación. El generador consume `INVOICING_CDK_TARGETS` desde el entorno privado. Ejecutar con salida protegida, sin compartir el archivo ni incorporarlo al repositorio.

```sh
umask 077
policy_directory=$(mktemp -d)
uv run --locked python -m infra.certification_policy initial > "$policy_directory/initial.json"
```

El JSON agrupa siete documentos independientes por nombre. Revisar cada documento con IAM Access Analyzer antes de instalarlo. Extraer cada valor por separado. Ante error de validación o discrepancia con el inventario, detenerse.

| Aplicación | Documentos |
|---|---|
| Límites externos administrados por operaciones | `InvoicingCertificationWorkers`, `InvoicingCertificationReader`, `InvoicingCertificationReplication` |
| Políticas adjuntas al rol de ejecución de CloudFormation | `CertificationIdentities`, `CertificationFoundation`, `CertificationProcessing`, `CertificationAccess` |

Crear los límites con esos nombres en la ruta raíz. No adjuntarlos como permisos del rol de despliegue. Usar exclusivamente las cuatro políticas de ejecución en la lista de políticas del bootstrap. No combinar con `InvoicingCdkExecution`, otras políticas administradas, permisos en línea ni permisos de administrador. Si se encuentra un bootstrap en uso, detenerse antes de modificarlo. Verificar la confianza exclusiva en CloudFormation y el control de quién puede pasar el rol. Conservar las versiones anteriores en el registro privado.

## Activación

1. Seguir el [procedimiento manual](deploy_prod.md#despliegue-manual-con-sso) con diff exclusivo de la fundación de certificación. Preparar secretos y control de correo antes de Stage 2. Verificar cuota Lambda y parámetro protegido de alarmas.
2. Revisar Stage 2 de certificación con el piloto apagado. Debe haber una API HTTP sin autorizadores, integraciones, etapas ni rutas. Comprobar que las funciones estén sujetas a sus límites y los consumidores estén apagados.
3. Tras crear la stack, generar la segunda versión. El comando verifica STS y consulta CloudFormation con el perfil previsto. Rechaza identificadores ausentes, ambiguos o mal formados.

```sh
uv run --locked python -m infra.certification_policy deployed > "$policy_directory/deployed.json"
```

4. Exigir que solo cambie `CertificationAccess`. Comprobar el identificador de la API, las rutas subordinadas y los permisos de entrega de logs condicionados al servicio. Revisar y autorizar esa versión antes de instalarla. Usar un nuevo build verificado con la audiencia administrada para activar solo Stage 2 de certificación.
5. Verificar las etiquetas de pertenencia de CloudFormation durante las altas, el registro de accesos, el límite de cada rol y el aislamiento frente a producción. Detenerse ante una denegación. Conservar la acción y la categoría de recurso sin datos sensibles.

## Reversión

Retirar acceso del cliente y drenar pendientes antes de desactivar. Mantener la versión con el identificador físico mientras CloudFormation retira los recursos dependientes. Confirmar que no quedan rutas ni consumidores activos antes de restaurar la versión inicial. No retirar los límites de roles existentes ni borrar claves, tablas, evidencias o colas. Si la API se reemplaza hay que volver a verificar el identificador.

## Primera alta fallida

Si falla la creación inicial, impedir nuevos intentos y esperar a que CloudFormation termine la reversión. Revisar los eventos y el inventario físico de recursos retenidos, incluidos grupos de logs, tabla, claves y buckets. Conservar la plantilla y las políticas aplicadas. Ante un bloqueo de reversión, resolver primero el permiso puntual con revisión independiente. Si quedan recursos con nombre fijo, preparar su importación compatible y revisar el diff antes de cualquier acción. Detenerse si no es viable conservar los datos. Requerir autorización independiente para intervenir recursos retenidos. Nunca forzar el borrado ni reutilizar un nombre sin comprobar el propietario.
