# #259 · Verificación de los nueve controles del primer piloto

## Resumen

**Dictamen de T5.16 desfavorable para abrir la emisión.** El candidato derivado de `bb1d412` corrige cuatro fallos reproducibles y mantiene cerrada la escritura del ERP. Codelabs asume la custodia completa del piloto según [ADR 015](../architecture/decisions/production_pilot.md). La apertura fiscal sigue siendo una decisión separada del titular.

Se usaron datos ficticios en local y se consultó por SSO únicamente la configuración de los destinos en la cuenta de evidencia. Sin lecturas de objetos, cambios en AWS, accesos a la cuenta productiva, emisiones ni correos. El código de esta revisión aún requiere integración y verificación del paquete correspondiente.

## Controles y responsables

| Control | Estado | Resultado y condición de cierre |
|---|---|---|
| C082 | Parcial | Desarrollo verificó la carga funcional y los accesos con caché fría en memoria. Operaciones debe medir recursos, cuotas y costo atribuible en aislamiento. La conciliación de la factura de AWS continúa después del lanzamiento. |
| C087 | Pendiente | Operaciones requiere dos restauraciones físicas independientes de un mismo corte. El [ADR 013](../architecture/decisions/dev_celcer.md) excluye AWS dev. No se identificó un destino de ensayo autorizado. |
| C088 | Parcial | La verificación local bloquea rutas y grupos incorrectos. Falta acreditar el cambio y retorno con generación operativa, escritores drenados, conciliación y el mapa de grupos ligado al expediente. |
| C089 | Pendiente | No hay medición física de pérdida de datos ni de tiempo de recuperación. Las duraciones de las pruebas locales no miden RPO ni RTO. |
| C090 | Parcial | Se leyeron cifrado, versiones, políticas y conservación en los dos destinos. Resolver las diferencias descritas abajo y acreditar réplica efectiva y recuperación. |
| C103 | Parcial | Los tres consumidores requieren la ruta de pausa en la plantilla. Falta verificar en el canal del piloto remitente, cuotas, permisos, credenciales de contingencia, eventos y entrega. |
| C104 | Parcial | Se revisaron los quince escenarios y el cambio local. El dictamen requiere las mediciones físicas y la revisión de la versión integrada. |
| C105 | Parcial | La escritura continúa cerrada. Operaciones debe probar alarmas, inventario, vaciado, conmutación y reversión con la versión autorizada. |
| C106 | Pendiente | Tras la aceptación, el titular autoriza por separado el ambiente 2, emisor, certificado, serie, corte y primer envío legítimo. |

## Archivos e invariantes

