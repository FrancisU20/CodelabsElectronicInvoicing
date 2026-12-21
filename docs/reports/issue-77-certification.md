# #77 · Preparación de la API para Celcer

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Alcance y estado

Piloto funcional de T3.12 sobre la base `12387bc`. Pendiente de publicación, despliegue y aceptación fiscal. Ningún comprobante enviado en esta preparación. No se ha modificado AWS ni se han usado certificados.

La [guía de producción](../runbooks/deploy_prod.md#piloto-interactivo-en-celcer) remite hoy a dev. La descripción siguiente corresponde a la pila retirada. El cliente de certificación pertenece a su propio pool y solo obtiene lectura y escritura de documentos. Se exponen ocho rutas JWT para seis familias, consulta y corrección. La API requiere además la autorización del cliente para el emisor. La configuración desactivada deja cero rutas, incluido el webhook.

El stream de salida, el despacho interactivo, la consulta de autorización, la entrega física y la conciliación atienden el piloto. La firma crea trabajo de entrega que debe terminar aunque el comprobante carezca de destinatario. Se excluyen el importador, el despacho masivo y los proveedores de correo. El monitor regional de tokens de dev permanece limitado a dev.

## Verificación local

- Ruff, formato, mypy sobre src y mypy estricto sobre src, infra, simulators y tests sin hallazgos.
- Las pruebas de [aislamiento](../../tests/unit/infrastructure/test_certification_pilot.py) cubren el marcador exclusivo, el apagado, la autenticación, las rutas y los consumidores. La suite terminó con 1313 pruebas aprobadas y 37 excluidas por el filtro de integración. Una síntesis sin contacto confirmó que AlarmEmail exige entrada protegida.
- CDK con inventario sintético y el mismo CLI de Quality. De diez plantillas comparadas con la base, solo cambia Stage 2 de certificación al habilitar el piloto. Las de dev y producción fiscal son idénticas. El resultado local no acredita capacidad en AWS ni aceptación del SRI.

## Bloqueos comprobados

- El [build de master](https://github.com/FrancisU20/CodelabsElectronicInvoicing/actions/runs/49075159555) omitió la síntesis de publicación y la subida. No contiene artefactos. Falta configurar el inventario de publicación y generar un paquete verificable desde la revisión promovida.
- La inspección de solo lectura no encontró las stacks de certificación, el parámetro de versión del bootstrap previsto, el rol de ejecución ni la política administrada prevista. El [generador de permisos](../../infra/bootstrap_policy.py) no cubre Stage 2. Operaciones debe revisar y autorizar los permisos acotados antes de cualquier despliegue.
- Pendientes la comprobación de la réplica, el alta segura del emisor, el corte de serie y las pruebas T3.12. El cierre de #77 requiere las evidencias de T3.13.

## Verificación previa de infraestructura

El 16 de diciembre de 2026 se verificaron las identidades de los perfiles de operación antes de las consultas. Las dos referencias del inventario privado coinciden con las salidas de réplica de la stack de evidencia. La clave de certificación está habilitada. Queda por demostrar la réplica de un objeto tras desplegar el origen.

Lambda y Service Quotas informaron una cuota regional de 10 ejecuciones simultáneas y 10 sin reservar. La consulta de historial de la cuota no devolvió solicitudes. La plantilla sintetizada reserva 21 unidades.

| Función | Reserva |
|---|---:|
| Reconciliación | 6 |
| Despacho interactivo | 4 |
| Consulta de autorización | 4 |
| Entrega | 2 |
| Importación | 2 |
| Despacho masivo | 2 |
| Barrido de admisión | 1 |

Las reservas de funciones con disparadores desactivados también cuentan. [Lambda exige dejar 100 unidades sin reservar](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html). Con las reservas actuales, el mínimo regional para desplegar solo certificación es 121. Volver a medir antes del despliegue. La cuota es compartida y no acredita rendimiento fiscal.

La petición de 121 fue rechazada por Service Quotas con `IllegalArgumentException`. La API exige superar la cuota estándar de 1.000 aunque la cuota aplicada sea 10. El historial siguió vacío tras el rechazo. La verificación previa debe usar el valor aplicado en Lambda.
