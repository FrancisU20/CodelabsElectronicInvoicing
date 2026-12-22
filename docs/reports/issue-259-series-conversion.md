# #259 · Cambio de modalidad de una serie sin uso

## Resumen
La serie productiva se inicializó antes de existir la numeración automática y el alta impide cambiarla. Se añade una operación administrativa que convierte una serie 01 sin uso y conserva su corte. También permite volver antes de la primera reserva. Se amplía la columna de cantidad del RIDE, que partía el valor en dos líneas.

## Archivos
| Componente | Cambio |
|---|---|
| `application/series/change_series_numbering.py` | Comparación con el contador del alta y reemplazo condicional de `COUNTER` y `NUMBERING` |
| `application/series/initialize_series.py` | Construcción del contador inicial compartida |
| `composition/initialize_series.py` | Operación `change_numbering`. Se rechazan opciones desconocidas |
| `adapters/ride/branded_invoice_layout.py` | Cantidad de 42 a 62 puntos, descripción de 172 a 152 |

La función conserva sus permisos `GetItem` y `PutItem` sobre la serie. Sin recursos, rutas públicas ni cambios de IAM.

## Invariantes de AGENTS.md tocados
| Invariante | Garantía | Prueba |
|---|---|---|
| 5 | El corte y el siguiente número se conservan en ambos sentidos | `test_unused_series_reverts_to_the_original_counter_and_converts_again` |
| 3, 6 | Un turno, hueco o avance bloquea el cambio, también si aparece tras la lectura. Una reserva previa lo bloquea. Una reserva simultánea se informa para conciliar | `test_used_series_cannot_change_numbering`, `test_reserved_number_blocks_conversion`, `test_series_used_after_the_check_keeps_its_numbering`, `test_reversal_reports_a_number_assigned_after_the_check` |

## Pruebas
- `uv run --locked ruff check .` sin errores. `ruff format --check .` verificó 1035 archivos.
- `uv run --locked mypy src infra simulators tests` sin incidencias en 795 archivos.
- `pytest -m "not integration"` aprobó 1961 pruebas. 37 de integración excluidas.
- `fab guard --target origin/dev` sin hallazgos. Síntesis de CDK con cuentas ficticias correcta.
- Se representó en local el RIDE de la factura de aceptación. La cantidad ocupa una línea.

En una copia se alteró por separado cada una de estas diez guardas y falló al menos una prueba: reserva antes y después de escribir, origen de la marca, igualdad del contador, versión de turno, campos de uso, autorización vacía, autorización guardada, referencia en la repetición y conflicto de escritura. Las condiciones sobre `frozen`, `reconciledRun`, modalidad y marca son defensa adicional y no tienen prueba de mutación propia.

## Límites
La admisión externa no escribe en el contador. Una factura externa admitida entre la lectura y la transacción no provoca conflicto. Condicionar cada admisión al contador añadiría contención con el despacho. El [procedimiento](../runbooks/deploy_prod.md#cambiar-la-modalidad-de-una-serie) exige el ingreso cerrado y un inventario antes y después. La función comprueba solo la reserva del siguiente número, antes y después de escribir. Los números posteriores, los documentos admitidos sin número, las cabeceras y los claims se revisan en ese inventario.

## Desviaciones de la arquitectura
Ninguna. §7.2 y ADR 015 incorporan la operación aprobada por el titular.

## Preguntas para el arquitecto
Ninguna.

## Pendiente para Francisco
Autorizar por separado el despliegue en dev, la promoción a master, el despliegue productivo cerrado y la conversión de la serie. Esta entrega no accedió a producción.
