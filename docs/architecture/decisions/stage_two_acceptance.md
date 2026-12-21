# Cierre de la etapa 2 por alcance entregado

La campaña en dev con proveedores simulados se cerró antes del [ADR 013](dev_celcer.md). Conservar su evidencia. Repetir los casos de fallo solo en local o CI aislada.

## Decisión

La etapa 2 se acepta con evidencia de factura individual en `dev`. El cierre incluye el efecto único ante pérdida del mensaje de cola y la barrera de supresión antes del envío. Los casos de §17 que dependen de etapas posteriores se mantienen como criterios de esas entregas.

| Etapa | Evidencia exigida |
|---|---|
| 2 | P-01, P-02(a–c) para factura individual, pérdida y recuperación de mensajes de P-03, P-04, P-10, P-11 y barreras de P-12(a,c,d) en un entorno aislado. |
| 3 | Reentrega sobre factura autorizada con identidad durable. Es el punto de partida para la secuencia 1 de P-03. |
| 4 | P-02(a–c) sobre lotes en línea y por manifiesto. |
| 5 | P-03 secuencia 1 con PITR y conciliación desde el diario, P-02(d–e) y P-12 completo con conmutación, drenaje, conteos C1/C2 y reapertura por proveedor. |

La suite de T2.12 usa la API del piloto para las comprobaciones públicas, y compone los casos de uso con DynamoDB, S3 y SQS aislados para las interrupciones deterministas. Los dobles de tiempo, SOAP y correo permiten controlar las ventanas de fallo. La aceptación en `dev` y los criterios de salida a producción se verifican de forma independiente.

## Responsabilidad

Francisco aprobó el cierre por alcance entregado. El reporte T2.12 registra la ejecución de la etapa 2. Los responsables de las etapas posteriores adjuntan la evidencia indicada antes de sus cierres.
