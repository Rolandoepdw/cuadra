---
tipo: triage_auditoria
proyecto: Cuadra
modulo: agente_ia
estado: clasificado
revisado: 2026-11-29
tags: [auditoria, triage, L3, deuda, documentacion]
---

# 17 — Triage de la auditoría (2026-11-29)

> Lee `cuadra_doc/audit/A–H` como evidencia; este documento decide qué se
> hace con cada hallazgo. No sustituye a la auditoría y no reescribe sus
> pruebas.

## 0. Regla de lectura

La auditoría se hizo sobre `1d14260`. Este triage se contrasta contra
`e951158` (636 tests) y el ajuste de contexto de 2026-11-29. El código es la referencia de lo que el
sistema hace; la doc es la referencia de lo que el sistema **debe** hacer.
Cuando las dos discrepan, se decide explícitamente, no se deja la duda.

Veredictos:

| Veredicto | Significado | Destino |
|---|---|---|
| **BUG** | Defecto real de código o dato. | Corte de código con test. |
| **DOC** | El código hace lo correcto; la doc se quedó atrás. | Edición de doc. |
| **DEC** | La doc promete algo que el código no hace y hay que decidir si se implementa o se retira. | Decisión + corte o nota de diferimiento. |
| **FIX** | Ya corregido después de la auditoría. | Solo se anota la evidencia. |
| **DUP** | Mismo problema que otro ID. | Se resuelve en el ID principal. |

Severidad: se conserva la del auditor (`CRITICAL`, `ALTA`, `MEDIA`, `BAJA`).
No se re-puntúa aquí; el orden de ataque sí es propio (ver §2).

## 1. Cifras y límites de la propia auditoría

- **170 entradas**, pero `L_findings_final.md` solo indexa **84**: faltan los
  **86 MEDIA**. Este triage sí los incluye (leídos de A–H).
- **~156 problemas únicos**: hay 14 entradas duplicadas entre áreas (por
  ejemplo `A-06 = F-05 = G-02`, `C-05 = G-01`, `C-20 = D-16`).
- **13 críticos**: A-01, B-01, D-01, E-02, H-01, H-02 y H-03 corregidos; E-01
  ya lo estaba; D-02 redefinido y ejecutado (Bot API fuera); F-01 corregido en
  doc. Quedan C-01 (diferido), C-02 y G-01 (=C-05, L3.8).
- La auditoría es **estática** salvo los críticos que el padre ejecutó
  (`K_verification.md`). Los hallazgos de modelo, latencia y UI no se
  re-ejecutaron aquí; se clasifican por evidencia de código y se marcan como
  tales.
- `L_findings_final.md` no es fuente de verdad para el conteo. La fuente son
  A–H.

## 2. Núcleo de ataque (antes que nada)

### P0 — seguridad, dinero y pérdida de datos

| ID | Qué se arregla | Por qué primero |
|---|---|---|
| A-01 | `/media` sirve todo `data/` (sesión Telethon, BD, logs) | Fuga remota sin PIN. |
| B-01 | `update_sale_quantity` escribe columnas inexistentes | Rompe el cambio de cantidad y deja traza `ok=true`. |
| D-01 | Fallback Markdown reintenta sobre `FloodWait` | Riesgo de bloqueo de la cuenta userbot. |
| D-02 | `conversations.identity` se reescribe con el último inbound | Se elimina el Bot API; queda un solo userbot + operador. |
| H-03 | `seed_l3_eval --reset` viola FKs si hay turnos | El runbook de evaluación deja de ser repetible. |
| A-02/A-04 | PIN `0000` por defecto y script con PIN fijo | Superficie `/api` y arranque roto al cambiarlo. |
| C-06 | PII sin redactar en `traces` | Privacidad y retención de 30 días. |
| B-02 | Recálculo de cantidad usa catálogo vivo | Destruye el snapshot monetario de la venta. |

### P1 — corrección funcional y medición fiable

