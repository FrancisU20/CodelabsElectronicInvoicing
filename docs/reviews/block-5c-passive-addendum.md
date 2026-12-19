# Adenda al dictamen 5c · política de ejecución revisada · `1ab1e45`

## Alcance

Sustituye la adenda previa. Revisa P2, P1–P7 y la secuencia P1–P3 con la política `382d87c0d33cffa5`. Se basa solo en el expediente y no ejecuta comprobaciones. No amplía autorizaciones ni concede tráfico, FREEZE o PITR.

## P2 · Punto de entrada

**Favorable.** No cambian el punto de entrada `8d26642e0e2f9bcc` ni la plantilla `a28b74b2b633da28`. Siguen vigentes las observaciones previas:

- crear desde `passive-final` de la misma ejecución;
- comprobar la huella del punto de entrada antes de cada uso;
- considerar `_identity` fijada por `1ab1e45`.

## P4 · Política revisada

**Favorable condicionado.**

- La corrección es necesaria. `RecursiveLoop` en las seis funciones de `SELF_REDRIVING` requiere `PutFunctionRecursionConfig`. Hay que confirmar en la plantilla que son exactamente esas seis.
- El `Deny` con `StringNotEquals` sobre `iam:PassedToService` cubre también la clave ausente.
- Las simulaciones prueban la lógica de la política, no que el servicio aporte el contexto. Antes de solicitar, hay que confirmar en la referencia de autorización que `GetEventSourceMapping` evalúa `lambda:FunctionArn` y que `TagResource` recibe la etiqueta de pila. Si no, la pila falla con el mapeo deshabilitado ya creado, y corregirlo exige nueva huella y nueva adenda.
- Hay que contrastar la política con los permisos de los manejadores de los cinco tipos. La omisión hallada indica que el primer contraste fue incompleto.
- Las 20 políticas en línea solo quedan limitadas por la plantilla devuelta y por su relectura en P8.

## Secuencia P1–P3

**Correcta**, en este orden:

1. Instalar la política y releerla. Recalcular su huella con la misma serialización y pasar Access Analyzer sin hallazgos.
2. Limitar al operador a la pila de ensayo y a un único `PassRole` del rol dedicado hacia CloudFormation, sin escritura IAM sobre ese rol.
3. Ejecutar en limpio el punto de entrada y P5.
4. Solicitar CREATE con el rol dedicado y solo la capacidad de IAM con nombre, sin importaciones ni notificaciones.
5. Leer todas las páginas. Deben figurar 81 altas, solo los cinco tipos y los identificadores lógicos de la plantilla. Recalcular la huella de la plantilla devuelta.
6. Repetir el paso 3. Activar y releer la protección de terminación. Ejecutar por identificador con la reversión deshabilitada.
7. Ante una discrepancia, no ejecutar. Ante una denegación, aplicar P7 sin ampliar permisos ni borrar.

## P1–P7

- P1, P3, P5, P6 y P7: sin cambios.
- P2: favorable.
- P4: favorable con las condiciones anteriores.

## Vigencia

Cualquier cambio en la política, el punto de entrada, la plantilla, las entradas fijadas o el código invalida esta adenda.
