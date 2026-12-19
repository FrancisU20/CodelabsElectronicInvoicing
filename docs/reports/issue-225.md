# #225 · Procedencia de la tabla restaurada

En el ensayo de dev las dos copias aportaron origen y punto mientras estaban en CREATING y dejaron de incluir el resumen al pasar a ACTIVE. El control anterior exigía el resumen precisamente en ACTIVE. El nombre de una tabla puede reutilizarse.

## Cambio

El adaptador recibe RestoreEvidence ligado a RestoreRun y al almacén de evidencias de la ejecución. El puerto interno TableRecovery comprueba el almacén, el prefijo, la generación y el instante de la ejecución. Se verifica la identidad física también al retomar pasos completados sin repetir la rotación. El nombre del destino se obtiene de la misma ejecución. El adaptador registra una sola vez la procedencia bajo table/provenance.json al crear o al encontrar un destino cuya descripción todavía la acredite. Guarda huellas que vinculan el recurso y la identidad física de cada tabla, el instante y la generación. No almacena identificadores de infraestructura en claro. Se comparte con el orquestador la escritura condicional y la comprobación de igualdad al reintentar.

Al reanudar con prueba previa se comprueba la identidad actual, incluso cuando el resumen siga presente. El destino debe estar activo. Si el resumen ha desaparecido y falta la prueba, la ejecución permanece bloqueada. No se acepta como evidencia la mera existencia de una tabla. Las validaciones de índices, Streams, permisos efectivos, TTL, PITR, cuarentena y generación se conservan. La validación de procedencia no modifica el destino.

## Evidencia y límites

§7.4. La prueba de reanudación usa una respuesta de creación con resumen y una lectura posterior sin él desde otra instancia del adaptador. Se rechazan sustitución física de origen o destino, progreso contradictorio, punto distinto e identidad o evidencia ausente. Se mantienen las comprobaciones de inventario y congelación. Las pruebas emplean dobles y datos sintéticos. No se ha ejecutado la herramienta corregida sobre las copias previas ni se ha creado evidencia retrospectiva.

La reversión de software conserva los objetos registrados y volvería a exigir el resumen en ACTIVE. No se requiere modificación de IAM ni despliegue de infraestructura. Se debe acreditar la herramienta corregida en una ejecución formal posterior.