| ID | Qué se arregla |
|---|---|
| E-02 | F5 en ruta profunda deja el dashboard en blanco (`base:"./"`). |
| E-03/E-06 | PIN no se valida contra el servidor; editar TCP en producto se guarda en falso. |
| H-01/H-02/H-04/H-08 | `must_not_call`, fechas ISO, prompt ligero y fugas: métricas que no miden lo que dicen. |
| B-03/B-04 | Anti-baneo en selección manual; `customer_channels` en merge. |
| C-02/C-03/C-04/C-05 | Listado persistido, evidencia en el prompt, negaciones y `on` real. |
| C-09 | El saludo dice «Soy el asistente», prohibido por la persona. |
| C-13 | `capture_facts` dos veces deja el producto viejo en el prompt. |
| D-03–D-07 | Identidad TCP, `retry_after`, logout, errores RPC e idempotencia de difusiones. |
| F-01–F-06, G-01–G-07 | Arranque, variables, guías y estado de L3 que hoy nos sabotearían. |

### Diferido por decisión

- **C-01** (lecturas tipadas del planner): el usuario eligió L3.8 mínimo; no
  se cablea el rediseño completo en este corte.
- **C-07/C-08** (contrato de tools y timeout): cerrado retirando los campos
  muertos y documentando el timeout como post-hoc; no se hizo un runtime nuevo.
- **F-17/G-17/F-18** (gobernador adaptativo y bucket persistido): el código
  adoptó token bucket estático. Se documenta como cambio de rumbo, no como
  deuda pendiente.
- **L3.5 / C-24**: sigue diferido hasta que exista corpus curado.

---

## 3. Triage por área

### A — Infraestructura y API (19)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| A-01 | CRITICAL | BUG | Montar solo `DATA_DIR/fotos` (o exigir PIN); test de que `.session`, `.db`, `logs/` dan 404. |
| A-02 | ALTA | BUG | `DEBUG=0` por defecto; rechazar PIN por defecto cuando el bind no es loopback. |
| A-03 | MEDIA | DEC | Elegir bind por defecto (`127.0.0.1`) o documentar LAN y asumir el riesgo con A-02. |
| A-04 | ALTA | BUG | `start_cuadra.ps1` lee el PIN de `CUADRA_PIN`/`.env`; no fijar `0000`. |
| A-05 | MEDIA | BUG | Añadir `Query(alias="status")` a grupos y difusiones. |
| A-06 | MEDIA | DUP F-05 | Ver F-05. |
| A-07 | MEDIA | DOC | Runbook: `/api/summary`, no `/api/dashboard/summary`. |
| A-08 | MEDIA | DOC | Arquitectura: `/api/finance/sales`, no `/api/sales`. |
| A-09 | MEDIA | BUG | `customers_total` con `kind='customer' AND status<>'MERGED'`. |
| A-10 | MEDIA | DEC | Fallar el arranque o entrar en solo lectura si `quick_check` falla. |
| A-11 | MEDIA | DUP F-06 | Ver F-06. |
| A-12 | MEDIA | BUG | `limit: int = Query(50, ge=1, le=500)` y `offset >= 0`. |
| A-13 | MEDIA | BUG | Cota de tamaño y `wait_s` máximo en `/api/debug/audio`. |
| A-14 | BAJA | DOC | Ejemplo `-BindHost`. |
| A-15 | BAJA | BUG | Migraciones idempotentes o transaccionales; probar reintento. |
| A-16 | BAJA | BUG | Scripts PowerShell respetan `CUADRA_DATA_DIR` para el lock. |
| A-17 | BAJA | DOC | Docstring de `config.py`: hay un pin real (`av<19`). |
| A-18 | BAJA | FIX | `build_dashboard.ps1` ya usa `Continue` + `$LASTEXITCODE` (`715baa1`). |
| A-19 | BAJA | DOC | Completar docstrings de routers (`/llm/ctx`, `/debug/escalations`, `/logs`). |

