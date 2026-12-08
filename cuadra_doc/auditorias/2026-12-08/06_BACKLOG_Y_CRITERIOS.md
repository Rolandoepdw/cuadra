# 06 — Backlog propuesto y criterios de aceptación

Este backlog no se ejecutó: la auditoría no modifica código. Es una propuesta
ordenada para cerrar los hallazgos de `03_HALLAZGOS.md`.

## 1. Orden de ataque

### Bloque P0 — antes de cualquier cutover v2

| # | Ticket | Hallazgo | Archivos principales | Prueba mínima |
|---|---|---|---|---|
| 1 | Corregir la comisión al editar cantidad | `DOM-01` | `domain/sales.py` | Venta FIXED de 2→3 y PERCENT 1→2 con ledger exacto |
| 2 | Fallback determinista y handoff en v2 | `AG2-01` | `agent/runtime.py`, `agent/adapters.py` | Modelo caído y doble guardrail: respuesta segura y estado visible |
| 3 | Respetar `RateLimited` en el outbox v2 | `AG2-02` | `agent/worker.py`, `agent/outbox.py` | FloodWait de 1 h: mensaje PENDING, no FAILED |
| 4 | Aplicar pacing al outbox v2 | `CHN-01` | `agent/worker.py`, `channels/telegram_user.py`, `channels/rate_limit.py` | Ráfaga de 4 y quinto diferido; piso por chat |
| 5 | Retención del ledger v2 | `AG2-03` | `agent/runtime.py`, `scheduler/maintenance.py` | Purga de eventos y hechos con la retención configurada |
| 6 | Rate limit y sesión del PIN | `INF-01` | `api/auth.py`, `dashboard/src/lib/pin.ts`, `config.py` | N fallos bloquean; PIN no persiste en `localStorage` |

### Bloque P1 — antes de operación normal con v2

| # | Ticket | Hallazgo | Archivos principales | Prueba mínima |
|---|---|---|---|---|
| 7 | Validar stock contra reservas | `DOM-02` | `api/models.py`, `domain/catalog.py` | Stock negativo rechazado; stock < reservado rechazado o auditado |
| 8 | Proyección v2 verificable | `AG2-04` | `agent/state.py`, `agent/events.py`, migración | `last_event_id` y >1.000 eventos |
| 9 | Abuso y small talk en el NLU v2 | `AG2-05` | `agent/adapters.py` | `map_intent` con insulto y saludo |
| 10 | Estado de escalación v2 | `AG2-06` | `agent/actions.py`, `agent/inbound.py`, `ai/handlers.py`, `domain/conversation_panel.py` | `WAITING_TCP` y `handoff_resolved` |
| 11 | Panel/API de operación v2 | `AG2-07` | `api/**`, `dashboard/src/panels/operations/**`, `agent/outbox.py` | Listar/reintentar outbox y alertas; coste por modelo |
| 12 | Cierre sin envíos pendientes | `AG2-08` | `domain/conversation_panel.py`, `ai/handlers.py`, `agent/worker.py` | Cerrar con outbox PENDING no envía |
| 13 | Política de ventas estancadas | `DOM-03` | `scheduler/maintenance.py`, `domain/sales.py` | Venta abandonada se marca o cancela según política |
| 14 | Migraciones transaccionales | `INF-02` | `db.py`, migraciones | Fallo a mitad y reintento limpio |
| 15 | Integridad de base fail-closed | `INF-03` | `main.py` | `quick_check` falla: no arranca o solo lectura |
| 16 | Documentación v2/029 | `DOC-01` | `README.md`, `cuadra_doc/01`, `02`, `18` | Estado y tablas v2 documentados |
| 17 | Gate de calidad | `TST-01` | CI/check_all, requirements | CI ejecuta 811+ y falla si no hay cobertura mínima |
| 18 | Regresiones de esta auditoría | `TST-02` | `backend/tests/**` | Una prueba por hallazgo P0/P1 |

### Bloque P2/P3 — siguiente iteración

| # | Ticket | Hallazgo |
|---|---|---|
| 19 | Eliminar `send_message` muerto y dividir hotspots | `AG1-01` |
| 20 | Modo `POST_SALE` real | `AG2-09` |
| 21 | Documentar/limitar entrega al-menos-una-vez | `AG2-10` |
| 22 | Scripts por PID y `CUADRA_DATA_DIR` | `CHN-02` |
| 23 | Code splitting del dashboard | `DSH-01` |
| 24 | Reintentos de query solo 5xx/red | `DSH-02` |
| 25 | Corregir afirmaciones puntuales | `DOC-02` |
| 26 | Versionar auditorías | `DOC-03` |
| 27 | Backup/restore automatizado | `INF-05` |
| 28 | Limpiar binarios duplicados | `INF-06` |
| 29 | Proteger/desactivar `/docs` | `INF-07` |

## 2. Criterios de aceptación detallados

### DOM-01 — Comisión

**Hecho cuando:**

- Una venta `FIXED` de cantidad 2 con tarifa 10 pasa a 3 y el ledger registra
  `commission_earned=30`, `supplier_payout=270`.
- Una venta `PERCENT` al 10 % de 200 USD pasa de 1 a 2 y registra `40`, no `80`.
- `sales.commission` y `commission_ledger.commission_earned` coinciden.
- La prueba falla contra el código actual y pasa con el arreglo.

