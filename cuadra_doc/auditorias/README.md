# Auditorías de Cuadra

Este directorio guarda las auditorías técnicas del proyecto, versionadas en Git.
Cada revisión vive en una subcarpeta con la fecha en formato `AAAA-MM-DD`.

## Historial

| Fecha | Revisión | Alcance | Resultado |
|---|---|---|---|
| 2026-12-08 | `2026-12-08/` | Repositorio actual (`v2`, HEAD `7b49d80`): backend v1/L3, runtime v2, canales, dashboard, migraciones, pruebas y documentación | 1 crítico, 6 altos, 12 medios, 11 bajos |

## Convención

- `auditorias/AAAA-MM-DD/` es la auditoría completa y es la fuente de verdad.
- `auditorias/AAAA-MM-DD/areas/` contiene la evidencia por área.
- `auditorias/AAAA-MM-DD/evidencia/` contiene reproducciones y salidas de
  comandos, sin datos reales ni secretos.
- Los hallazgos usan un identificador estable (`DOM-01`, `AG2-03`, ...) y
  siempre citan `archivo:línea`, impacto, reproducción y recomendación.
- Una auditoría no modifica el código. Las correcciones se hacen en commits
  posteriores y se enlazan desde el backlog de la revisión.

## Relación con `cuadra_doc/audit/`

`cuadra_doc/audit/` fue el repositorio crudo de la auditoría de 2026-11-29.
Está ignorado por Git (ver `.gitignore`) y mezcla evidencia temporal con una
prueba de fuga. Esta carpeta `auditorias/` es la nueva ubicación canónica:
versionada, fechada y separada por áreas.
