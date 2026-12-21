# #259 · Auditoría documental de ambientes

## Alcance

Se contrastaron los 209 documentos Markdown versionados al inicio de la revisión con la [aplicación CDK](../../infra/app.py), el [despachador](../../.github/workflows/deploy-prod.yml), el montaje de [pruebas aisladas](../../tests/unit/infrastructure/simulation_app.py) y el [retiro de certificación](issue-259-retire-certification.md). El [mapa del ADR 013](../architecture/decisions/dev_celcer.md#mapa-operativo) rige cualquier intervención nueva.

| Hallazgo | Criterio de operación |
|---|---|
| P-15, T4.26 y T4.28 remitían a carga en dev | [Volumen aislado](../architecture/decisions/batch_limit.md). La validación funcional usa [Celcer](../runbooks/dev_celcer.md) |
| El generador de bootstrap para dev conserva el alcance del entorno retirado | El ejemplo solo admite evidencia. Revisar permisos específicos de Celcer antes de cualquier alta de dev |
| El alta de correo admitía el prefijo del simulador | [Cuenta, región y destino vinculados](../runbooks/accounts.md#crear-el-control-de-correo). Conservar los valores existentes |
| Quedaban recetas de instalación de certificación y de restauración sintética | Se retiraron de las guías. Aplicar la [recuperación del piloto](../runbooks/restore.md) con custodia de Codelabs |
| La guía de alta podía confundirse con una actualización | [Verificar el inventario](../runbooks/production_foundation.md). Mantener separados base, Stage 2 y autorización fiscal |
| El procedimiento de OIDC parecía habilitar despliegues | [Verificación en GitHub y operación por SSO](../runbooks/deploy_prod.md) |
| La arquitectura omitía la excepción de correo | [SES controlado en dev](../runbooks/dev_ses.md). En el [piloto](../architecture/decisions/production_pilot.md), SES principal y una credencial de Brevo para saldo y contingencia. Mantener el webhook cerrado sin aislamiento |

## Verificación y límites

Los informes y revisiones conservan resultados del momento de cada prueba. Se identificaron los antecedentes con instrucciones retiradas y se sustituyeron recetas de alto riesgo por referencias al procedimiento vigente. El nombre fiscal `CERTIFICATION` en dev, la pila de auditoría, los destinos de evidencia y los dobles de prueba son usos válidos. No son motivos para crear otro entorno.

Antes de aceptar un cambio documental, contrastar los ejemplos con los destinos de `create_app`, los permisos de GitHub y el perfil de la cuenta. En los ejemplos de correo, rechazar el nombre antiguo de dev y los perfiles cruzados antes de la escritura. Comprobar los enlaces locales y la sintaxis de los bloques de consola sin ejecutar operaciones de nube.

Se comprobaron los enlaces internos y la sintaxis Bash de los nueve bloques de consola de las guías. Los dos selectores de cuentas pasaron 112 combinaciones locales de destino, perfil y región, incluidas las negativas de certificación en producción y del prefijo retirado.

Sin cambios de código, infraestructura, credenciales ni estado de emisión. Esta revisión no concede permisos para otra campaña ni acredita C103 o C105.
