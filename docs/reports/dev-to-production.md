# Plan de salida de facturación electrónica

## 1. Validación de dev

El [ADR 013](../architecture/decisions/dev_celcer.md) establece un único destino de facturación en AWS dev, conectado al SRI de pruebas en ambiente fiscal 1. Las instalaciones anteriores de simulación y recuperación están retiradas. Los resultados obtenidos antes del cambio conservan su alcance original. No recrear esos recursos ni usar copias, colas o documentos de pruebas anteriores.

| Frente | Evidencia al 20 de diciembre de 2026 | Condición de cierre |
|---|---|---|
| Firma y custodia | Codelabs administra el certificado en el entorno aislado. La API separa las facultades de administración y el acceso REST del ERP. [Seis familias autorizadas](stage-3-acceptance.md) | Mantener la comprobación por emisor, ambiente y generación |
| Volumen y caja | [Carga multiempresa](issue-259-extreme-load.md), [escala y contención](issue-259-scale-validation.md) y [reinicio a mitad del lote](issue-259-dev-readiness.md) | Conservar las mediciones locales separadas de cualquier compromiso de servicio en AWS |
| Recuperación | [Controles de procedencia](issue-225.md), [conmutación](issue-232.md) y [regresión de recuperación](issue-259-dev-readiness.md) | Contrastar las [dos ejecuciones del mismo corte](issue-259-pilot-gates.md), el retorno, la conciliación y RPO/RTO. La excepción temporal de dev terminó |
| Entrega | [Codelabs en Celcer](issue-259-celcer-delivery.md). Dos avisos de 01 recibidos con XML y RIDE de marca. Salida cerrada | Acreditar el canal de cada emisor, supresiones, eventos y cuotas antes de abrirlo |
| Costo | [Modelo aprobado por 1.000 terminales](issue-259-volume-cost.md) | La conciliación de cargos efectivos tiene seguimiento independiente. P-15 mantiene sus requisitos de medición |
| Aceptación conjunta | [Matriz histórica T5.16](T5.16.md) y [auditoría de preparación](issue-259-dev-readiness.md) | Registrar la revisión, el responsable y el resultado de cada caso. Emitir el dictamen del candidato con las evidencias pendientes resueltas |

Los simuladores de SOAP y correo son exclusivos de pruebas aisladas en local o CI. Las pruebas de volumen, estrés, reinicios y fallos inducidos deben ejecutarse sin conectividad con el SRI ni credenciales fiscales reales. El [máximo de 500 filas por lote](../architecture/decisions/batch_limit.md) es un límite de admisión de la API.

## 2. Certificación funcional en dev

1. Seguir el [procedimiento de dev Celcer](../runbooks/dev_celcer.md). Confirmar cuenta, revisión, audiencias, perfil, certificado, generación y corte por tipo antes de una validación autorizada. Utilizar solo datos de prueba y custodia de Codelabs.
2. Reutilizar la evidencia de las seis familias y las relaciones entre sus documentos. Comprobar recepción, consulta, autorización, XML, firma, RIDE, idempotencia y avance del turno. Registrar aparte los casos excepcionales pendientes de #77. No forzar rechazos ni retransmitir para generar evidencia.
3. No enviar cargas de volumen a Celcer ni dividirlas en solicitudes individuales. No habilitar un piloto adicional en otra cuenta. Ante incertidumbre, consultar la clave original y preservar la evidencia.

La salida requiere el dictamen del candidato y el procedimiento de retorno verificado. La autorización fiscal de pruebas no abre producción.

## 3. Producción controlada

El [dictamen previo](issue-259-pilot-readiness.md) documenta una revisión anterior. Aplicar el [perfil de producción](../architecture/decisions/production_pilot.md) sobre los recursos instalados. Mantener la emisión cerrada hasta la autorización expresa. No repetir la instalación de la base ni de Stage 2. Comprobar la plantilla de la aplicación con el diagnóstico de Stage 2 antes de abrir el acceso del ERP. La síntesis general y la validación de procedencia del ensamblado no acreditan que los consumidores estén activos.

**Entrada**. Certificación aceptada, versión trazable y autorización explícita para producción según [T5.17](../IMPLEMENTATION_PLAN.md) y la [guía de despliegue](../runbooks/deploy_prod.md).

1. Contrastar el paquete con la versión certificada. Revisar permisos, cuotas, réplica, alertas, respaldo, certificado, remitente y último secuencial del ERP. Acordar responsable y punto de retorno.
2. Habilitar de manera acotada un emisor y una serie autorizados. Verificar la primera operación legítima en ambiente fiscal 2 y conciliar la respuesta antes de ampliar tráfico.
3. Observar el comportamiento multiempresa con tráfico legítimo, alarmas y métricas por emisor. La conciliación de cargos reales y la revisión a 30 días son seguimientos posteriores a la apertura. Ampliar gradualmente solo con salud operativa y conciliación. Ante una discrepancia de identidad, evidencia o recepción, contener el flujo afectado y conservar los resultados. Una reversión de software no deshace un comprobante emitido.

**Salida**. Operación supervisada y conciliada, con responsables y procedimiento de incidentes verificados.
