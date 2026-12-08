# Área A — Infraestructura, API y seguridad

**Hallazgos:** `INF-01` a `INF-07`.
**Código revisado:** `config.py`, `main.py`, `db.py`, `instance.py`,
`api/auth.py`, `api/models.py`, `api/routes_*`, scripts de arranque/parada y
migraciones.

## 1. Lo que está bien

- **Un solo core:** `instance.acquire` usa un lock de archivo y detecta PID
  muerto; evita dos procesos compitiendo por Telegram (`instance.py:60-100`).
- **Arranque seguro del dashboard:** bind loopback por defecto y rechazo de PIN
  `0000` cuando el bind no es loopback (`start_cuadra.ps1:21-60`).
- **Debug cerrado:** `CUADRA_DEBUG=0` por defecto (`config.py:59`); cada endpoint
  `/api/debug/*` llama a `_ensure_debug` y responde 404 si no está activo
  (`routes_debug.py:44-46`).
- **Media acotada:** solo se monta `data/fotos`; el resto devuelve 404
  (`main.py:214-225`).
- **SPA sin fuga de API:** un `/api/*` inexistente responde JSON 404, no HTML
  (`main.py:228-250`).
- **PIN centralizado:** los 10 routers usan `require_pin`; no hay endpoints de
  datos sin dependencia.
- **Trazabilidad de límites:** `instance`, `main` y `db` registran arranque,
  migraciones y fallos de integridad.

## 2. Hallazgos

### INF-01 — PIN débil y sin rate limit

- `require_pin` solo compara el header (`api/auth.py:10-16`); no hay contador,
  bloqueo ni retardo.
- Default `0000` (`config.py:54`). El script lo bloquea en LAN, pero un uvicorn
  directo no.
- El dashboard guarda el PIN en `localStorage` (`dashboard/src/lib/pin.ts`).
- **Impacto:** fuerza bruta de 10.000 combinaciones sin freno en LAN; el PIN
  persiste en el navegador.
- **Recomendación:** rate limit, bloqueo temporal, PIN más largo/sesión y
  `sessionStorage` o cookie HttpOnly. Ver `03_HALLAZGOS.md#INF-01`.

### INF-02 — Migraciones no transaccionales

- `apply_migrations` ejecuta `executescript` y luego registra la versión
  (`db.py:21-40`). `executescript` confirma implícitamente.
- Si el script falla a mitad, deja DDL parcial y no registra la migración.
- Varias migraciones no usan `IF NOT EXISTS`, así que el reintento puede chocar.
- **Recomendación:** transacción por migración, backup previo y prueba de fallo
  a mitad.

### INF-03 — Integridad solo logueada

- `main.lifespan` ejecuta `db.integrity_ok` y, si falla, hace `log.critical`
  (`main.py:104-108`), pero sigue el arranque.
- **Impacto:** el core puede escribir sobre una base corrupta.
- **Recomendación:** abortar o modo solo lectura; enlazar el runbook de backups.

### INF-04 — API keys en claro

- `llm_catalog.create_provider` escribe `api_key` en `llm_providers`
  (`ai/llm_catalog.py:397-413`); `llm_profiles.save_remote_config` lo guarda en
  `settings` (`ai/llm_profiles.py:75-94`).
- La API no la devuelve, pero la base y sus copias sí.
- **Recomendación:** gestor de secretos/DPAPI o cifrado; documentar el riesgo.

### INF-05 — Sin backup automatizado

- `seed_v2.py --reset` hace backup antes de borrar, pero no hay job diario.
- `backend/data/` (base, sesión, logs) está fuera de Git.
- **Recomendación:** backup diario consistente con retención y restore probado.

### INF-06 — Binarios ignorados y duplicados

- `backend/tools/` contiene dos juegos de DLL/EXE de llama.cpp y zips de
  cientos de MB; `backend/models/` contiene GGUF.
- El árbol total ronda 10 GB, aunque Git solo versiona 346 archivos.
- **Recomendación:** una sola copia, borrar zips extraídos y excluir del backup
  de datos.

### INF-07 — Swagger/OpenAPI abiertos

- `/docs` y `/openapi.json` no pasan por `require_pin`.
- **Impacto:** enumeración de endpoints y esquemas en LAN.
- **Recomendación:** deshabilitar en producción o proteger con PIN.

## 3. Auditoría de la API

| Aspecto | Estado |
|---|---|
| Routers | 10 |
| Endpoints | 118 decoradores |
| Auth | `require_pin` en todos los routers |
| CORS | Sin middleware CORS; mismo origen |
| Rate limit de API | No existe |
| Límites de paginación | `ge/le` en la mayoría de listados; `stock` es la excepción |
| Errores de dominio | `DomainError` → 400/404; `Invalid` de finanzas → 409 |
| Body size | Sin límite global; imágenes y audio sí tienen tope |
| Secretos en respuestas | `api_key_set`, nunca la key |

## 4. Recomendaciones de cierre del área

1. Cerrar `INF-01` antes de exponer el panel fuera de loopback.
2. Añadir backup y prueba de restore (`INF-05`).
3. Corregir migraciones (`INF-02`) antes de la próxima actualización de esquema.
4. Decidir si las keys se cifran o se documenta el riesgo (`INF-04`).
5. Actualizar el estado de integridad para que no sea solo un log (`INF-03`).
