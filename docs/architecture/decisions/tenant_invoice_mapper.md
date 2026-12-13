# Adaptación de facturas por cliente

## Decisión

Cada integración puede tener una Lambda privada para adaptar su contrato de entrada. La API fiscal autentica al cliente, comprueba su permiso sobre el emisor y selecciona un adaptador a partir de esa identidad y del ambiente. El adaptador recibe el cuerpo de la factura y devuelve únicamente el cuerpo adaptado. La API conserva el cliente original, el emisor, el ambiente, la generación, la clave de idempotencia y la responsabilidad de confirmar la admisión.

El rol de la API invoca el alias exacto del adaptador. El rol del adaptador tiene acceso a sus propios logs. Los permisos para una fuente externa se definen por integración cuando existe un contrato de origen aprobado. El adaptador carece de rutas públicas y acceso al estado y la evidencia fiscal.

## Primer piloto

Codelabs se habilita únicamente en la cuenta de `dev`, con el cliente M2M gestionado y el emisor sintético configurado en `stage2.devCodelabsInvoiceIssuer`. El piloto usa el contrato canónico y preserva el cuerpo. El formato de origen y las credenciales de una fuente externa requieren una decisión posterior respaldada por un fixture sanitizado.

Un fallo de invocación termina con `503 ADMISSION_UNAVAILABLE` antes de escribir evidencia. El mismo JSON canónico y la misma clave de idempotencia conservan el documento cuando se activa o revierte el piloto. La reversión elimina la selección del piloto y conserva sus admisiones. Los contratos de consulta y descarga mantienen sus rutas.

[Issue 27](https://github.com/FrancisU20/CodelabsElectronicInvoicing/issues/27)
