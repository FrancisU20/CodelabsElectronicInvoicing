# #259 · Preparación del primer piloto

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Resumen

**No habilitar la emisión en ambiente 2.** El 20 de diciembre de 2026 se contrastó el candidato local `e814207` con la operación de dev `e3222ad`. El candidato incorpora correcciones que todavía no están desplegadas. Se identificaron componentes esenciales inactivos en la plantilla sintetizada con valores de ejemplo. No se consultó ni modificó la cuenta productiva.

## Archivos e invariantes

| Control | Cambio | Comprobación |
|---|---|---|
| C011, C043 · §9 y P-10 | [M2M](../../src/invoicing/handlers/m2m_handler.py) descuenta la duración de las consultas de autorización al emitir URL de carga y descarga | Una lectura de siete segundos concedía 300 segundos adicionales. Ahora concede 293. Se conserva la lectura fuerte y el rechazo ante agotamiento |
| C103 · §10 e invariante 12 | [Selección de correo](../../src/invoicing/application/delivery/guarded_email_sender.py) exige la disponibilidad del adaptador de SES | Sin adaptador se elige Brevo solo con permiso, saldo y circuito disponible. Sin alternativa se difiere. La cuota sigue separada de la admisión |
| C073 · §10.5 | [Prueba de plantilla](../../tests/unit/test_codelabs_templates.py) para 04 | Se mantiene el correo genérico sin fijar la plantilla de factura según [T3.1](../reviews/T3.1.md). El servicio conserva el RIDE base. La marca específica de 04 exige un catálogo por familia |
| C104, C105 · §11 | [Diagnóstico independiente de Stage 2](../../tools/check_pilot_template.py) | Distingue funciones, origen de los eventos, audiencia y configuración de contingencia. No cambia la síntesis, la promoción ni el estado de las funciones |

## Pruebas

### Candidato local

Los cuatro ejemplos de vigencia y proveedor fallaron sobre la base previa. Pasaron después de las correcciones, junto con los controles de caché, permisos cruzados, cuotas y supresión. La revisión reprodujo y corrigió dos falsos positivos del diagnóstico, una cola ajena y una audiencia de certificación deshabilitada. Se contrastó el origen de publicación contra el stream de producción y el de certificación en memoria.

Guard sin hallazgos. Ruff correcto y 991 archivos con formato válido. Mypy sin errores en 768 archivos. Distribución, síntesis con cuentas ficticias y 1.769 pruebas locales correctas. Se excluyeron las integraciones. [Trazabilidad](../architecture/TRACEABILITY.md).

Para 03, 05, 06 y 07 se revisaron las pruebas locales de plantilla, destinatario y contenido, incluidos total de la nota de débito, guía sin importe y total retenido. La prueba de [RIDE con marca](../../tests/acceptance/test_branded_ride.py) examina la salida del generador. La selección efectiva de 04 conserva el diseño base. Antes de habilitar cada familia revisar la presentación para ese cliente. Se mantiene la restricción productiva de 03.

### AWS dev, exclusivamente lectura

| Control | Observación | Límite |
|---|---|---|
| Versión | Stack en UPDATE_COMPLETE, paquete cotejado en 17 funciones, seis mapeos activos, cinco destinos programados y dos integraciones | Evidencia del [despliegue anterior](issue-259-celcer-delivery.md) |
| C042 | El inicio de changes respondió 410 FEED_RESYNC_REQUIRED. Snapshot devolvió 509 documentos únicos en seis páginas con el mismo corte. El cursor de ese corte devolvió 200 con cero eventos posteriores | Lectura con feed.read. Concurrencia y sufijo no vacío cubiertos en local |
| C011 y C043 | Consulta del documento y dos URL con documents.read. XML autorizado y RIDE recuperados con 200, versión específica, no-store y huellas abreviadas coincidentes con las registradas. Vigencia declarada de 299 segundos. Ambos accesos devolvieron 403 al repetirlos pasados cinco minutos | Sin deshabilitar al cliente en AWS. Bloqueo, aislamiento y tiempo consumido por autorización probados en local |
| C012 | De 23:01 a 23:05 UTC, muestreo de hasta 150 entradas por función. 206 entradas en 11 de 17 grupos sin coincidencias con los patrones de XML, correo, identificadores, credenciales y URL firmada | Las 17 funciones usan PassThrough. X-Ray no devolvió trazas de la API en la ventana. El control se limita a la muestra y al contrato de colas |
| Operación | 41 alarmas OK con acciones, siete DLQ con conteo aproximado cero y PITR habilitado en la tabla dev | No se consumieron mensajes. La configuración no demuestra una restauración |
| C103 | Cuotas de SES en dev de 50.000 al día y 14 por segundo, tres envíos acumulados en las últimas 24 horas | No se abrió la salida ni se envió correo. La cuota no se traslada entre cuentas |

