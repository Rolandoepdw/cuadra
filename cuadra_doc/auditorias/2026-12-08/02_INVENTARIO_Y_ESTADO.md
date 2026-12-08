# 02 — Inventario y estado del repositorio

## 1. Estado de Git

| Dato | Valor |
|---|---|
| Rama | `v2` |
| HEAD | `7b49d80` — `fix(v2): treat generic discovery as a catalog list` |
| Fecha del HEAD | 2026-12-08 02:53:24 -0500 |
| Working tree | Limpio |
| Archivos versionados | 346 |
| Migraciones versionadas | 29 (`001`–`029`) |
| Documentos Markdown versionados | 60 (58 en `cuadra_doc/`) |
| Últimos commits | v2: offers, catálogo, outbox, gateway, runtime, seed y evaluación |

## 2. Tamaño del código

| Área | Archivos | Líneas aproximadas |
|---|---:|---:|
| `backend/cuadra/**` | 101 `.py` | 32.700 |
| `backend/tests/**` | 47 `.py` | 16.500 |
| `backend/scripts/**` | 21 archivos (19 `.py` + 2 `.ps1`) | 7.400 |
| `dashboard/src/**` | 52 `.ts`/`.tsx` | 11.000 |
| Migraciones SQL | 29 | — |
| Documentación `cuadra_doc/` | 58 `.md` | 18.800 |

El repositorio ocupa **~9,98 GB en disco** contando artefactos ignorados
(`backend/tools/`, `backend/models/`, `node_modules`, `.venv`). El contenido
versionado es mucho menor; el peso viene de binarios de llama.cpp, modelos GGUF
y dos copias de las DLL/zip de CUDA.

### Archivos de código más grandes

| Archivo | Tamaño | Observación |
|---|---:|---|
| `ai/handlers.py` | 73.5 KB | Cola, turnos, envío, TCP, broadcasts y mantenimiento |
| `domain/catalog.py` | 71.6 KB | Catálogo, búsqueda, imágenes, zonas y mutaciones |
| `domain/customer_panel.py` | 53.6 KB | Panel de clientes, métricas, merge y señales |
| `domain/sales.py` | 44.8 KB | Ventas, comisiones, ledger y acks |
| `ai/orchestrator.py` | 44.4 KB | Turno v1 completo |
| `domain/broadcasts.py` | 41.2 KB | Campañas, grupos y scheduler |

### Funciones más largas

| Líneas | Función |
|---:|---|
| 669 | `ai/orchestrator.py:547` `run_turn` |
| 508 | `ai/turn/policy.py:362` `_decide` |
| 258 | `api/routes_logs.py:211` `summary` |
| 243 | `agent/runtime.py:89` `handle_turn` |
| 191 | `ai/turn/sales_flow.py:601` `_maybe_handle_sale` |
| 165 | `domain/customer_panel.py:1332` `merge` |
| 164 | `domain/sales.py:273` `create_sale` |

Son hotspots de mantenibilidad, no defectos por sí mismos. Se registran en
`AG1-01` y en el backlog.

## 3. API y autenticación

- 10 routers: dashboard, conversaciones, clientes, catálogo, difusiones,
  finanzas, settings, LLM, logs y debug.
- 118 decoradores de endpoint (`@router.get/post/put/patch/delete`).
- **Todos** los routers declaran `dependencies=[Depends(require_pin)]`.
- `/api/health` requiere PIN; el script de arranque lee el PIN real, no un
  `0000` fijo.
- `/api/debug/*` exige además `CUADRA_DEBUG=1`; sin él responde 404.
- `/media/fotos` es público por diseño; cualquier otra ruta bajo `/media`
  devuelve 404.
- La SPA nunca devuelve HTML para `/api/*` inexistente: responde JSON 404.

## 4. Migraciones y datos

| Dato | Valor |
|---|---|
| Última migración | `029_v2_model_priority.sql` |
| Migraciones v2 | `027_v2_state`, `028_v2_deal_links`, `029_v2_model_priority` |
| Runner | `db.apply_migrations` aplica por orden alfabético y registra en `schema_migrations` |
| Transaccionalidad | **No** envuelve el script completo; ver `INF-02` |
| Backup | Solo `seed_v2.py --reset` crea backup; no hay job periódico |
| Integridad | `PRAGMA quick_check` al arrancar; si falla, el core sigue |