### B — Dominio (16)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| B-01 | CRITICAL | BUG | `UPDATE commission_ledger` con `commission_earned`, `supplier_payout`; sin `updated_at`; test de cantidad. |
| B-02 | ALTA | BUG | Recalcular desde el snapshot de la venta (`sales.amount/commission*`), no del catálogo vivo. |
| B-03 | ALTA | BUG | Aplicar la regla de categorías también a `_manual_targets`, incluido `category_id=NULL`. |
| B-04 | ALTA | BUG | Mover `customer_channels` en `merge` y redirigir `MERGED` en `get_or_create_customer`. |
| B-05 | ALTA | BUG | `pedido_falso` solo con teléfono/dirección inválidos; no con cualquier `NEEDS_OPERATOR`. |
| B-06 | MEDIA | BUG | Implementar la señal `flood` o quitar su peso del riesgo. |
| B-07 | MEDIA | BUG | Ventana de 30 min en `scraping_catalogo`. |
| B-08 | MEDIA | BUG | `_cycle_counts` filtra `status IN ('QUEUED','SENT')`. |
| B-09 | MEDIA | BUG | Quitar `_ZONE_HINT_RE` como filtro obligatorio; usarlo solo para desambiguar. |
| B-10 | MEDIA | DOC | `02_modelo_datos.md`: estados reales (`DRAFT…NEEDS_OPERATOR`, sin `PAID`). |
| B-11 | MEDIA | DEC | Decidir si el contacto de venta entra en la transacción o si se acepta y se reintenta. |
| B-12 | MEDIA | BUG | `category_for`: `entity` de producto antes que `source` del bot. |
| B-13 | MEDIA | DEC | Fijar 100 (doc) o 200 (API) y aplicarlo también en el dominio. |
| B-14 | BAJA | BUG | Eliminar `conversations.set_summary` (sin llamadores) o escribir `summary_through_message_id`. |
| B-15 | BAJA | DOC | Quitar `SENDING` del modelo o implementarlo. |
| B-16 | BAJA | DEC | Decidir la regla de teléfonos que empiezan por `53` y alinear `sales`/`pii`. |

### C — IA y L3 (26)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| C-01 | CRITICAL | DEC | Rediseño de lecturas tipadas: diferido; no se declara «cableado» en la doc. |
| C-02 | CRITICAL | BUG | `commit` debe persistir el listado nuevo (`context["last_listing"]`), no `frame.last_listing` viejo. |
| C-03 | ALTA | BUG | Pasar `EVIDENCIA DE ESTE TURNO` al compositor **antes** de generar. |
| C-04 | ALTA | BUG | Ligar cada negación a su entidad; `no_facts` no justifica «no hay laptops». |
| C-05 | ALTA | BUG | `on`: reintento con corrección y fallback determinista; test del efecto, no solo del validador. |
| C-06 | ALTA | BUG | Redactar `input_json`/`output_json` en SQLite; no solo el log. |
| C-07 | ALTA | DEC | Implementar `output_model`/`redact`/TTL o retirarlos del contrato y de la doc. |
| C-08 | ALTA | DEC | Timeout real (hilo/`wait_for`) o documentar que es post-hoc; no prometer cancelación. |
| C-09 | ALTA | BUG | Cambiar la variante de `greeting`; añadir check de persona en guardrails. |
| C-10 | ALTA | DEC | Documentar el NLU ligero como decisión de latencia o enriquecerlo con hechos/producto. |
| C-11 | ALTA | DEC | Implementar tasas con denominador o corregir la doc que las declara medidas. |
| C-12 | MEDIA | DOC | Nombres reales de trazas (`assemble/interpret/tool_plan/plan/decide/compose/persist`); `read` no existe. |
| C-13 | MEDIA | BUG | Una sola captura de hechos por turno o borrar el producto heredado cuando se descarta. |
| C-14 | MEDIA | BUG | Pedir como máximo dos slots por mensaje. |
| C-15 | MEDIA | DOC | Retirar `TurnOutput/Action/DeliverySlots` del doc 04 o implementarlos. |
| C-16 | MEDIA | DEC | Vendorizar Whisper o documentar la descarga de primer uso. |
| C-17 | MEDIA | BUG | `NLU_TASK`: incluir `cantidad` en el JSON de ejemplo. |
| C-18 | MEDIA | BUG | Claves de modo por dominio (`zones`, `logistics`, `offers`) o documentar el fallback a sales. |
| C-19 | MEDIA | DOC | Alinear doc 01/03 con `HISTORY_WINDOW=20`, `SUMMARY_EVERY=10`, `0.8/2.5` y delays 0. |
| C-20 | MEDIA | DUP D-16 | Ver D-16. |
| C-21 | MEDIA | BUG | Desregistrar `generate_reply` o blindarlo con `external_id`/dedupe. |
| C-22 | MEDIA | BUG | Quitar `MLC` del esquema/prompt TCP; usar `notes`. |
| C-23 | MEDIA | BUG | Mover `queja_count`/`otro_count` al `commit` (un solo punto de escritura). |
| C-24 | BAJA | DEC | L3.5 diferido: añadir fallback explícito a operador para garantía/pago/transporte. |
| C-25 | BAJA | DOC | Docstrings de `references.py`, `llm.py`, `orchestrator.py` en estado L3.0. |
| C-26 | BAJA | DUP F-26 | Ver F-26. |