- [Paquete](../../src/invoicing/adapters/recovery/stage2_package.py) y [topología](../../src/invoicing/adapters/recovery/stage2_topology.py). El emisor aprobado y el único grupo permitido se contrastan con los trabajadores. Una asignación válida con el ARN anterior en el publicador podía superar el control y bloquear los eventos. Se exige la misma ruta al evaluar el cambio y el retorno. Se conserva el vínculo específico de los ensayos locales.
- [Grupos de recuperación](../../src/invoicing/ports/state/bulk_recovery_groups.py). Síntesis, arranque, comprobación de plantilla y recuperación comparten el mapa del piloto. Un desplazamiento enviaba el trabajo a otro grupo. El [procedimiento](../runbooks/restore.md#primer-piloto-de-codelabs) exige también cotejar la huella del mapa que recibe el adaptador físico.
- [Reactivación de correo](../../src/invoicing/composition/reactivate_issuer_mail.py). Se valida el emisor antes de acceder a su reputación. El [verificador](../../tools/check_pilot_template.py) exige el parámetro de pausa correcto en entrega, ingreso de eventos y conciliación. La admisión fiscal permanece separada de la cuota de correo.
- [Trazabilidad](../architecture/TRACEABILITY.md) de §7.4, §8, §10, §11 y §17. No se ampliaron permisos, rutas, variables desplegadas ni dependencias. La clave `WORKER_GENERATION` pertenece al ensayo retirado. El perfil todavía carece de una generación operativa revisada para efectuar la conmutación.

## Configuración de evidencia

Operaciones verificó la cuenta antes de la lectura. Los depósitos de diario y evidencia fiscal tenían versionado, Object Lock, bloqueo de acceso público y cifrado KMS. La clave habilitada coincide con la referencia del ambiente en el inventario y tiene rotación. La política de cada destino contempla la versión del depósito, la réplica de objetos y etiquetas para el rol esperado. La del diario requiere evaluar la conservación por prefijo. El depósito fiscal tiene retención predeterminada de siete años en modo GOVERNANCE.

| Destino | Diferencia con [storage.py](../../infra/storage.py) |
|---|---|
| Diario | Solo se observó la expiración de eventos de correo a 90 días. Faltan las reglas previstas para `manifests/`, `restores/` y `admissions/`. Tampoco se observaron las denegaciones específicas de omisión de retención para manifiestos y admisiones. |
| Fiscal | Se observaron cinco reglas coincidentes. Falta la expiración por prefijo `signing/`. La protección específica de `claim/` está presente. |

La expiración puede afectar versiones anteriores. Antes de aplicarla se necesita inventario de versiones y revisión de retención y exclusiones. No se ha determinado la antigüedad de los objetos ni se ha inferido pérdida de información. Las políticas observadas no prueban permisos efectivos de extremo a extremo.

El verificador de Stage 2 no recibe la fundación de origen. Una permutación de los dos ARN ficticios de KMS permite sintetizar reglas con la clave del ambiente equivocado. Antes de promover, contrastar las dos reglas del ensamblado exacto con la salida de la cuenta de evidencia para ese ambiente. El [procedimiento de recuperación](../runbooks/restore.md) mantiene el bloqueo si difieren. Falta comprobar el origen autorizado, una versión replicada y su restauración.

## Pruebas y aceptación

| Verificación | Resultado |
|---|---|
| Guard, Ruff y formato | Sin hallazgos. 1.000 archivos con formato correcto en la revisión final |
| Mypy | Sin errores en 492 archivos de src y 773 del conjunto de CI |
| Paquete y síntesis | Distribución y rueda generadas. CDK con cuentas ficticias, 223 recursos en la aplicación piloto, 18 trabajadores con tabla y uno sin ella. Ocho plantillas predeterminadas sin diferencias de recursos al excluir el paquete de funciones |
| Pruebas sin integración | 1.805 aprobadas y 37 excluidas. Las diez comprobaciones negativas iniciales fallaron antes de aplicar el cambio |
| Recuperación en memoria | Dos ejecuciones de 198 casos aprobados cada una. Incluyen cambio y retorno, escritor anterior, grupos y rutas. Sin tablas físicas |
| Revisión técnica | Se corrigieron los cuatro hallazgos de código. La revisión posterior comprobó también los seis casos de ruta de pausa ausente o de otro ambiente |

### P-15 en memoria

Se reutilizó la [carga local](../../tests/acceptance/multi_issuer_load.py) con un emisor, un lote de 500, reinicio al importar 250 filas y 20 ventas de caja en otra serie durante el despacho. Firma con material ficticio, SOAP local, reloj controlado y clientes de almacenamiento y credenciales en memoria. En el segundo ensayo del candidato cada operación utilizó un firmante recién inicializado. Los máximos por segundo corresponden al reloj de prueba.

| Indicador | Base | Candidato | Candidato sin reutilizar caché |
|---|---:|---:|---:|
| Documentos con identidad, firma, XML y PDF verificados | 520 | 520 | 520 |
| Ventas durante el despacho | 20 | 20 | 20 |
| p95 de admisión local de caja en ms | 0,702 | 0,587 | 1,459 |
| Consultas simuladas por servicio a STS, SSM y S3 del firmante | 1 | 1 | 520 |
| Pico observado por segundo y servicio | 1 | 1 | 2 |
| Reintentos internos de autorización | 0 | 0 | 0 |
| Reintentos internos de emisión | 500 | 500 | 500 |

El despacho registró una recepción por clave y 499 esperas de turno. Se verificaron 43.153 lecturas fuertes y 13.937 transacciones confirmadas por ejecución. El pico local se mantuvo por debajo de los presupuestos de T4.17. Queda por medir la concurrencia de funciones frías y el consumo técnico en un entorno aislado. El [modelo por mil](issue-259-volume-cost.md) conserva su alcance original.

### T5.16

| Escenarios | Evidencia del candidato y condición restante |
|---|---|
| P-01, P-04, P-06, P-07, P-08, P-13, P-14 | Regresiones locales de repetición, incertidumbre, ambiente, custodia, conflicto, correo y orden. Conservar los antecedentes de la [matriz](T5.16.md). |
| P-10 y P-11 | Comprobaciones locales. En la base desplegada, ambos enlaces pasaron de HTTP 200 a 403 tras expirar. La lectura produjo 509 documentos únicos en seis páginas y permitió continuar desde el corte. |
| P-02, P-03, P-05, P-09, P-12 | Recuperación lógica local. Faltan el mismo corte físico por duplicado, las barreras en destino, la conciliación y el retorno verificable. |
| P-15 | Volumen funcional local verificado. La prueba técnica aislada sigue abierta. Celcer queda excluido de las pruebas masivas. |

## Preguntas para el arquitecto

El [ADR 015](../architecture/decisions/production_pilot.md) recoge la decisión de custodia del titular. Antes del cambio físico se requiere decidir y verificar la generación operativa y el aislamiento de escritores. La revisión del código no autoriza la emisión.
