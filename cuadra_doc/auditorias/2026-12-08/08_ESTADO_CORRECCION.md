# 08 — Estado de corrección funcional (2026-12-08)

## 1. Alcance de este bloque

Este documento cierra la parte **funcional** de la auditoría
`2026-12-08`. La seguridad del PIN, la retención del ledger y el hardening de
migraciones quedan explícitamente para el bloque previo a producción.

- Rama: `v2`
- Base de trabajo: commit `7b49d80` + correcciones de este bloque
- Migración nueva: `030_audit_2026_12_08.sql`
- Suite ejecutada desde `backend/`:
  `.venv\Scripts\python.exe -m unittest discover -s tests -v`

## 2. Hallazgos corregidos

| ID | Estado | Cambio | Regresión |
|---|---|---|---|
| `DOM-01` | Resuelto | `sales.commission_rate` guarda la tarifa congelada. `create_sale` la persiste y `update_sale_quantity` recalcula desde ella, no desde el total. | `FIXED 2→3` y `PERCENT 1→2` con ledger exacto en `test_sales_finance.py`. |
| `DOM-02` | Resuelto | `stock` rechaza negativos en Pydantic y dominio; `update_product` exige `stock >= stock_reserved`. | Stock negativo y stock bajo reservas en `test_catalog_tools.py`. |
| `AG2-01` | Resuelto | El runtime captura fallos del compositor, responde con plantilla determinista por movimiento, confirma una venta ya creada con su código, abre escalación visible si hay producto y registra alerta `composer_failed`. El turno termina en `DONE`, nunca queda `OPEN` en silencio. | `test_v2_runtime.py`, `test_v2_actions.py`, `test_v2_adapters.py`, `test_v2_eval_runner.py`. |
| `AG2-02` | Resuelto | `outbox` distingue `RateLimited`: el pacing local no consume intentos; un castigo real incrementa `rate_limit_hits` y al agotar `QUEUE_RATE_LIMIT_MAX_HITS` marca `FAILED` con alerta crítica. | FloodWait de 1 h y agotamiento de hits en `test_v2_worker.py`. |
| `CHN-01` | Resuelto | El worker v2 consume el mismo token bucket y el mismo piso por chat que v1 antes de enviar. | Ráfaga con bucket lleno, quinto mensaje diferido y piso por chat en `test_v2_worker.py`. |
| `AG2-04` | Resuelto | La proyección pliega el ledger completo (sin tope de 1.000), guarda `last_event_id` y `get_state` devuelve `None` si hay eventos posteriores. El runtime reproyecta y persiste. | Proyección con 1.006 eventos y detección de proyección obsoleta en `test_v2_ledger.py`. |
| `AG2-05` | Resuelto | `map_intent` detecta abuso con patrones deterministas y mapea saludos a `SMALL_TALK`; la política ya los deriva a handoff o charla. | Abuso y saludo en `test_v2_adapters.py`. |
| `AG2-06` | Resuelto | Crear una escalación v2 deja la conversación en `WAITING_TCP`; resolverla anexa `handoff_resolved`; cerrar anexa `conversation_closed`. | `test_v2_actions.py` y `test_catalog_mutations.py`; cierre en `test_conversations_panel.py`. |
| `AG2-08` | Resuelto | Cerrar una conversación cancela `outbox` pendiente y jobs `send_message`; el worker y `send_message` revalidan `CLOSED` antes de enviar. | `test_v2_worker.py` y `test_conversations_panel.py`. |
| `AG2-09` | Resuelto | Tras crear la venta, el estado pasa a `POST_SALE` y la etapa a `POST_SALE`. | `test_v2_sale.py`. |
| `INF-03` | Resuelto | El core comprueba `PRAGMA quick_check` **antes** de migrar; si falla, aborta el arranque con un mensaje que remite a backups. | `test_hardening.IntegrityGuardTests`. |

## 3. Hallazgos diferidos

| ID | Motivo | Bloque |
|---|---|---|
| `INF-01` | PIN, rate limit de intentos y almacenamiento en `localStorage`. | Hardening de seguridad. |
| `INF-07` | `/docs` y `/openapi.json` sin PIN. | Hardening de seguridad. |
| `AG2-03` | Retención/anonimización de `conversation_events` y hechos. | Hardening de privacidad. |
| `AG2-07` | API y panel de Operación para outbox, alertas, decisiones y coste. Las alertas ya se escriben en la tabla `alerts`. | Siguiente iteración de operación. |
| `INF-02` | Migraciones transaccionales e idempotentes. | Hardening de base de datos. |
| `DOM-03` | Política de ventas estancadas con reserva. Requiere decisión operativa (cancelar, alertar o ambas). | Siguiente iteración de dominio. |
| `AG2-10` | Semántica de entrega al-menos-una-vez. | Documentar o reconciliar con el historial del canal. |
| `AG1-01` | `send_message` duplicado y funciones de 669/508 líneas. | Refactor posterior. |
| `TST-01` | CI, lint, tipos, cobertura y dependencias fijadas. | Calidad. |
| `INF-04`–`INF-06`, `DOC-02`, `DOC-03`, `DSH-01`, `DSH-02` | Riesgos menores o de higiene. | Backlog P2/P3. |

## 4. Verificación

1. Suite completa del backend en verde.
2. Migración `030` aplicada sobre una **copia** de la base real:
   `applied: ['030_audit_2026_12_08.sql']`, con
   `sales.commission_rate`, `conversation_state.last_event_id` y
   `outbox.rate_limit_hits` presentes.
3. La base real no se modificó durante las pruebas. El core debe reiniciarse
   para aplicar `030`.
4. No se hizo push.

## 5. Criterio para cerrar el bloque de seguridad

Antes de producción siguen siendo obligatorios, como mínimo:

- rate limit y bloqueo temporal del PIN, sin `localStorage`;
- retención del ledger v2;
- API/panel de Operación con outbox y alertas;
- migraciones transaccionales con backup previo;
- decisión documentada sobre reservas huérfanas.

Este documento no declara la auditoría completa como cerrada: declara cerrado
el bloque funcional que rompía dinero, entrega, estado o disponibilidad.