### D — Canales y scheduler (17)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| D-01 | CRITICAL | BUG | Re-lanzar `FloodWait`/`SlowMode` antes del fallback Markdown; persistir cooldown. |
| D-02 | CRITICAL | DEC | **Hecho:** Bot API eliminado (código, token, `aiogram`, tests y guía); migración `025` deja conversaciones y grupos en `userbot` + operador humano. |
| D-03 | ALTA | DEC | Decidir si el TCP habla siempre por userbot (documentarlo) o respetar `conversation.identity`. |
| D-04 | ALTA | BUG | Conservar `retry_after` en `RateLimited`/`available_at` del bot. |
| D-05 | ALTA | BUG | `telegram_logout`: no duplicar `.session` si ya está. |
| D-06 | ALTA | BUG | Mapear RPC de servidor/red a transitorio y reintentar. |
| D-07 | ALTA | BUG | Idempotencia de `send_broadcast` (evento/marca antes de enviar; imagen+texto). |
| D-08 | ALTA | DOC+BUG | Doc: gap real 1.5 s + bucket; implementar topes min/hora o quitar las variables. |
| D-09 | MEDIA | BUG | Usar `allow_broadcast=False` de verdad o eliminar el parámetro. |
| D-10 | MEDIA | BUG | Reiniciar polling o marcar `available()=False` y exponer salud. |
| D-11 | MEDIA | BUG | Marcar también `send_image`/`send_audio` como programáticos. |
| D-12 | MEDIA | DUP D-02 | El endpoint debug no debe reescribir identidad. |
| D-13 | MEDIA | BUG | Validar `channel` contra `sender`; no enviar WhatsApp por Telegram. |
| D-14 | MEDIA | BUG | `resolve_peer` pasa por `_guard_account` y `_map_or_cool_down`. |
| D-15 | MEDIA | BUG | `sent_at` al enviar y `available_at` con el jitter del grupo. |
| D-16 | BAJA | BUG | Eliminar la primera `send_message` muerta de `handlers.py`. |
| D-17 | BAJA | BUG | Tests de FloodWait, identidad, logout, bucket y difusión. |

