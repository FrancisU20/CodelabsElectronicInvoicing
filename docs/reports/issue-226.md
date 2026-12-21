# #226 · Retención en aceptación aislada

La suite de admisión en dev fallaba en PutObject al crear el anclaje. El diario solicitaba retención GOVERNANCE y la infraestructura temporal solo activaba el versionado. El almacenamiento temporal ahora habilita Object Lock al crear el bucket. El diario conserva su política de retención.

Solo se registra la limpieza después de crear un bucket nuevo cuyo nombre se genera para la prueba con prefijo, propietario y sufijo aleatorio. Se exige que HeadBucket haya respondido 404. La eliminación de versiones y marcadores exige ese formato de nombre, el propietario esperado y las versiones enumeradas. Se usa la excepción GOVERNANCE solo en esa operación. El cambio se limita a los recursos de la suite. Sin cambios de IAM, controles de los buckets de aplicación ni configuración desplegada.

## Verificación

Pruebas locales de creación, rechazo de un nombre existente y rechazo de otro propietario. En dev se reprodujo el fallo antes de la corrección y después pasaron los dos casos de interrupción de admisión, tras la reserva y tras la decisión. La combinación de relojes simulados y retención con vencimiento absoluto requiere revisar las fechas de las pruebas al repetirlas. La suite usa tablas y buckets independientes de los del servicio. No acredita capacidad fiscal ni el estado de las tablas de restauración.

Una reversión de la fixture volvería a impedir los ensayos con retención. No modifica objetos persistentes.
