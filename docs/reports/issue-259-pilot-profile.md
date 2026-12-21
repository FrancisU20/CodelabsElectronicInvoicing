# #259 · Preparación y decisión de salida del piloto

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Resumen

Este informe registra la preparación anterior a la integración. Consultar el [dictamen de los nueve controles](issue-259-pilot-gates.md) para el estado actualizado del piloto.

**Preparación local aprobada. Emisión en ambiente 2 bloqueada.** Las pruebas se hicieron con datos ficticios en la rama de dev. No se consultaron cuentas, enviaron correos, emitieron comprobantes fiscales ni crearon claves o recursos. La prueba funcional de volumen está cerrada. La capacidad real del firmante y la recuperación física requieren evidencia independiente.

| Control | Estado | Evidencia y acción que falta |
|---|---|---|
| C005 · Integración | Verificado | PR #263 integrado en `bb1d412`. Quality aprobado y 17 funciones verificadas en dev |
| C082 · P-15 | Parcial | Dos ensayos de 520 documentos. Queda medir arranques en frío, cuotas y consumo técnico atribuible en aislamiento |
| C087 · T5.15 | Pendiente | Ejecutar dos restauraciones físicas del mismo corte con destinos e identificadores independientes |
| C088 · Cambio y retorno | Parcial | Se corrigió el mapa del piloto y se demostró el bloqueo del escritor anterior en memoria. Falta cambiar y retornar físicamente |
| C089 · RPO y RTO | Pendiente | Medir pérdida máxima y tiempo real desde la congelación hasta el servicio recuperado |
| C090 · Réplica | Pendiente | Probar en la cuenta de evidencia acceso separado, integridad, versiones y restauración |
| C103 · Correo | Parcial | SES y Brevo conectados en la plantilla. Faltan remitente, cuotas, permisos efectivos, comprobación de la credencial compartida y recepción de eventos reales |
| C104 · T5.16 | Pendiente | Dictamen de salida desfavorable hasta repetir los 15 casos sobre la revisión integrada con la evidencia faltante |
| C105 · Corte y reversión | Parcial | Perfil preparado con admisión cerrada. Faltan inventario, prueba operativa de alarma, vaciado, corte y retorno |
| C106 · T5.17 | Pendiente | El titular autoriza por separado la apertura y el alta de emisor, credencial y serie |

## Archivos e invariantes

El [ADR 015](../architecture/decisions/production_pilot.md) precisa §10.2. El [perfil](../../infra/production_pilot.py) se limita a la fundación y al ambiente fiscal previstos. El [ensamblado](../../infra/stage2_stack.py) conecta el publicador, los cinco consumidores, el grupo de recuperación del emisor, la custodia y las plantillas. Se usa la auditoría existente. La capacidad de Brevo no genera una alarma en la pila de certificación inactiva.

El [acceso](../../infra/pilot_api.py) separa los clientes de ERP y custodia. La aplicación rechaza escrituras incluso con un token de mayor alcance. El [rol de consulta](../../infra/stage2_permissions.py) carece de escritura sobre datos fiscales, el alta de credenciales queda acotada al emisor y el firmante tiene una denegación explícita para etiquetas de otro emisor. Un mensaje ajeno en una cola válida no ejecuta efectos ni bloquea al vecino. La prueba comprueba la respuesta parcial del lote.

El [trabajador de correo](../../src/invoicing/composition/mail.py) conserva la plantilla renderizada si se usa Brevo. Carga la referencia de envío bajo demanda. El [conciliador](../../src/invoicing/composition/brevo_reconcile.py) usa su propia variable de configuración. La revisión de [C103](issue-259-pilot-mail.md) sustituye la separación original de secretos. Ambos roles leen el mismo parámetro y el receptor del webhook queda separado.

## Pruebas

El perfil sintético se construye en [test_production_pilot.py](../../tests/unit/infrastructure/test_production_pilot.py). La síntesis sin consultas externas produjo 223 recursos en la plantilla de la aplicación del piloto. Al omitir el perfil, los recursos de las ocho plantillas se mantuvieron iguales a la base, salvo el código Lambda y la ruta del artefacto.

```sh
uv run --locked python -m tools.check_pilot_template --prepared "$stage2_template"
uv run --locked python -m tools.check_pilot_template "$stage2_template"
```