El titular confirmó la aprobación de contratos y regiones con constancia disponible para el primer piloto (C097), sin revisión documental independiente en esta comprobación. También confirmó que el primer piloto no exige IP fija (C102). Revisar al cambiar cliente, proveedor o región.

## Control previo al piloto

Ejecutar desde la raíz con la ruta exacta de la plantilla de la aplicación del ensamblado que se pretende evaluar. Repetir tras cada cambio. El comando no llama a AWS.

```sh
uv run --locked python -m tools.check_pilot_template "$stage2_template"
```

Con la configuración de ejemplo devolvió código 1 y doce indicadores agrupados en los controles de salida existentes.

| Grupo | Resultado del diagnóstico | Condición para continuar |
|---|---|---|
| Identidad y custodia | Audiencia de marcador y función de custodia ausente | Alta independiente de cliente, emisor, certificado y serie con identidad de operación separada del ERP |
| Publicación y despacho | Publicador y cinco consumidores inactivos | Acreditar las rutas de eventos y su funcionamiento antes de abrir admisión. No basta con cambiar la audiencia |
| Recuperación | Conciliador y barrido de admisiones inactivos | Acreditar ejecución, alarmas, vaciado y recuperación en la versión que se vaya a promover |
| Correo | Conciliación de créditos desactivada y contingencia sin configurar | Completar la composición de proveedores y plantillas. Verificar remitente, permisos, eventos y capacidad de contingencia antes de abrir el canal |

El diagnóstico anterior corresponde a la configuración predeterminada. El [perfil de preparación](issue-259-pilot-profile.md) incorpora los proveedores, el catálogo y la conciliación horaria bajo activación explícita. La comprobación local mantiene cerrada la escritura del ERP. Faltan las verificaciones físicas y la decisión de apertura.

## Dictamen de aceptación y pendientes

| Casos de [T5.16](T5.16.md) | Evidencia | Responsable y siguiente decisión |
|---|---|---|
| P-01, P-04, P-06, P-07, P-08, P-13 y P-14 | Suite local y antecedentes documentados de replay, incertidumbre, ambiente, custodia, conflicto, cuota y orden | Desarrollo y Operaciones deben cotejar el candidato que se despliegue |
| P-10 y P-11 | Controles locales más las lecturas del despliegue actual | Operaciones debe repetir el humo tras promover el cambio a dev |
| P-02, P-03, P-05, P-09 y P-12 | Falta el ensayo físico de T5.15 | Operaciones debe repetir dos veces el mismo corte fuera de AWS dev, conciliar, medir RPO y RTO, verificar réplica y ejecutar cambio y retorno con las aprobaciones de cada paso |
| P-15 | [Volumen funcional local](issue-259-dev-readiness.md) aprobado. Pendiente capacidad del firmante y consumo técnico atribuible | Operaciones debe medir en aislamiento, sin enviar volumen a Celcer. La factura real de AWS se concilia tras el primer cierre |

## Desviaciones y preguntas para el arquitecto

No se habilita ningún destino. El piloto de producción requiere resolver el perfil de operación, acreditar la réplica, cerrar T5.15 y P-15, revisar la versión integrada y obtener autorización independiente. La revisión de referencias a 30 días y la conciliación de la primera factura consolidada son seguimientos posteriores. No se reemitieron comprobantes ni se reactivaron simuladores.
