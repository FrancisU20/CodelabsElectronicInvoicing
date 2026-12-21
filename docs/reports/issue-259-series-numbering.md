# #259 · Numeración de facturas por serie

## Resumen
La API conserva el número enviado por el cliente en EXTERNAL. En AUTOMATIC el cliente omite `secuencial` y consulta el número tras la adjudicación. Se mantiene el 202 con la misma identidad de admisión. Se prohíbe cambiar de modalidad al repetir el alta.

## Archivos
| Componente | Cambio |
|---|---|
| admission, invoice_handler | Validación individual y por fila, respuesta posterior a la adjudicación |
| series, composition/initialize_series | Alta, exclusión entre modalidades, asignación condicional, clave estable |
| restore | Reconstrucción de la asociación desde evidencia fiscal |

## Invariantes de AGENTS.md tocados
| Invariante | Garantía | Prueba en test_series_numbering.py |
|---|---|---|
| 1, 2, 13 | Una reserva gana el cursor tras la admisión | test_automatic_competing_transactions_only_one_reserves_cursor |
| 3, 5, 6 | El claim conserva el código y precede a la exposición | test_automatic_claim_after_crash_keeps_key_and_hides_reservation |
| 4, 7 | La restauración comprueba firma, intento, claim y autorización en la serie correcta | test_restore_before_automatic_assignment_rebuilds_signed_batch_number |

## Pruebas
P-14 parcial. También se cubren alta externa previa al contador, mezcla de modalidades y agotamiento terminal por fila. Ejecución local adicional con manifiesto de 500 filas, repetición del POST y despacho en orden inverso al manifiesto. Se observaron 500 firmas, 500 recepciones simuladas, números únicos del 1 al 500 y cursor 501. Se avanzó el reloj virtual dos segundos entre facturas. Esta ejecución comprueba continuidad y no mide capacidad concurrente de AWS.

- `uv run --locked ruff check .` pasó.
- `uv run --locked ruff format --check .` verificó 1032 archivos.
- `uv run --locked mypy src` pasó en 502 archivos. El análisis ampliado pasó en 794.
- `fab guard --target origin/dev` sin hallazgos. QA con `pytest -m "not integration"` aprobó 1939 pruebas.
- Síntesis aislada de dev comparada con CloudFormation. La base conserva 12 recursos y Stage 2 conserva 199. Solo cambia Code en 17 funciones.

## Aceptación en dev

El 21 de diciembre de 2026 se desplegó `f14f2ec` en Stage 2 de dev-celcer. Los eventos de CloudFormation registran solo las 17 funciones. La serie 001-996 tipo 01 no tenía filas ni versiones de claims y se inicializó en `AUTOMATIC` con corte cero.

| Control | Observado |
|---|---|
| Admisión y repetición | Dos respuestas 202 para la misma clave y cuerpo, un solo documento. La segunda con `Idempotent-Replay` |
| Número | 000000001, ausente en `ACCEPTED` y visible desde `NUMBER_CLAIMED`. Un claim con el código numérico de la clave |
| SRI | Un intento `RECIBIDA` y autorización observada a los 29,1 s del envío |
| Evidencia | Firma y XSD válidos. El comprobante autorizado coincide con el firmado. RIDE descargado por la API |
| Cierre | Siguiente número 2, turno libre, colas vacías, 41 alarmas en OK, cero errores de Lambda. Sin correo |

Una factura acredita el flujo funcional. La concurrencia, el agotamiento y la recuperación conservan su evidencia local.

## Desviaciones de la arquitectura
ADR 014 actualizado para permitir un único numerador por serie a elección del titular. Se conserva el turno único. Una revocación posterior a la reserva y anterior al claim requiere conciliación y mantiene bloqueada la serie según el procedimiento de dev. El alta exige verificar ausencia de trabajo histórico previo al marcador de modalidad.

## Preguntas para el arquitecto
Ninguna para una serie nueva en dev.

## Pendiente para Francisco
La aceptación en Celcer quedó verificada. La transición de una serie productiva preexistente y la apertura fiscal quedan fuera del despliegue de dev.
