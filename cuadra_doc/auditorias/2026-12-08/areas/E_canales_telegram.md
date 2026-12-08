# Área E — Canales, cola y operación Telegram

**Hallazgos:** `CHN-01`, `CHN-02`, `AG2-02` (frontera con v2).
**Código revisado:** `channels/telegram_user.py`, `channels/rate_limit.py`,
`channels/base.py`, `channels/__init__.py`, `ai/queue.py`,
`ai/handlers.py`, `scheduler/*`, `start_cuadra.ps1`, `stop_cuadra.ps1`.

## 1. Lo que está bien

- **Un solo userbot, sin Bot API:** el diseño elimina la ambigüedad de identidad
  que motivó la auditoría anterior.
- **Cola persistente:** jobs, reintentos, backoff, `PermanentJobError` y
  `RateLimited` con `retry_at`; sobrevive reinicios (`ai/queue.py`).
- **FloodWait real:** `_map_or_cool_down` persiste `blocked_until` en
  `sender_state` para toda la cuenta (`telegram_user.py:563-572`).
- **Token bucket + piso por chat:** implementados y usados por v1
  (`rate_limit.py:232-285`, `handlers.py:601-632`).
- **Idempotencia de acuse:** `escalation_sent`, `message_sent` y `tcp_processed`
  evitan duplicados por reintento.
- **Fallback Markdown:** si el modo Markdown falla, reintenta plano, pero nunca
  reintenta sobre FloodWait (`telegram_user.py:606-636`).
- **Arranque/parada:** lock de instancia y parada del LLM gestionado.

## 2. Hallazgos

### CHN-01 — v2 se salta el pacing

- El worker v2 llama `adapter.send_text` directo (`agent/worker.py:96-118`).
- `send_text` solo mira cooldown (`_guard_account`) y marca acción; no consume
  token bucket ni respeta el piso por chat.
- `_pace_send` vive en `ai/handlers.py:601-632` y solo lo usan los handlers v1.
- `deliver_due` puede enviar hasta 20 mensajes por iteración.
- **Impacto:** ráfagas que pueden provocar FloodWait/PeerFlood y bloquear la
  cuenta.
- **Recomendación:** mover el pacing al canal o reutilizar `_pace_send` desde el
  worker v2.

### CHN-02 — Scripts de parada y rutas fijas

- `stop_cuadra.ps1` mata **todos** los procesos `llama-server` por nombre, no
  solo el gestionado por Cuadra.
- `start_cuadra.ps1` y `stop_cuadra.ps1` hardcodean `backend\data\cuadra.lock`.
- El health de arranque siempre usa `127.0.0.1`, aunque `-BindHost` sea otro.
- **Impacto:** puede matar un LLM ajeno, ignorar `CUADRA_DATA_DIR` y dar falsos
  negativos de arranque.
- **Recomendación:** PID/sesión gestionada, resolver el data dir y el host del
  bind desde la misma configuración del core.

### AG2-02 — Rate limit en el outbox v2

- El worker v2 no distingue `RateLimited`; lo trata como error genérico.
- Un FloodWait de una hora termina en `FAILED` a los 35 s.
- **Impacto:** mensajes perdidos justo cuando Telegram pide calma.
- **Recomendación:** rama específica con `retry_at`, sin consumir intentos
  normales; ver `03_HALLAZGOS.md#AG2-02`.

## 3. Flujo de envío v1

```text
handler (send_message / escalation / broadcast)
  -> _pace_send: token bucket + piso por chat
  -> telegram_user.send_text
       -> _guard_account (cooldown)
       -> _resolve
       -> send_message (Markdown / plano)
       -> _map_or_cool_down
       -> mark_action
```

Es el camino correcto. El problema es que v2 no lo usa.

## 4. Scheduler

- `check_escalation_timeouts`: reintenta una vez y marca `TIMEOUT`.
- `close_idle_conversations`: cierra conversaciones, no ventas.
- `purge_llm_traces`: 30 días.
- `purge_old_messages`: retención configurable, solo `messages`.
- `scan_customer_signals`: cada 5 min.
- `queue_sale_followups`: ventana 09:00–20:00 America/Havana.
- **Observación:** no hay job de backup ni de purga de `conversation_events`
  (ver `INF-05`, `AG2-03`).

## 5. Recomendaciones de cierre

1. Unificar pacing en un solo punto; no duplicar reglas en v1 y v2.
2. Añadir una prueba de ráfaga y de FloodWait para el worker v2.
3. Cambiar los scripts a PID/sesión y a configuración compartida.
4. Documentar la semántica de entrega (al-menos-una-vez) y sus duplicados
   posibles.
