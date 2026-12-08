# Evidencia de la auditoría

Esta carpeta conserva las reproducciones y los resultados de los comandos de la
revisión. Se generaron con bases temporales y no contienen datos reales,
sesiones de Telegram ni claves.

| Archivo | Contenido |
|---|---|
| [`comandos.md`](comandos.md) | Comandos ejecutados, cifras de tests, build, `tsc` y escaneo de secretos |
| [`repro_dom_01.txt`](repro_dom_01.txt) | Comisión incorrecta al editar cantidad |
| [`repro_dom_02.txt`](repro_dom_02.txt) | Stock negativo y stock por debajo de reservas |
| [`repro_ag2_02.txt`](repro_ag2_02.txt) | `RateLimited` tratado como fallo en el outbox v2 |

Los scripts temporales se ejecutaron desde `backend/` con el intérprete del
venv y se eliminaron después. Para reproducir de nuevo, crear una base temporal
con las migraciones y repetir el escenario descrito en cada archivo.