### Tablas v2 que existen pero no están explotadas

| Tabla | Estado real |
|---|---|
| `conversation_events` | Se escribe, pero no se purga ni se expone en API/dashboard |
| `conversation_state` | Se proyecta, pero sin `last_event_id` ni detección de obsolescencia |
| `deals` | Se escribe y se enlaza con ventas |
| `outbox` | Se escribe y el worker entrega, pero sin API/dashboard ni cancelación |
| `turn_decisions` | Creada; **no se inserta** en el flujo actual |
| `llm_usage` | Creada; **no se inserta**; no hay presupuesto ni coste |
| `alerts` | Creada; **no se inserta**; no hay inbox de alertas |
| `channel_threads` | Solo aparece en pruebas de identidad |
| `feature_flags` | Creada; sin uso de producto |
| `customer_merge_candidates` | Usada por identidad/merge |

## 5. Pruebas y verificación

| Comando | Resultado |
|---|---|
| `python -m unittest discover -s tests` | **811 pruebas OK** (180.4 s primera corrida; 74.3 s segunda) |
| `npx tsc --noEmit` | Exit 0 |
| `npm run build` | 2.329 módulos, 4,85 s, exit 0 |
| `python -m compileall -q cuadra` | Exit 0 |
| Escaneo de secretos sobre `git ls-files` | Sin tokens/claves reales; solo placeholders de ejemplo |

### Tamaño del build del dashboard

| Artefacto | Tamaño |
|---|---:|
| JS principal | 994.92 kB (286.89 kB gzip) |
| CSS | 31.24 kB (6.38 kB gzip) |
| `index.html` | 0.51 kB |

Vite emite la advertencia de chunk > 500 kB. No hay `manualChunks` ni imports
dinámicos; ver `DSH-01`.

## 6. Dependencias

`backend/requirements.txt`:

```text
fastapi
uvicorn[standard]
python-multipart
httpx
apscheduler
pillow
faster-whisper
av<19
telethon
# Optional semantic layer...
fastembed
```

Solo `av` tiene cota. No hay lockfile, `pyproject.toml`, `ruff`, `mypy`,
`pytest`, `coverage` ni workflow de CI. El dashboard sí tiene versiones con
rango (`^`) y `package-lock` implícito de npm, pero no se versiona un lock en
el árbol consultado.

## 7. Documentación

- `README.md`: visión, arquitectura, arranque, variables, estado y privacidad.
- `cuadra_doc/01_arquitectura.md`: arquitectura del núcleo v1/L3.
- `cuadra_doc/02_modelo_datos.md`: modelo de datos, declarado hasta `024`.
- `cuadra_doc/agent_feature_doc/`: visión, plan L3, runbook y bitácoras.
- `cuadra_doc/18_ESCALADO_CUADRA/`: diseño v2, evaluación y conceptos.
- `cuadra_doc/audit/`: auditoría cruda 2026-11-29, **ignorada por Git**.
- `cuadra_doc/auditorias/`: esta auditoría, versionada.

La documentación de arquitectura y modelo de datos **no cubre** las tablas v2,
el selector de engine ni el outbox. La documentación de v2 existe, pero está
marcada como propuesta/plan y tiene afirmaciones que ya no coinciden con el
código. Ver `DOC-01` y `DOC-02`.

## 8. Qué cambió desde la auditoría anterior

La auditoría de 2026-11-29 y su triage (`agent_feature_doc/17_TRIAGE_AUDITORIA.md`)
cerraron los P0 de v1: media, ledger, FloodWait, seed, deep links, PIN, PII en
trazas y varios defaults. Esta revisión confirma que esos frentes siguen
corregidos en lo esencial.

El riesgo se movió a lo nuevo:

- runtime v2 y su outbox;
- estado/ledger v2 sin retención ni reconciliación con TCP;
- cantidades de venta con comisión congelada;
- expectativas de operación (alertas, coste, panel de operación) que el diseño
  v2 promete y el código aún no entrega.