### E — Dashboard (20)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| E-01 | CRITICAL | FIX | Bundle recompilado en `715baa1`; ya contiene `Grounding`/`top_tools`. |
| E-02 | CRITICAL | BUG | `base: "/"` (o `HashRouter`) + rebuild; probar F5 en `/customers/:id`. |
| E-03 | ALTA | BUG | Validar PIN contra `/api/health` y sincronizar 401 con `AuthProvider`. |
| E-04 | ALTA | BUG | Renderizar `isError`/`error` en catálogo y mutaciones. |
| E-05 | ALTA | BUG | Renderizar errores de ventas, ledger y followups; no como vacío. |
| E-06 | ALTA | BUG | Añadir `supplier_id` a `ProductPatch` o quitar el campo de la UI. |
| E-07 | MEDIA | BUG | Añadir `category_ids`/`categories` a tipos y formulario. |
| E-08 | MEDIA | BUG | Guardas para snapshots `{}`/inválidos en auditoría. |
| E-09 | MEDIA | BUG | Deduplicar `older` tras refetch y `catch` en `loadOlder`. |
| E-10 | MEDIA | BUG | `QUEUED` en color neutro, no destructivo. |
| E-11 | MEDIA | BUG | Mostrar conflictos de contactos en el preview de merge. |
| E-12 | MEDIA | BUG | No guardar si falló la carga; validar números (`NaN`/vacío). |
| E-13 | MEDIA | BUG | Errores de LLM y `try/catch` en el confirm. |
| E-14 | MEDIA | BUG | Confirmación antes de aprobar una mutación (envía mensajes). |
| E-15 | BAJA | BUG | Reintentar solo 5xx/red, no 400/404/409/422. |
| E-16 | BAJA | BUG | Separar `CustomerStatus` (lectura) de `CustomerPatchStatus`. |
| E-17 | BAJA | BUG | Tipar `deleteProduct` como `{ok,id,status}`. |
| E-18 | BAJA | BUG | Exponer `active` en `listZones`. |
| E-19 | BAJA | BUG | No conservar counts viejos; invertir énfasis del filtro. |
| E-20 | MEDIA | DUP A-02 | Política de PIN y throttling; ver A-02/E-03. |

### F — Documentación raíz (27)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| F-01 | CRITICAL | DOC | README: seed demo reproducible en clon limpio (incluir fixture sintético o `--real-data` explícito). |
| F-02 | ALTA | BUG+DOC | Default de modelo instalado o error explícito; actualizar 00/01/05/06 y `.env.example`. |
| F-03 | ALTA | DOC | GUIA_TCP: no adivinar; pedir referencia (`ask_tcp_reference`). |
| F-04 | ALTA | DOC | GUIA_OPERADOR: el default es autónomo, no asistido. |
| F-05 | ALTA | DOC | README: prefijo `CUADRA_` en las tres variables. |
| F-06 | ALTA | DOC | 00/01/03/10: delays reales 0 (o decisión de reactivarlos). |
| F-07 | MEDIA | DUP D-08 | Gap 8 s obsoleto. |
| F-08 | MEDIA | DOC | Presupuesto de contexto: 50 mensajes / 12000 tokens sobre 16K (ya alineado en código). |
| F-09 | MEDIA | DOC | `_TABLE_LIMIT=10`. |
| F-10 | MEDIA | DOC | README: los datos demo requieren `seed_real.json` local. |
| F-11 | MEDIA | DOC | Planes: Ventas/Hito 8 ya están implementados. |
| F-12 | MEDIA | DOC | `02_modelo_datos`: 24 migraciones, no 001–010. |
| F-13 | MEDIA | DOC | Mapa de módulos: routers y `ai/orchestrator`, `ai/turn/*`. |
| F-14 | MEDIA | DOC | `09_seed_demo_data`: 41 productos / 33 difusiones / 16 zonas. |
| F-15 | MEDIA | DOC | `07_telegram_bot` queda retirado; el TCP se configura en el userbot (`telegram_id` = `@usuario`, `peer_id` = numérico). |
| F-16 | MEDIA | DUP A-10 | Corrupción de BD: doc y código. |
| F-17 | MEDIA | DUP G-17 | Gobernador adaptativo: cambio de rumbo. |
| F-18 | MEDIA | DEC | Persistir bucket o documentar que arranca lleno. |
| F-19 | MEDIA | DOC | Plan: valores recomendados que no se aplicaron. |
| F-20 | MEDIA | DEC | Prioridad TCP: dejar la actual o igualarla a cliente. |
| F-21 | MEDIA | DOC | Bake-off: variables `CUADRA_*` y modelo instalado. |
| F-22 | BAJA | DOC | `branding.md`: paleta/eslogan obsoletos o marcarlo histórico. |
| F-23 | BAJA | DOC | `initial_files/prompt.md`: marcar como histórico/descartado. |
| F-24 | BAJA | DOC | `10_contexto`: reforzar el aviso de documento histórico. |
| F-25 | MEDIA | DOC | 01/04: quitar «la más antigua» y `dato_proveedor`. |
| F-26 | BAJA | DUP C-26 | Prompt publicado vs prompt real. |
| F-27 | BAJA | DOC | Lista de dependencias: `python-multipart`, `fastembed`. |

