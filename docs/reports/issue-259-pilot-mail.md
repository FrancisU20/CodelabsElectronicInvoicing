# T5.17 · C103 · Credencial del piloto de correo

## Resumen

El [ADR 015](../architecture/decisions/production_pilot.md) unifica la credencial de facturación de Brevo. SES es el proveedor principal. El trabajador de entrega solo obtiene el secreto si selecciona la contingencia. El conciliador de saldo y el trabajador de entrega validan la misma ruta de producción. El secreto de autenticación del webhook es independiente.

## Archivos e invariantes

| Área | Cambio | Invariantes |
|---|---|---|
| `production_pilot.py`, `mail.py`, `brevo_reconcile.py` | Ruta única y validación previa a la lectura | 7, 10 |
| `infra/stage2_mail.py` | Los dos roles reciben la referencia por su variable propia. Se conserva el acceso limitado al ARN de SSM y al contexto de descifrado de la clave de datos | 7, 10 |
| `tools/check_pilot_template.py` y pruebas del piloto | Se rechazan rutas distintas, lectores adicionales, lecturas amplias y pérdida del contexto de SSM en las políticas de la plantilla | 7, 8, 10, 12 |
| Arquitectura §10.2, ADR 015, trazabilidad y perfil | Cuota compartida y control de activación | 8, 12 |

## Pruebas

La prueba del contrato anterior cambia por decisión del titular. Se mantiene el rechazo de una combinación de credenciales incompatible y la comprobación de permisos del ERP. Cuatro pruebas reprodujeron el desajuste antes de la corrección. La revisión posterior reprodujo además una lectura con recurso global que evitaba la validación literal de la ruta. El nuevo caso falla ante el verificador anterior y pasa con el corregido. El control de plantilla comprueba la estructura generada. Los permisos efectivos deben verificarse tras el despliegue.

```text
Guard: no findings.
All checks passed!
1015 files already formatted
Success: no issues found in 497 source files
Success: no issues found in 784 source files
1903 passed, 37 deselected in 81.82s (0:01:21)
SYNTH_OK
```

El primer perfil automático de QA incluyó casos de integración sin configuración de cuenta. Se repitió con el selector del repositorio que excluye integración y aprobó 1.903 pruebas. La comprobación física autorizada es independiente de esa suite.

## Operación

La lectura del saldo desde el parámetro cifrado y la consulta de remitentes devolvieron HTTP 200. El saldo observado era de 300 créditos en el plan compartido con la web. SES en producción admitía 50.000 correos diarios y 14 por segundo. Es una observación de capacidad, sin reserva garantizada para el piloto.

Se verificó el remitente en SES mediante un alias de WorkMail. Los adaptadores reales enviaron una prueba por proveedor al mismo alias con XML y PDF sintéticos. Brevo confirmó la entrega por identificador y el titular recibió ambos adjuntos. SES registró un envío y una entrega al servidor en la ventana. El tema temporal sin suscriptores registró dos publicaciones agregadas, insuficientes para atribuir por separado su contenido. Se retiraron el destino de eventos, el conjunto de configuración y el tema. La medición desde el proceso de operación no demuestra el funcionamiento de la API desplegada.

## Desviaciones y retorno

No se crean parámetros nuevos ni se cambia la política de las claves KMS. Antes de volver al perfil anterior hay que desactivar Brevo porque ese perfil espera dos rutas. La credencial de acceso completo expone a ambos lectores al alcance de la cuenta. Codelabs debe revisar vigencia y disponibilidad para los dos servicios.

## Preguntas para el arquitecto

Ninguna sobre la ruta elegida por el titular.

## Pendiente de operación

La activación de C103 requiere comprobar en Stage 2 la pausa, los permisos activos, la recepción de eventos de ambos proveedores y el aislamiento respecto de la web. Mantener el envío de contingencia desactivado hasta verificar esos controles. La autorización de emisión fiscal se decide aparte.
