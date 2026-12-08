# Área D — Runtime v2, estado y entrega

**Hallazgos:** `AG2-01` a `AG2-10`.
**Código revisado:** `agent/contracts.py`, `policy.py`, `behavior.py`,
`runtime.py`, `state.py`, `events.py`, `actions.py`, `adapters.py`,
`inbound.py`, `model_gateway.py`, `outbox.py`, `worker.py`, `flags.py`,
migraciones `027`/`028`/`029` y `tests/test_v2_*.py`.

## 1. Arquitectura observada

```text
process_turn (v1 lifecycle)
  -> agent/inbound.py
  -> runtime.handle_turn
       -> understand   (NLU v1 ligero vía model_gateway)
       -> run_tools    (tools de catálogo/ventas/memoria/escalaciones)
       -> policy/behavior (puro)
       -> actions      (deals, escalaciones, ventas)
       -> compose      (LLM + guardrails)
       -> events/state projection
       -> outbox.enqueue
  -> worker.run_forever
       -> telegram_user.send_text
```

La frontera está bien pensada: política pura, acciones idempotentes, ledger
append-only, proyección reconstruible y outbox separado. Es un buen esqueleto.

## 2. Lo que está bien

- **Contratos tipados:** `Mode`, `Move`, `Intent`, `Understanding`, `Decision`.
- **Ledger append-only:** `conversation_events` con `idempotency_key` único y
  `fold` puro (`events.py`, `state.py`).
- **Idempotencia de turno:** `outbox.get_by_key` evita recomponer un turno
  repetido; las pruebas lo cubren (`test_v2_runtime.py`).
- **Oferta/venta idempotente:** `actions.confirm_sale` reutiliza una venta
  activa del mismo producto y enlaza el deal.
- **Gateway ordenado:** pin/prioridad, deadline global, registro de intentos y
  avance entre modelos (`model_gateway.py`).
- **Outbox con claim y recuperación de `SENDING` vencido** (`outbox.py:103-130`).
- **Engine switch:** global persistido y override por conversación, con rollback
  inmediato (`flags.py`, `routes_settings.py`, `routes_conversations.py`).
- **Evaluación:** runner de 8 escenarios y rehearsal operativo con adaptadores
  falsos.
- **Seed v2:** 25 productos, 8 zonas y TCP realista; `--reset-conversations`
  conserva configuración.

## 3. Hallazgos

### AG2-01 — Sin fallback determinista

- `runtime.py:286` no captura el fallo de `compose`.
- `adapters.py:335-380` lanza `GuardrailViolation` tras dos intentos.
- `model_gateway.complete` lanza si todos los modelos fallan.
- El turno se libera y la cola lo reintenta; al agotar intentos queda `FAILED`
  y el turno `OPEN`, sin respuesta ni escalación.
- El diseño v2 promete plantilla segura (`V2_AGENTE_VENTAS.md:406`); no existe.
- **Prioridad:** P0. Ver `03_HALLAZGOS.md#AG2-01`.

### AG2-02 — Rate limit mal clasificado

- `worker.deliver_next` captura todo y llama `mark_failed`.
- `RateLimited` es `TimeoutError`, pero no se distingue; 3 intentos y `FAILED`.
- Reproducción con FloodWait de 1 h: `FAILED` a los 35 s.
- La cola v1 sí lo maneja; el worker v2 no.
- **Prioridad:** P0. Evidencia en `evidencia/repro_ag2_02.txt`.

### AG2-03 — PII sin retención en el ledger

- `message_inbound`/`message_outbound` guardan el texto completo
  (`runtime.py:118-122,300-307`).
- `purge_old_messages` solo borra `messages` (`maintenance.py:136-185`).
- No hay purga de `conversation_events` ni de `conversation_state`.
- **Prioridad:** P0 por privacidad.

### AG2-04 — Proyección truncada/obsoleta

- `events.list_events` limita a 1000; `state.project` no lo evita.
- No hay `last_event_id`; `get_state` no verifica frescura.
- Un crash tras los eventos y antes de proyectar deja estado viejo.
- **Prioridad:** P1.

### AG2-05 — Abuso y small talk fuera del NLU real

- `_INTENT_MAP` no tiene `SMALL_TALK`.
- `abusive` nunca se asigna en `map_intent`.
- Las ramas de `behavior.py` existen, pero no se alcanzan.
- **Prioridad:** P1.

### AG2-06 — Escalación y cierre no actualizan estado/ledger

- `actions.escalate_question` no marca `WAITING_TCP`.
- `send_escalation` tampoco.
- `handoff_resolved`/`conversation_closed` no se escriben.
- El contador `waiting_tcp` y el estado v2 quedan desalineados.
- **Prioridad:** P1.

### AG2-07 — Observabilidad incompleta

- Sin API/panel de outbox, alertas, `turn_decisions` o `llm_usage`.
- `alerts` no recibe escrituras; `turn_decisions` tampoco; `llm_usage` tampoco.
- Un `FAILED` de entrega es invisible.
- **Prioridad:** P1.

### AG2-08 — Cierre no cancela outbox

- `conversation_panel.close` solo borra `process_turn`.
- `send_message` no comprueba `CLOSED`.
- Un outbox pendiente puede enviarse tras el cierre.
- **Prioridad:** P1.

### AG2-09 — `POST_SALE` inalcanzable

- `next_mode(CONFIRM_SALE) -> CLOSING`.
- `Mode.POST_SALE` no se produce nunca.
- El dashboard no distingue cierre de posventa.
- **Prioridad:** P2.

### AG2-10 — Entrega al-menos-una-vez

- `SENDING` vencido se recupera y reenvía.
- Si el proceso cae entre el envío y `mark_sent`, el cliente puede recibir dos
  veces.
- **Prioridad:** P2; documentar o reconciliar.

## 4. Cobertura de pruebas v2

| Archivo | Qué cubre | Qué falta |
|---|---|---|
| `test_v2_runtime.py` | Ledger, estado, outbox, duplicado, fallo de compose | Fallback, proyección >1000 |
| `test_v2_sale.py` | Oferta → datos → venta, stock, cobertura, rechazo | Cantidad >1, cierre |
| `test_v2_outbox.py` | Enqueue, claim, sent, failed, stale | `RateLimited` |
| `test_v2_worker.py` | Éxito, fallo, max attempts, sender | Rate limit, pacing, cierre |
| `test_v2_adapters.py` | NLU, tools, compose, guardrails | Abuso, small talk real |
| `test_v2_policy.py` | Prioridades del árbol | Integración con NLU real |
| `test_v2_model_gateway.py` | Orden, pin, avance, deadline | `llm_usage`/coste |
| `test_v2_identity.py` | CI y merge | Deals/eventos tras merge |
| `test_v2_schema.py` | Tablas e índices | Purga/retención |
| `test_v2_rehearsal.py` | Flujo operativo con fakes | Telegram real (fuera de alcance) |

## 5. Recomendaciones de cierre

1. No activar v2 global hasta cerrar `AG2-01`, `AG2-02`, `CHN-01` y `AG2-03`.
2. Unificar el envío v1/v2 en un solo punto de pacing y rate limit.
3. Añadir `last_event_id` y purga de ledger.
4. Añadir panel/API de operación antes de confiar en v2 para ventas reales.
5. Completar el NLU v2 con abuso/small talk y probarlo desde el adaptador.
6. Decidir si `turn_decisions`/`llm_usage`/`alerts` se implementan o se retiran.
