# #259 · Ejecutor local para Quality

## Resumen
La cuenta agotó los minutos incluidos de GitHub Actions y Quality dejó de arrancar en `dev`. Una variable del repositorio permite ejecutarlo en un contenedor local de un solo uso. Sin la variable se mantiene el ejecutor de GitHub.

## Archivos
| Archivo | Cambio |
|---|---|
| `.github/workflows/quality.yml` | `runs-on` toma `QUALITY_RUNNER` o `ubuntu-24.04` |
| `infra/deployment/run_quality_runner.sh` | Alta de un solo uso, contenedor sin privilegios y baja al salir |
| `docs/runbooks/github_settings.md` | [Uso y retorno](../runbooks/github_settings.md#ejecutar-quality-sin-minutos-de-github) |

Los pasos de Quality no cambian. Los flujos de producción siguen en `ubuntu-24.04`.

## Invariantes de AGENTS.md tocados
Ninguno.

## Pruebas
- `test_only_quality_can_leave_the_hosted_runner` fija el ejecutor de cada flujo.
- Dentro de la imagen, sobre ac545b8: estilo, tipos, 1961 pruebas y síntesis correctos.
- El paquete de funciones sintetizado en la imagen y en macOS contiene los mismos 4099 archivos. Difieren diez lanzadores de `bin` y registros `RECORD` de dependencias, y los permisos de archivo. El código es idéntico.

## Desviaciones de la arquitectura
Ninguna.

## Preguntas para el arquitecto
Ninguna.

## Pendiente para Francisco
Decidir si el ensamblado de `master` se produce con este ejecutor o con el de GitHub al renovarse los minutos.
