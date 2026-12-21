# Dictamen de preparación del bloque 5c · revisión `1ab1e4516fef1bd3aeafcb6d7a7f8741dafd7b76`

> **Antecedente histórico.** Este documento conserva el diagnóstico de su revisión. Para operar, aplicar el [mapa vigente](../architecture/decisions/dev_celcer.md#mapa-operativo). Los comandos, pendientes y permisos de esta campaña no se trasladan al entorno actual.

## Alcance

Este dictamen revisa la preparación del bloque 5c sobre la revisión indicada. Se basa solo en el expediente sanitizado: informes T5.14 y T5.15, guía de recuperación, decisión de aislamiento del ensayo y el código y las pruebas adjuntos (`runtime.py`, `rehearsal_writer.py`, `stage2_package.py`, `stage2_topology.py`, `rehearsal_target.py`, `rehearsal_workers.py`, `stage2_functions.py`, `test_rehearsal_workers.py`).

No se ejecutó ninguna comprobación. Los hechos operativos citados proceden del expediente. La revisión de 5a y 5b ya existe y no se repite aquí. Este dictamen no concede autorizaciones de operador ni sustituye las aprobaciones de congelación, validación, conmutación o retorno. Tampoco convierte la autorización general del ensayo aislado en aprobación de una compuerta.

## Decisión

| Acción | Dictamen |
|---|---|
| 1. Integrar la composición local | **Favorable**, con observaciones no bloqueantes (O1 a O4). |
| 2. Desplegar en dev solo la plantilla pasiva apagada | **Favorable condicionado**. No ejecutar hasta cumplir P1 a P7 y contar con la autorización expresa del titular para esa creación. P8 se verifica después. |
| 3. Habilitar tráfico y ejecutar dos PITR | **Desfavorable**. Quedan bloqueos B1 a B9. Requiere una nueva revisión de código y un nuevo dictamen. |

No se ha acreditado FREEZE. El despliegue pasivo no la requiere y tampoco la produce. La pausa de recursos vacíos o del control de correo no es evidencia de FREEZE.

## 1. Integración de la composición local

La rama `deployment == "rehearsal"` de `create_functions` produce 20 funciones:

- 18 vinculadas a la tabla protegida mediante `RehearsalWriter`.
- 2 sin variables.
- Todas con concurrencia reservada cero.
- Roles que solo pueden escribir en sus logs.
- Un único permiso adicional: la lectura del stream por el publicador.
- Un mapeo con `enabled=False`.

La prueba fija los cinco tipos de recurso permitidos y rechaza el stream literal en `read_package`. Según el expediente, las plantillas de la factoría de funciones de dev, certificación y producción no cambian. La integración no tiene efecto operativo.

**Observaciones:**

- **O1.** `_bound` fija `AWS_REGION="us-east-1"`. En cambio, `RehearsalTarget.variables` usa `targets.write_region` y la pila se crea con `targets.dev`. La prueba solo demuestra la vinculación si ambas regiones coinciden en el ejemplo. En ejecución, una discrepancia hace fallar `_isolated_storage` de forma cerrada.
  - Corrección recomendada: derivar la región de `stack.region`.
  - Antes de P8 hay que confirmar que ambas regiones coinciden en el inventario privado.
- **O2.** `_require_passive_roles` excluye las sentencias de logs sin comprobar su recurso. Conviene exigir que apunten al grupo de logs propio de cada función.
- **O3.** La rama de ensayo crea `custody` sin pasar por la guarda `invoicing:signingCustody`. Es aceptable en modo pasivo, porque no tiene permisos ni material de firma. Debe constar en la decisión de aislamiento y es una condición de B2.
- **O4.** El expediente no informa mutaciones para este incremento. Se recomienda mutar por separado:
  - la reserva cero;
  - `enabled=False`;
  - la comparación literal `"rehearsal"` frente a `NAMESPACE`;
  - las comprobaciones de identidad del stream.

## 2. Despliegue de la plantilla pasiva en dev

Hay que cumplir todas estas condiciones antes de crear el conjunto de cambios:

| Condición | Método de verificación |
|---|---|
| **P1 · Revisión y huella.** El expediente no vincula la huella `a28b74b2b633da28` con `1ab1e45`. | Sintetizar desde un árbol limpio de `1ab1e45` con dependencias bloqueadas. Registrar por huella las entradas privadas: origen, identidad, generación y stream. Recalcular la huella sobre la plantilla del propio conjunto de cambios. Cualquier diferencia exige explicar las entradas o revisar de nuevo. |
| **P2 · Punto de entrada.** El expediente no incluye la aplicación que construye `RehearsalTarget` a partir del contexto. | Aportar ese código a revisión. Demostrar que en este despliegue solo admite el origen del ensayo (`run_id == source`) y que rechaza una identidad, generación o stream ausentes. |
| **P3 · Cambio exacto.** | Leer el conjunto de cambios con paginación completa. Debe contener solo altas, sin modificaciones, reemplazos ni importaciones, y solo los cinco tipos revisados. Según el código son 81 altas: 20 funciones, 20 roles, 20 políticas en línea, 20 grupos de logs y un mapeo; deben confirmarse contra la plantilla. El mapeo debe estar deshabilitado y las 20 funciones con reserva cero. No debe haber permisos de invocación, URL, reglas ni colas. La protección de terminación debe estar activa antes de ejecutar. |
| **P4 · Rol de ejecución dedicado**, como el de los simuladores. | Releer la política y la confianza del rol. Debe confiar solo en CloudFormation y no tener políticas administradas. Debe limitarse a los nombres exactos de los recursos de P3. `PassRole` solo puede aplicarse a los 20 roles nuevos y hacia Lambda, sin alcance sobre los roles de simuladores, custodio, inventario o servicio activo. Pasar Access Analyzer sin hallazgos. |
| **P5 · Nombres libres.** Los simuladores ya ocupan el mismo prefijo. | Hacer una lectura regional del nombre de la pila, las 20 funciones, los 20 roles y los 20 grupos de logs. Contrastarla con los recursos de simuladores ya creados. |
| **P6 · Paquete de código.** | El paquete arm64 debe coincidir con los archivos de `1ab1e45` e incluir las correcciones de #241 y #242. Si hay que publicar el activo en el almacenamiento de CDK, esa escritura debe estar dentro de la autorización. |
| **P7 · Reversión.** Los grupos de logs tienen nombre fijo y conservación, así que sobreviven a un rollback y bloquean un reintento. Tampoco hay constancia en AWS de que el mapeo deshabilitado se cree con solo los tres permisos de stream concedidos. | Preparar el procedimiento de fallo: inventariar los recursos sobrantes, no borrar nada sin autorización y revisar los nombres antes de reintentar. |

**P8 · Verificación posterior (solo lectura).** Comprobar:

- `CREATE_COMPLETE` con las mismas altas.
- Concurrencia física cero en las 20 funciones.
- Un único mapeo sobre ese stream, en estado deshabilitado.
- Ninguna URL, política de recurso ni configuración de invocación asíncrona.
- 18 funciones vinculadas al origen del ensayo, 2 sin variables y ningún ajuste de proveedor.
- Una simulación de políticas de los 20 roles nuevos que deniegue el acceso a la tabla, los buckets, los parámetros y las claves del ensayo y del servicio activo.

El verificador de topología fallará porque el mapeo está deshabilitado. Ese resultado es el esperado y no debe forzarse.

## 3. Habilitación de tráfico y dos PITR

| Bloqueo | Condición y verificación |
|---|---|
| **B1 · Compuertas** | Sin FREEZE acreditada ni operador autorizado. Se necesitan las cinco evidencias de `FreezeProof`, una pausa efectiva y aprobaciones independientes con digest para FREEZE, VALIDATE, SWITCH y el retorno, cada una registrada por su custodio. La autorización general no las sustituye. |
| **B2 · Composición con tráfico** | La plantilla pasiva no concede acceso a datos y rechaza proveedores. Hace falta una revisión nueva con permisos limitados a la copia, los buckets y el control de correo exclusivo del ensayo, y con rutas a los simuladores. Debe definir el comportamiento de SOAP sin `SRI_SIMULATOR_URL` y el de las dos funciones sin variables. `custody` no debe tener material de firma. Se verifica con un dictamen sobre ese diff y una simulación de denegación hacia el servicio activo. |
| **B3 · Enlace del stream** | `read_package` rechaza el stream literal y `Stage2Topology` exige un mapeo habilitado. Una copia PITR nace sin stream, por lo que la etiqueta solo se conoce tras activarlo. Revincular la pila es parte de SWITCH y queda bajo la tercera compuerta. Antes hay que revisar un lector operativo, verificar externamente la identidad física del destino y demostrar cómo se contiene al publicador (paso 7 de la guía). Con `TRIM_HORIZON`, conviene evaluar la reproducción del historial retenido. |
| **B4 · Separación de ambas ejecuciones** | La pila y los nombres físicos son fijos, así que solo admiten una vinculación a la vez. Hay que decidir y registrar una de dos opciones: ejecuciones secuenciales con rotación de generación y drenaje acreditado, o recursos distintos por ejecución. En ambos casos, separar las escrituras de cada ejecución sobre el diario sellado. |
| **B5 · Procedencia** | Las dos ejecuciones deben usar destinos nuevos desde el mismo segundo UTC. `worker_generation` debe configurarse antes de cada solicitud, la procedencia debe capturarse durante CREATING y TABLE debe reanudarse en ACTIVE (#225). Las copias anteriores quedan fuera del ensayo. |
| **B6 · Control de escritura** | El control heredado por cada copia debe permanecer inhabilitado hasta que el custodio fije la nueva identidad, ejecución y generación. También debe acreditarse la separación efectiva de los roles de operador, custodio, inventario y trabajadores. `generation_key=WORKER_GENERATION` debe quedar registrado. |
| **B7 · Aislamiento y drenaje** | Falta la evidencia de `previous_writers`, de la exclusión de escritores de otros servicios y de efectos externos, y de la denegación a trabajadores obsoletos. El estado de un mapeo o la ausencia de métricas no prueban la pausa. |
| **B8 · ERP, correo y conciliación** | Faltan el diario y el corte ERP sintéticos, las listas de supresión, la conciliación de ADMISSIONS, OWNERS, REFERENCES, SERIES y DELIVERIES y la comprobación física del correo tras la corrección de entregas. |
| **B9 · Capacidad y costo** | Habilitar el tráfico requiere reservas que salen de una concurrencia sin reservar compartida con el dev activo. No hay presupuesto configurado. Hay que verificar la capacidad antes de habilitar y medir RPO, RTO y el costo real de cada ejecución. Los tiempos de aprovisionamiento no son RTO. |

Cualquier cambio de código posterior a `1ab1e45` invalida este dictamen para las acciones 2 y 3.