### G — Documentación de fases (21)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| G-01 | CRITICAL | DUP C-05 | `grounding=on` no-op. |
| G-02 | ALTA | DUP A-06 | Prefijo `CUADRA_`. |
| G-03 | ALTA | DOC | Runbook: cambiar modo requiere reinicio (o mutar `config` en proceso). |
| G-04 | ALTA | DOC | L3.7: no marcar «todas las métricas»; listar las pendientes. |
| G-05 | ALTA | DOC | «tools 100/100» → «100 % en 6 casos». |
| G-06 | ALTA | DOC | Estado git real: `e951158` + este pase documental; 636 tests. |
| G-07 | ALTA | DOC | Guía 16: BD temporal/`--db`, nunca borrar la real sin backup. |
| G-08 | MEDIA | DOC | Bitácora: fecha real y entradas L3. |
| G-09 | MEDIA | DEC | Umbral recall@3: elegir 90 % o 95 % y aplicarlo. |
| G-10 | MEDIA | DEC | Umbral p95: elegir uno y retirar los otros. |
| G-11 | MEDIA | DOC | Visión: `pipeline.py` ya es fachada de 116 líneas. |
| G-12 | MEDIA | DOC | Caso semilla: fue falso negativo, no «incluyó la laptop». |
| G-13 | MEDIA | DUP C-12 | `turn_watchdog` vs `turn_timeout`. |
| G-14 | MEDIA | DUP C-12 | `orchestrator.read` no existe. |
| G-15 | MEDIA | DOC | 81.8 % vino de 55 turnos, no de la batería de 7. |
| G-16 | MEDIA | DOC | Informe P0: la hipótesis C2 fue refutada. |
| G-17 | MEDIA | DEC | Gobernador adaptativo: marcar abandonado y explicar el bucket. |
| G-18 | MEDIA | DOC | Guía 16: PIN real del entorno, no `0000`. |
| G-19 | MEDIA | DOC | Visión: 61 NLU y 643 tests. |
| G-20 | BAJA | DOC | Ranking: disponibilidad es desempate, no peso 0.05. |
| G-21 | MEDIA | DOC | Cierres: debounce real 0.8/2.5. |

### H — Tests, golden y scripts (24)

| ID | Sev | Veredicto | Acción |
|---|---|---|---|
| H-01 | CRITICAL | BUG | Evaluar `must_not_call` y fallar si aparece; test con tool extra. |
| H-02 | CRITICAL | BUG | `latency_report`: `fromisoformat` y comparación ISO. |
| H-03 | CRITICAL | BUG | `--reset` borra `turns`/`messages` antes de conversaciones. |
| H-04 | ALTA | BUG | `eval_agent` evalúa `NLU_TASK_LIGHT` (lo que usa el bot). |
| H-05 | ALTA | BUG | Métricas de `cantidad`/`datos_faltantes` en el golden. |
| H-06 | ALTA | BUG | `golden/products.json` con `categorias` y `zonas_entrega`. |
| H-07 | ALTA | BUG | Percentil nearest-rank único y compartido. |
| H-08 | ALTA | BUG | Detección de fugas en todas las respuestas, no solo `x*`. |
| H-09 | ALTA | BUG | `backfill_turn_outcomes`: conservar el texto del error. |
| H-10 | ALTA | BUG | Seed: quitar zonas sobrantes para que Centro no esté cubierto. |
| H-11 | MEDIA | BUG | Inyectar `history` en el golden NLU. |
| H-12 | MEDIA | BUG | Grounding exacto (`set(kinds) == {expected}`). |
| H-13 | MEDIA | BUG | Test de economía interna en lenguaje natural. |
| H-14 | MEDIA | BUG | Misma normalización en evaluador y runtime. |
| H-15 | MEDIA | BUG | Tests propios de `eval_tools` (`must_not_call`, plurales, excepción). |
| H-16 | MEDIA | DEC | Replay con compositor real o retirar la promesa «mismas respuestas». |
| H-17 | MEDIA | DEC | Incluir evaluadores en `check_all`/CI o dejar de usarlo como sello L3. |
| H-18 | MEDIA | DOC | Bake-off: corpus propio y no comparable con el golden oficial. |
| H-19 | MEDIA | DOC | Un solo recuento de golden (61/12/6/15/8). |
| H-20 | MEDIA | BUG | `eval_agent` usa la capa de transporte de `llm`. |
| H-21 | MEDIA | BUG | Umbral y exit code en `eval_retrieval`; separar sin señal. |
| H-22 | BAJA | BUG | Seed idempotente también con ventas parciales. |
| H-23 | BAJA | BUG | `--db` en los tres seeds o documentar la limitación. |
| H-24 | MEDIA | DOC | Visión: ya existen golden de tools/grounding/references. |

