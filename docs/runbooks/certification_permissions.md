# Permisos de certificación retirados

El [ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo) retiró la instalación de certificación en producción. Las dos pilas, sus cuatro políticas y sus tres límites de permisos se [retiraron](../reports/issue-259-retire-certification.md). No recrearlos ni reutilizar el ejecutor compartido para desplegar el servicio fiscal.

Para validar contra Celcer, seguir el [procedimiento de dev](dev_celcer.md). Para la base de ambiente 2, usar el [ejecutor exclusivo de producción](production_foundation.md). Los destinos conservados en evidencia no requieren restaurar los orígenes retirados.