### AG2-01 — Fallback v2

**Hecho cuando:**

- Con todos los modelos caídos, el turno devuelve una respuesta determinista
  segura o crea una escalación visible; no queda `OPEN` en silencio.
- Con doble `GuardrailViolation`, se registra el motivo, se alerta al operador y
  el turno termina en un estado terminal (`DONE`/`FAILED`/`HANDOFF`).
- Existe una prueba de integración con `GatewayUnavailable` y otra con dos
  respuestas inválidas.

### AG2-02 — Rate limit

**Hecho cuando:**

- `worker.deliver_next` detecta `RateLimited` y usa `retry_at`/`retry_after`.
- El mensaje sigue `PENDING` durante el cooldown y no consume `attempts`
  normales.
- Tras N hits reales, se marca `FAILED` con alerta (no silencio).
- La prueba de una hora de FloodWait no termina en `FAILED` a los 35 s.

### CHN-01 — Pacing

**Hecho cuando:**

- El worker v2 comparte el mismo punto de pacing que v1.
- Una ráfaga de 4 mensajes se permite y el quinto se difiere.
- Dos mensajes al mismo chat respetan `PER_CHAT_MIN_GAP_S`.
- Los topes `USERBOT_MAX_MSG_PER_MIN/HOUR` se aplican también a v2.

### AG2-03 — Retención

**Hecho cuando:**

- Un job de retención borra o anonimiza `conversation_events` y los hechos
  asociados a mensajes viejos.
- La prueba verifica que el texto del cliente ya no está en la base después del
  corte y que las ventas/ledger siguen intactos.

### INF-01 — PIN

**Hecho cuando:**

- N intentos fallidos por IP/ventana se bloquean temporalmente.
- El PIN no se guarda en `localStorage`; se usa `sessionStorage` o cookie
  HttpOnly.
- Un bind no loopback con PIN débil no arranca, incluso sin el script.
- `/docs` y `/openapi.json` están protegidos o deshabilitados.

### DOM-02 — Stock

**Hecho cuando:**

- `stock=-1` devuelve 422/400 y no escribe.
- `stock < stock_reserved` se rechaza o exige una acción explícita con motivo y
  evento de auditoría.
- El panel muestra stock, reservado y disponible sin ambigüedad.

### AG2-04 — Proyección

**Hecho cuando:**

- `conversation_state.last_event_id` se actualiza en la misma transacción que el
  fold.
- Si el ledger tiene un evento posterior, el runtime reproyecta.
- Una conversación con >1.000 eventos conserva oferta y hechos.
- Un crash simulado entre eventos y proyección no pierde estado.

### AG2-06 — Escalación

**Hecho cuando:**

- Crear una escalación v2 deja `conversations.status='WAITING_TCP'`.
- `tcp_process` resuelve la escalación y anexa `handoff_resolved`.
- Cerrar una conversación anexa `conversation_closed`.
- El panel `waiting_tcp` y el detalle v2 coinciden.

### AG2-07 — Operación

**Hecho cuando:**

- `GET /api/operations/outbox` lista PENDING/SENDING/FAILED con antigüedad y
  último error.
- `POST /api/operations/outbox/{id}/retry` reintenta de forma idempotente.
- `GET /api/operations/alerts` lista alertas con estado.
- El panel de Operación muestra outbox, alertas y uso/coste.
- `llm_usage` y `turn_decisions` se escriben o se retiran del diseño.

### AG2-08 — Cierre

**Hecho cuando:**

- Al cerrar, los outbox PENDING se marcan `CANCELLED` y los `send_message`
  pendientes se eliminan o se marcan cancelados.
- `send_message`/`telegram_sender` revalidan el estado de la conversación antes
  de enviar.
- La prueba cierra con un outbox pendiente y verifica que no se llama al
  adapter.

### TST-01/TST-02 — Gate

**Hecho cuando:**

- `check_all.ps1` o CI ejecuta tests, `tsc`, build y lint/tipos.
- `requirements` tiene versiones fijadas o lock.
- Hay un umbral de cobertura y un reporte.
- Cada hallazgo P0/P1 tiene una prueba que falla antes del arreglo.

## 3. Secuencia recomendada de commits

1. `test(sales): reproduce commission drift on quantity update` (rojo).
2. `fix(sales): keep the commission rate frozen on quantity update` (verde).
3. `test(v2): cover outbox rate limit and pacing` (rojo).
4. `fix(v2): park rate-limited outbox messages and share pacing`.
5. `fix(v2): deterministic fallback and visible handoff on compose failure`.
6. `feat(v2): retention for conversation events`.
7. `fix(auth): throttle PIN attempts and stop persisting it in localStorage`.
8. `docs(audit): close 2026-12-08 findings` (solo cuando estén verificados).

Cada commit debe decir **qué**, **por qué** y **cómo se probó**. No mezclar el
arreglo de dinero con refactors de estilo.

## 4. Definición de terminado de la auditoría

La revisión se considera cerrada cuando:

- todos los P0/P1 tienen commit y prueba;
- `03_HALLAZGOS.md` marca cada ID como `resuelto`, `diferido` o `aceptado` con
  justificación;
- el README y `02_modelo_datos` describen el estado real;
- una segunda corrida de `check_all.ps1` pasa;
- el árbol queda limpio y la base real no se tocó durante las pruebas.
