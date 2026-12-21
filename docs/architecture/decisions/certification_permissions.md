# Aislamiento del despliegue de certificación

Decisión sustituida por el [ADR 013](dev_celcer.md#mapa-operativo). La instalación antigua compartía cuenta con la aplicación fiscal y requirió permisos separados. Tras la [baja](../../reports/issue-259-retire-certification.md) desapareció ese uso del ejecutor. No reinstalar las políticas ni las pilas.

## Incorporación de claves de certificación

El procedimiento anterior caducó con la retirada. Cotejar siempre propósito e identidad física de las claves existentes. Ver [custodia de Codelabs](signing_custody.md) y [ejecución de la base de producción](production_foundation.md).