La primera validación devolvió 0. La segunda devolvió 1 con `erp-write-closed`. En la revisión original se rechazaba reutilizar la ruta del saldo. C103 ahora exige esa misma ruta para ambos consumidores y rechaza separarlas, ampliar permisos, retirar el emisor o desconectar SNS o el webhook. Se comprueban conexiones declaradas, no permisos efectivos de AWS.

| Verificación local | Resultado |
|---|---|
| Guard, Ruff y formato | Sin hallazgos. 997 archivos con formato correcto |
| Mypy | 492 archivos en src y 773 incluyendo infraestructura, simuladores y pruebas |
| Paquetes y CDK | Distribución y rueda construidas. Síntesis predeterminada y del piloto correctas |
| Pruebas sin integración | 1.792 aprobadas y 37 excluidas |
| Restauración aislada en memoria | 174 casos aprobados en cada una de dos ejecuciones |
| Regresión de recuperación | Antes fallaba al abrir la tabla del piloto. La corrección conserva el grupo, rechaza destinos ajenos y prohíbe escribir sobre el origen |

### P-15 con un emisor

Se reutilizó el [ensayo de carga](../../tests/acceptance/multi_issuer_load.py) con un emisor sintético, lote de 500, reinicio en 250, 20 ventas de caja y reloj controlado. Se usaron firmas reales con un certificado ficticio. SOAP, STS, SSM y S3 se sustituyeron localmente. Cada ejecución comprobó la clave, el XML firmado, la firma incluida en el XML de autorización, la huella y la clave visible en el PDF.

| Indicador | Base | Candidato |
|---|---:|---:|
| Documentos con firma, autorización sintética y RIDE verificados | 520/520 | 520/520 |
| Ventas de caja durante el despacho del lote | 20/20 | 20/20 |
| p95 de admisión de caja en memoria | 0,513 ms | 0,578 ms |
| Máximo de recepción a autorización en el reloj de ensayo | 5 s | 5 s |
| Reintentos internos de consulta de autorización | 0 | 0 |
| Reintentos internos de emisión | 500 | 500 |
| Lecturas fuertes y transacciones confirmadas en memoria | 43.153 y 13.937 | 43.153 y 13.937 |

Cada ejecución hizo una llamada simulada por servicio a STS, SSM y S3 para recuperar el material de firma en un único proceso. Este dato no predice la concurrencia de funciones frías. Se registraron 499 esperas de turno del lote y una recepción por clave. Los tiempos locales no constituyen un SLA. Se mantiene el [modelo por mil](issue-259-volume-cost.md) y la conciliación de la factura real queda para el primer cierre.

## Operación, retorno y límites

1. Verificar cuenta, versión, cuotas, trazabilidad, suscripciones y segregación de roles. No conectar consumidores a trabajo previo sin reconciliar. Un perfil con API de consulta puede ejecutar efectos ya encolados.
2. Ejecutar [T5.15](T5.15.md) en aislamiento autorizado y conservar las pruebas del mismo corte. El ADR 013 excluye reinstalar el ensayo retirado en AWS dev. Seguir el [procedimiento de restauración](../runbooks/restore.md), bloquear el escritor anterior y validar el origen del stream en el destino.
3. Repetir el [dictamen de aceptación](issue-259-pilot-readiness.md) sobre el paquete integrado. Siguen pendientes las pruebas físicas de P-02, P-03, P-05, P-09 y P-12 y la medición de P-15. Operaciones debe acreditar alertas y entrega antes de abrir el canal.
4. Mantener cerrada la admisión hasta la aprobación de T5.17. La habilitación de escritura exige un cambio revisado. No basta con agregar una audiencia. Al iniciar el piloto, conciliar una operación legítima en la serie confirmada con el ERP.
5. Ante discrepancias, cerrar nuevas admisiones, preservar evidencia, drenar y conciliar antes de volver a la versión validada. Si hubo escrituras en otra tabla, prohibir el retorno directo a una copia anterior. Conservar las mismas identidades fiscales y resolver primero la incertidumbre.

## Preguntas para el arquitecto

La revisión independiente de la preparación local concluyó sin bloqueantes abiertos. La autorización de operación y el ensayo físico quedan separados. El ERP piloto y la observación de varias empresas en producción siguen el calendario del titular.