---

## 4. Duplicados que no se deben arreglar dos veces

| Problema | IDs |
|---|---|
| Variables `AGENT_*` sin `CUADRA_` | A-06 = F-05 = G-02 |
| Delays humanos/documentados | A-11 = F-06 = C-19 |
| Corrupción de BD sin fail-fast | A-10 = F-16 |
| `grounding=on` no-op | C-05 = G-01 |
| `send_message` duplicado | C-20 = D-16 |
| Prompt 03 vs código | C-26 = F-26 |
| Gap 8 s del userbot | D-08 = F-07 |
| Gobernador adaptativo | F-17 = G-17 |
| PIN débil | A-02 ≈ E-20 ≈ G-18 |
| Trazas de fase | C-12 = G-13 = G-14 |
| Recuentos de golden | G-19 ≈ H-19 |
| Identidad debug | D-12 = D-02 |
| Modelo por defecto | F-02 ≈ F-21 |

## 5. Lo que la auditoría no prueba

- Las cifras de modelo (tok/s, latencia, NLU) no se reprodujeron; el modelo
  local y los logs están fuera del árbol.
- Los hallazgos de UI (E) son estáticos: no se abrió el dashboard contra cada
  estado de error.
- D-02 cambia de alcance: el Bot API se elimina por decisión de producto; no
  hay colisión bot/userbot que probar. Lo que queda es el operador humano como
  respaldo del userbot.
- H-03 solo rompe cuando ya existen turnos; con BD recién sembrada no
  reproduce.
- `L_findings_final.md` omite 86 MEDIA; no debe usarse como índice completo.

## 6. Orden de ejecución propuesto

1. **P0 mecánico** (hecho, `e951158`): A-01, B-01, D-01, H-03, A-04 y E-02.
   D-02 queda para un corte con diseño.
2. **Verdad documental** (hecho, `fb87f23`): F-01–F-06, G-02–G-07, G-18, README,
   plan 15, guía 16, runbook y docs de estado.
3. **P1 de medición** (hecho): H-01, H-02, H-04, H-06, H-07 y H-08.
4. **Canal único** (hecho): Bot API eliminado; userbot + operador humano
   (sustituye el alcance original de D-02).
5. **L3.8 mínimo** (siguiente): C-02, C-03, C-04, C-05, C-06, C-09, C-13.
6. **Resto P2/P3** por área, sin mezclar con L3.8.

Cada corte: test primero, `check_all.ps1 -SkipBuild` verde, commit pequeño y
sin push salvo pedido explícito.

## 7. Próximo paso

**Hecho:** P0 mecánico (`e951158`), verdad documental (`fb87f23`), contexto
medido (16K / 12000 / 50), P1 de medición y canal único (Bot API fuera, `55638eb`).

**P1 en números reales:**
- `eval_tools`: 100 % de selección y argumentos en 6 casos, **0 violaciones**
  de `must_not_call`.
