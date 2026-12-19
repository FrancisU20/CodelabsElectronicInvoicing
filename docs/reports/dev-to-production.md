# Plan de salida de facturación electrónica

**Corte del 19 de diciembre de 2026. Fase activa 1 · Estabilizar dev.** Las fases 2 y 3 están bloqueadas hasta aceptar la anterior. Este registro ordena la ejecución del [plan técnico](../IMPLEMENTATION_PLAN.md). Los números de etapa y de prueba conservan su significado original.

## Estado de dev

- Las dos copias PITR y la tabla activa coincidieron en los 4.155 eventos y las 520 cabeceras del ensayo. El control de origen rechazó ambas copias sin constancia previa, como exige [T5.15](T5.15.md).
- Se verificaron el enrutamiento al simulador y la repetición de reentrega, solicitud de anulación y resultado por API. Hubo una referencia por operación y un intento fiscal.
- La API respetó el orden entre un lote y caja en la misma serie. Se autorizó una operación de control en otra serie. Al reutilizar ese número en una operación nueva, la API admitió el lote y devolvió el conflicto al consultar el documento. Una lectura fuerte de DynamoDB confirmó los dos eventos del historial. La alarma volvió a OK sin intervención.
- La [matriz actualizada](T5.16.md) distingue lo observado por API, lo ejecutado sobre DynamoDB y S3 temporales y lo que requiere recuperación integral. Se comprobaron el bloqueo con una URL real de prueba y la continuidad de admisión con saldo de correo cero.
- De los nueve trabajos, tienen evidencia técnica suficiente los puntos 2, 3, 4, 5, 6 y 7. Siguen abiertos 1, 8 y 9. Se mantienen sin cambios los criterios de entrada a certificación y producción.

### Nueve puntos de cierre de dev

Los números de esta lista identifican trabajos de cierre. La [matriz de aceptación](T5.16.md) conserva los quince casos P-01 a P-15. Las comprobaciones técnicas de un punto no sustituyen el dictamen de la fase.

| Punto | Resultado | Evidencia y condición pendiente |
|---|---|---|
| 1. Recuperación formal | Parcial | [Dos copias técnicas](T5.15.md) y [verificador de cambio y retorno](issue-232.md) con lectura de la ruta actual. Las 20 funciones coinciden con el inventario. El control local de #242 está integrado. Ninguna de las 18 configuraciones con tabla declara una variable de generación. Falta acreditar procedencia, destino único y ensayo integral de recuperación con responsables y dictamen de 5c. No se ejecutó la conmutación |
| 2. Custodia de firma | Comprobada en dev | [Alta, renovación, cambio y firma](issue-215.md). Dos facturas autorizadas por el simulador, una por modalidad. XML archivado y certificado verificados |
| 3. Indisponibilidad prolongada | Comprobada con simulador | Dos horas reales de respuestas demoradas. Una recepción y recuperación automática. NO_MATCHES se comprobó por separado con reloj controlado |
| 4. Alerta a los 60 minutos | Comprobada en dev | Alerta a los 3.624,799 segundos. Acción de CloudWatch correcta y entrega registrada por SNS |
| 5. Corrección por API | Comprobada en dev | Revisión 2 autorizada con la misma clave fiscal. Repetición idempotente y perfil restituido |
| 6. Fallo de correo y cuota | Comprobados en dos recorridos | Reentrega ambigua y resolución por evento en la aplicación desplegada. Agotamiento y recarga en almacenamiento aislado. El simulador de dev no consulta el saldo de Brevo. [P-13](T5.16.md) cubierto para dev |
| 7. Bloqueo y expiración | Comprobados en dev | El cliente bloqueado no pudo emitir otro enlace. El anterior expiró en S3. Se verificó la recuperación del acceso |
| 8. Costo por mil | Parcial | [Componente PUT](stage-4-dev-evidence.md) estimado en USD 0,06542 por mil. Se midió también la duración facturable de Lambda. [T4.27](T4.27.md) compara también 36 minutos con drenaje y referencia posterior, con distinta configuración del corte. Cost Explorer solo entregó datos diarios estimados. Falta conciliar consumo atribuible y tarifas aplicables |
| 9. Aceptación integral | Abierta | [Revisión técnica](T5.16.md) con evidencia suficiente para 9 de 15 casos. Cinco requieren recuperación física y uno costo integral. El paquete comparado coincide con los archivos Python de `src/invoicing` de `0e56f30`. La revisión `8299b66` cambia o añade 19 archivos Python en ese directorio. Falta el dictamen del candidato |

## Evidencia anterior

- Se verificaron seis familias por API. En la repetición continua, 500 facturas masivas y 20 de caja llegaron a AUTHORIZED con simuladores. El importador se recuperó del corte en 250 y los dos conflictos de entrega se resolvieron automáticamente.
- Se integraron la [conservación del origen de restauración](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/227) y la [retención en las pruebas](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/228). Pasaron los 25 casos aislados en AWS dev. No quedaron tablas ni buckets temporales de esa suite. Se conservan las dos copias PITR facturables del ensayo técnico.
- Dev sigue en validación. Falta cerrar la matriz operativa, especialmente recuperación formal y costos. No hubo envíos a Celcer ni cambios en producción durante este cierre.

