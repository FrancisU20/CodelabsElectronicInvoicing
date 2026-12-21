# Issue #38 · Republicación de diferimientos fiscales

> **Entorno retirado.** Las referencias al despliegue anterior de dev se conservan como evidencia. Para operaciones actuales aplicar el [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo).

El despacho de dev mostraba una espera de alrededor de 49 segundos hasta la pasada siguiente del reconciliador, aunque el efecto ya había calculado un diferimiento corto. Las lecturas adicionales confirmaron que la intención fiscal terminó en `DONE` con `publishCount=2`. La telemetría histórica no permite determinar qué condición impidió avanzar en la primera ejecución. El [informe de investigación](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/55) registra esa evidencia.

## Diferimiento y envío

`OutboxPublisher._defer_effect` conserva la transacción de estado y sus efectos. Después de confirmarla, ejecuta el callback original, cuando existe, y publica la misma intención fiscal mediante `_publish`. El redrive obtiene el lease con `PUBLISHING` y el control de versión vigentes, calcula `DelaySeconds` redondeando hacia arriba desde `due_at` e incrementa `publishCount` al confirmar la publicación. Si el plazo excede 900 segundos, la intención queda para el reconciliador. Tras una publicación exitosa, el vencimiento de respaldo cuenta desde la entrega programada. El despacho inicial sigue inmediato. La programación inicial de autorización y la cadencia de los efectos de entrega se conservan.

Los consumidores interactivo, bulk y de autorización reciben `sqs:SendMessage` únicamente para su cola propia. El consumidor bulk usa la cola de ese carril para esta republicación. Los publicadores y el reconciliador conservan su enrutamiento de respaldo.

## Observabilidad

El consumidor registra un evento por mensaje procesado, con `messageId`, la huella corta de `intentId`, `operation`, `ApproximateReceiveCount` y el resultado. Una excepción registra el tipo y conserva `RETRY` y la métrica de fallo. Las pruebas comprueban los campos y que el log omite el cuerpo del mensaje y los identificadores fiscales. El despacho emite `dispatch_deferred` con `reason` y `delayMs` para relacionar el motivo con la ejecución del consumidor. Los motivos son `context`, `register`, `attempt`, `slot` y `not_before`.

Los casos existentes de espera de serie y backoff de autorización verifican ahora el mismo plazo contra el mensaje enviado a la cola. La prueba de respaldo cubre 899.001 segundos, redondeados a 900, y un diferimiento superior al máximo de SQS. La prueba de slot confirma que el worker envía una sola vez después de procesar la republicación sin invocar el reconciliador.

## Verificación

- Ruff y formato sobre 616 archivos.
- Mypy sobre `src infra simulators tests`, 528 archivos fuente.
- Pytest sin integración, **763 aprobadas y 26 deseleccionadas**.
- `cdk synth DevStage/invoicing-dev-stage2` con `infra/targets.example.json`, cuentas de ejemplo y `--no-lookups`. Síntesis local verificada.
- `fab guard --target origin/dev` sin hallazgos.

### Mutaciones aisladas

Control positivo de dos pruebas. Se verificó la ruta de ambos módulos importados en la copia, con `PYTHONPATH=<árbol mutado>/src:<árbol mutado>` y `PYTHONDONTWRITEBYTECODE=1`. Se aplicó y restauró cada mutación de forma independiente. La copia quedó sin `__pycache__`.

| Mutación | Prueba que falló | Resultado |
|---|---|---|
| Quitar la republicación del diferimiento | `test_slot_deferral_is_redriven_after_its_retry_delay_without_the_reconciler` | No se registró el mensaje retrasado. Salida 1. |
| Quitar el motivo del log de diferimiento | `test_p14_waiting_for_a_slot_keeps_the_following_number_out` | Faltó `reason` en el evento. Salida 1. |

## Verificación pendiente en dev

Tras el próximo despliegue autorizado, correlacionar un diferimiento por slot con su republicación en 1–2 s y comprobar que el documento llega a `AUTHORIZED` sin intervención y con una sola recepción. Verificar el replay del mismo comprobante y conservar la admisión, el secuencial y la evidencia fiscal. Esta corrección se validó localmente y permanece sin desplegar.
