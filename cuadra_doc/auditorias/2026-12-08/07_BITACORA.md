# 07 — Bitácora de la auditoría

Registro de lo que se leyó, ejecutó y decidió. No se modificó código de
producción. Las únicas escrituras fueron los documentos de esta carpeta y los
artefactos ignorados de build.

## 2026-12-08

### 1. Contexto y memoria

- Se cargaron las skills `ub-mode` y `engram-memory-protocol`.
- Se consultó `mem_current_project`, `mem_context` y `mem_search` para recuperar
  el estado previo de Cuadra.
- Se identificó un historial de auditoría de 2026-11-29 (`cuadra_doc/audit/`,
  ignorado por Git) y su triage en
  `cuadra_doc/agent_feature_doc/17_TRIAGE_AUDITORIA.md`.

**Decisión:** no repetir los 170 hallazgos históricos; verificar su estado y
concentrar la revisión en el árbol actual (`v2`) y en las rutas de dinero,
entrega, seguridad y estado.

### 2. Inventario

- `git log`, `git status`, `git branch`: rama `v2`, HEAD `7b49d80`, árbol limpio.
- Conteo de archivos, líneas, migraciones, rutas, pruebas y documentación.
- Lectura de `README.md`, `00_INDEX.md` de la auditoría previa,
  `17_TRIAGE_AUDITORIA.md` y `V2_AGENTE_VENTAS.md`.
- Identificación de 29 migraciones frente a las 24 documentadas.

### 3. Verificación automatizada

Ejecutados:

```powershell
cd backend
.venv\Scripts\python.exe -m unittest discover -s tests
.venv\Scripts\python.exe -m compileall -q cuadra

cd dashboard
npx tsc --noEmit
npm run build
```

Resultados: 811 tests OK, compileall OK, tsc OK, build OK con advertencia de
chunk > 500 kB. Se guardaron las cifras en `02_INVENTARIO_Y_ESTADO.md` y
`04_VERIFICACION_DINAMICA.md`.

### 4. Revisión de código dirigida

Rutas leídas, en orden de riesgo:

1. **Dinero/stock:** `domain/sales.py`, `domain/catalog.py`,
   `ai/turn/sales_flow.py`, `tests/test_sales_finance.py`.
2. **Runtime v2:** `agent/runtime.py`, `state.py`, `events.py`, `actions.py`,
   `behavior.py`, `policy.py`, `adapters.py`, `model_gateway.py`, `outbox.py`,
   `worker.py`, `inbound.py`.
3. **Canales y cola:** `channels/telegram_user.py`, `channels/rate_limit.py`,
   `ai/queue.py`, `ai/handlers.py`, `scheduler/*`.
4. **API/seguridad:** `api/auth.py`, `api/models.py`, `api/routes_*`,
   `main.py`, `db.py`, `instance.py`, `config.py`.
5. **Dashboard:** `lib/pin.ts`, `lib/auth.tsx`, `lib/query.ts`, `lib/api.ts`,
   paneles de catálogo/finanzas/conversaciones/health.
6. **Documentación:** `README.md`, `01_arquitectura.md`,
   `02_modelo_datos.md`, `V2_AGENTE_VENTAS.md`, `17_TRIAGE_AUDITORIA.md`.
7. **Scripts:** `start_cuadra.ps1`, `stop_cuadra.ps1`, `check_all.ps1`,
   `build_dashboard.ps1`.

**Decisiones de lectura:**

- Se trató el código como fuente de verdad; la documentación solo se usa para
  contrastar promesas.
- Se distinguió «v2 experimental» de «v1 estable» al asignar severidad.
- No se reportaron hallazgos históricos ya corregidos (media, PII en trazas,
  ledger, PIN de arranque, etc.) salvo que siguieran presentes.

### 5. Reproducciones

Se crearon tres scripts temporales fuera del repositorio y se ejecutaron contra
bases temporales:

| Script | Hallazgo | Resultado |
|---|---|---|
| `repro_commission.py` | `DOM-01` | Comisión 20→60 (esperado 30) y 20→80 (esperado 40) |
| `repro_stock_reserved2.py` | `DOM-02` | Stock 0 con 2 reservadas aceptado; entrega falla |
| `repro_outbox_rate.py` | `AG2-02` | `RateLimited(3600)` termina en `FAILED` a los 35 s |

Las salidas se copiaron a `evidencia/` sin datos reales.

### 6. Revisión de documentación y deriva

Se contrastaron afirmaciones concretas:

- migraciones `024` vs `029`;
- `811` vs `735` en el `alt` del badge;
- grounding `on` «no bloquea» vs el reintento/bloqueo actual;
- `AGENT_V2` vs `CUADRA_AGENT_ENGINE`;
- `tcp_process` v2 vs el flujo real;
- deadline 15–20 s vs 60 s;
- header `x-opencode-session` en `.env.remote.example` vs `llm.py`.

Resultado: `DOC-01` y `DOC-02`.

### 7. Creación de esta auditoría

Se creó:

```text
cuadra_doc/auditorias/
  README.md
  2026-12-08/
    README.md
    01_ALCANCE_Y_METODO.md
    02_INVENTARIO_Y_ESTADO.md
    03_HALLAZGOS.md
    04_VERIFICACION_DINAMICA.md
    05_RIESGOS_Y_PRIORIDADES.md
    06_BACKLOG_Y_CRITERIOS.md
    07_BITACORA.md
    areas/...
    evidencia/...
```

**Decisión:** usar `auditorias/` (plural) para separar la auditoría versionada
de la carpeta histórica `audit/`, que está ignorada por Git y contiene
evidencia cruda. También se añadió un enlace a esta auditoría en la sección
«Documentación» del `README.md`.

### 8. Verificación de que no se tocó producción

- `git status --porcelain` quedó vacío después del build.
- El build escribe en `backend/cuadra/web_dashboard/`, ruta ignorada.
- No se abrió `backend/data/cuadra.db`.
- No se envió nada a Telegram.
- No se modificó `.env` ni ninguna credencial.

### 9. Pendiente al cerrar esta bitácora

- Guardar el resumen de sesión en Engram.
- Implementar el backlog P0/P1 en commits separados (fuera del alcance de la
  auditoría).
- Revisar esta auditoría en la próxima fecha y comparar el estado de cada ID.

## Acciones descartadas

| Acción | Motivo |
|---|---|
| Corregir código durante la auditoría | El encargo era auditar; mezclar arreglos y evidencia impide reproducir |
| Ejecutar el smoke real de Telegram | Riesgo de FloodWait y de tocar la cuenta del operador |
| Abrir la base real | Contiene PII y sesión; las pruebas usan bases temporales |
| Reauditar los 170 hallazgos históricos | El triage ya los clasificó; se verificaron solo los que seguían vivos |

## Lecciones para la próxima auditoría

- La suite verde no cubre los caminos nuevos de v2; hay que revisar las rutas
  de entrega y no solo el dominio.
- La documentación de estado (`README`, `02_modelo_datos`) se desactualiza más
  rápido que la de diseño; conviene un «estado actual» de una página.
- Los hallazgos de dinero requieren reproducir con cantidades > 1; las pruebas
  con cantidad 1 ocultan errores de tarifa vs total.
- El outbox v2 duplica la lógica de entrega de v1; mientras no se unifique,
  cada corrección de pacing/rate limit debe probarse en ambos.