## 1. Dev con simuladores

**Objetivo**. Acreditar el comportamiento de la API completa en una revisión identificada. La evidencia histórica de las [etapas 0 y 2](../reviews/stages-0-2-closure.md) es la base. Una prueba local no certifica capacidad en AWS. La revisión de un PR tampoco prueba que esa versión esté desplegada.

| Orden | Trabajo y referencia | Evidencia actual | Condición para terminar |
|---|---|---|---|
| 1.1 | API y seis familias · #77 | [Seis autorizaciones simuladas y seis entregas](stage-3-acceptance.md), reinicio del cliente y expiración de enlace | Revisar la corrección, la reentrega tras fallo del proveedor y el bloqueo comprobados en la [matriz](T5.16.md) |
| 1.2 | Lotes y operación · #83, #115, #148, #158–160 | [100 y 500 completados y 500 repetidos sin pausa](stage-4-dev-evidence.md). Corte retirado. Reintentos automáticos comprobados | Conciliar el costo comparable y revisar los resultados de carga del candidato |
| 1.3 | Recuperación · #124, #225, #232 | [Dos restauraciones técnicas](T5.15.md). Se identificó pérdida del resumen de procedencia en ACTIVE | Verificar la [corrección de #225](https://github.com/FrancisU20/CodelabsElectronicInvoicing/pull/227) en una ejecución nueva. Ensayar congelación, recuperación, supresión, conciliación, reversión y medición de RPO y RTO sin riesgo para el origen |
| 1.4 | Firma · #215 | [Alta, renovación, drenaje, cambio de modalidad y firma comprobados](issue-215.md) | Incluir en el dictamen de dev. El certificado real corresponde a certificación |
| 1.5 | Aceptación de dev · T5.16 | [P-01 a P-15](T5.16.md) parciales | Registrar evidencia y dictamen para cada caso, versión desplegada y resultado de regresión. Conciliar incidencias abiertas con los cambios ya integrados |

Cada trabajo se contabiliza una sola vez. Los ensayos de recuperación que cubren varios casos se enlazan desde la matriz. Los incidentes se registran bajo el bloque correspondiente. El [límite vigente](../architecture/decisions/batch_limit.md) es 500 por lote nuevo. El lote cancelado de 10.000 permanece aislado y no se reutiliza. La marca de cierre de un lote no cierra P-15.

## 2. Certificación con el SRI real de pruebas

**Entrada**. Dev aceptado y candidato identificado. Verificar el despliegue efectivo, la audiencia, el emisor habilitado y la firma antes de transmitir. El certificado real permanece fuera de dev.

1. Validar la ruta de [certificación interactiva](../runbooks/deploy_prod.md#piloto-interactivo-en-celcer) en Celcer, ambiente fiscal 1. Guardar resultados de recepción, autorización, rechazos y consultas para las seis familias. Conciliar XML, RIDE y referencias con el ERP.
2. Cerrar la diferencia funcional del piloto. [CERTIFICATION_ROUTES](../../infra/pilot_api.py) expone ocho rutas y excluye las de lotes. El [destino](../../infra/stage2_target.py) distingue la vía interactiva de la activación general. Revisar los permisos, consumidores y límites específicos de certificación antes de habilitar el flujo masivo. No habilitar producción mediante ese cambio.
3. Probar un lote de 500 contra Celcer. Comprobar una identidad por venta, reintentos, resultados terminales, conciliación, tiempos y costo. Resolver toda discrepancia y repetir los casos afectados.

**Salida**. Evidencia fiscal de pruebas para el candidato, revisión de resultados y procedimiento de reversión ensayado. No inferir aceptación del SRI a partir de un simulador.

## 3. Producción controlada

**Entrada**. Certificación aceptada, versión trazable y autorización explícita para producción según [T5.17](../IMPLEMENTATION_PLAN.md) y la [guía de despliegue](../runbooks/deploy_prod.md).

1. Contrastar el paquete con la versión certificada. Revisar permisos, cuotas, réplica, alertas, respaldo, certificado, remitente y último secuencial del ERP. Acordar responsable y punto de retorno.
2. Habilitar de manera acotada un emisor y una serie autorizados. Verificar la primera operación legítima en ambiente fiscal 2 y conciliar la respuesta antes de ampliar tráfico.
3. Ampliar gradualmente solo con salud operativa y conciliación. Ante una discrepancia de identidad, evidencia o recepción, contener el flujo afectado y conservar los resultados. Una reversión de software no deshace un comprobante emitido.

**Salida**. Operación supervisada y conciliada, con responsables y procedimiento de incidentes verificados.