- NLU con `NLU_TASK_LIGHT` (la ruta viva): **61/61**. Antes de corregir el
  evaluador se publicaba 60/61 con el prompt completo, que el bot no usa; al
  medir el ligero por primera vez dio 52/61 y se ajustó el prompt.
- Composición: **0 fugas en los 12 casos** (antes solo se miraban los `x*`).
- `latency_report` acepta ISO real y el percentil es nearest-rank único.
- Golden de productos actualizado a `categorias`/`zonas_entrega`.

**L3.8a ejecutado (2026-11-29):**
- **C-02:** `commit` conserva el listado nuevo del turno.
- **C-03:** la evidencia se arma antes de componer y el compositor recibe
  `EVIDENCIA DE ESTE TURNO`.
- **C-04:** una negación de catálogo solo se justifica con evidencia de
  catálogo vacía; `memory.facts: no_facts` ya no sirve.
- **C-05:** `grounding=on` reintenta una vez con corrección y cae a plantilla
  determinista; deja eventos `grounding_retry`/`grounding_blocked`.
- **C-06:** `traces` guarda input/output con PII enmascarada en SQLite.
- **C-09:** saludo sin «asistente» + guardrail de persona.
- **C-13:** una sola captura de hechos por turno y el producto viejo se limpia
  cuando el turno no resuelve producto.
- **Arranque:** el userbot se inicia antes de la cola y la venta “pendiente”
  del seed queda en `PENDING_APPROVAL`, así no se auto-despacha al arrancar.
- Suite: **653 tests OK**.

**Cierre del backlog (2026-11-29):**
- **Chat real:** se retiró «reserva» (la CTA es «¿Confirmas el pedido?»); un
  rechazo claro detiene la venta antes de pedir datos; una pregunta del TCP ya
  no viaja al cliente; `resume_escalations` resuelve solo la escalación
  correlacionada; peso/color/material entran al guardrail de specs.
- **B-02:** el cambio de cantidad recalcula desde el snapshot de la venta.
- **B-03:** la selección manual de grupos respeta categorías, incluido
  `category_id = NULL`.
- **B-04:** `merge` mueve `customer_channels` y una identidad `MERGED` resuelve
  al cliente superviviente.
- **D-05:** `telegram_logout` acepta la sesión con o sin sufijo `.session`.
- **D-06:** errores 5xx/timeout de Telethon se reintentan como transitorios.
- **D-07:** marcas por parte (`image`, `text`, `image_caption`) impiden
  duplicar un post tras un crash; un `enqueue` fallido deja el post `FAILED`,
  no `QUEUED` huérfano.
- **A-02/A-03:** `DEBUG=0` por defecto; bind loopback por defecto y `-Lan`
  exige un PIN distinto de `0000`.
- **A-05/A-09/A-12/A-13:** `?status=` real en difusiones, `customers_total`
  sin merged/suppliers, cotas de `limit`/`offset` y tope de audio de debug.
- **E-03:** el login valida el PIN contra `/api/health` y un 401 cierra la
  sesión del panel.
- **E-04/E-05/E-06:** los paneles muestran errores de query/mutación; el TCP de
  un producto existente ya no se ofrece como editable.
- **L3.8b:** se retiraron los campos muertos del `ToolSpec` (`output_model`,
  `redact`, `cache_ttl_s`, `mode_key`); el timeout se lee en cada llamada y se
  documenta como post-hoc; métricas con denominador (`*_rate`, `turns_today`).
- **H-10:** el seed fija exactamente Playa + Marianao, así «Centro no cubierto»
  no depende de un seed anterior.
- **Escalación (2026-11-29):** la pregunta al TCP incluye la frase original del
  cliente; la plantilla ya no repite la aclaración; la respuesta al cliente se
  redacta con el modelo a partir de la pregunta + respuesta + resumen, con
  verificación de que no se pierdan datos y fallback determinista. Una pregunta
  del TCP sigue sin reenviarse al cliente.
- Suite: **672 tests OK**; `check_all.ps1` verde (tests, tipos y build).

**Siguiente:** C-10 (NLU enriquecido), carga/replay y decisión de merge
`development → main`.
