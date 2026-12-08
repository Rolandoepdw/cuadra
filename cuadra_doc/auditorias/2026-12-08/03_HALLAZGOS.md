# 03 — Hallazgos

**Revisión:** 2026-12-08 · **HEAD:** `7b49d80` · **Rama:** `v2`

La lista siguiente es la fuente de verdad de esta auditoría. Los archivos de
`areas/` amplían la evidencia, pero no sustituyen este consolidado.

## Resumen

| ID | Severidad | Área | Título |
|---|---|---|---|
| `DOM-01` | **CRÍTICO** | Dominio/dinero | La edición de cantidad corrompe la comisión congelada |
| `DOM-02` | **ALTO** | Dominio/stock | El stock acepta negativos y valores por debajo de lo reservado |
| `AG2-01` | **ALTO** | Runtime v2 | Sin fallback determinista ni handoff cuando falla el compositor |
| `AG2-02` | **ALTO** | Outbox v2 | `RateLimited` se trata como fallo normal y el mensaje termina `FAILED` |
| `CHN-01` | **ALTO** | Canales | El outbox v2 omite token bucket y piso por chat |
| `AG2-03` | **ALTO** | Privacidad v2 | El ledger v2 guarda texto de mensajes sin retención |
| `INF-01` | **ALTO** | Seguridad | PIN de 4 dígitos sin rate limit, en `localStorage` y con default `0000` |
| `AG2-04` | MEDIO | Estado v2 | Proyección obsoleta o truncada a 1.000 eventos |
| `AG2-05` | MEDIO | NLU v2 | `abusive` y `SMALL_TALK` nunca se producen desde el NLU real |
| `AG2-06` | MEDIO | Estado v2 | La escalación v2 no marca `WAITING_TCP` ni resuelve el ledger |
| `AG2-07` | MEDIO | Observabilidad v2 | Outbox, alertas, decisiones y coste no tienen API ni panel |
| `AG2-08` | MEDIO | Cierre | Cerrar una conversación no cancela outbox ni `send_message` pendientes |
| `DOM-03` | MEDIO | Operación | Reservas huérfanas de ventas abandonadas sin política de expiración |
| `INF-02` | MEDIO | Base de datos | Migraciones no transaccionales y no idempotentes |
| `INF-03` | MEDIO | Base de datos | `quick_check` falla, se registra y el core sigue sirviendo |
| `INF-04` | MEDIO | Seguridad | API keys de proveedores en claro en SQLite |
| `DOC-01` | MEDIO | Documentación | Arquitectura y modelo de datos no cubren v2 ni las migraciones actuales |
| `TST-01` | MEDIO | Calidad | Sin CI, lint, tipos de Python, cobertura ni dependencias fijadas |
| `TST-02` | MEDIO | Pruebas | Faltan regresiones para las rutas críticas encontradas |
| `AG1-01` | BAJO | Mantenibilidad | `send_message` duplicado y hotspots de 669/508 líneas |
| `AG2-09` | BAJO | Estado v2 | `Mode.POST_SALE` es inalcanzable tras cerrar una venta |
| `AG2-10` | BAJO | Outbox v2 | Entrega al-menos-una-vez: duplicado si cae entre envío y `mark_sent` |
| `CHN-02` | BAJO | Scripts | `stop_cuadra.ps1` mata todos los `llama-server`; rutas de datos fijas |
| `DSH-01` | BAJO | Dashboard | Un solo chunk JS de ~995 kB, sin code splitting |
| `DSH-02` | BAJO | Dashboard | Reintentos de query para 400/404/409/422 |
| `DOC-02` | BAJO | Documentación | Afirmaciones puntuales ya obsoletas (badge, grounding, flags, header) |
| `DOC-03` | BAJO | Documentación | La auditoría anterior está ignorada por Git y no es reproducible |
| `INF-05` | BAJO | Operación | Sin backup/restore automatizado de la base real |
| `INF-06` | BAJO | Higiene | ~10 GB de binarios ignorados, con copias duplicadas de llama.cpp |
| `INF-07` | BAJO | Seguridad | `/docs` y `/openapi.json` quedan accesibles sin PIN |

---

## CRÍTICO

### DOM-01 — La edición de cantidad corrompe la comisión congelada

**Severidad:** CRÍTICO
**Área:** `domain/sales.py`
**Confianza:** alta (reproducido)

**Evidencia**

- `create_sale` guarda en `sales.commission` la comisión **total** de la venta
  (`backend/cuadra/domain/sales.py:313-343`), no la tarifa unitaria ni el
  porcentaje.
- `update_sale_quantity` construye el snapshot así:

  ```python
  snapshot = {
      "price": float(sale["amount"]) / max(1, int(sale["quantity"] or 1)),
      "currency": sale["currency"],
      "commission": sale["commission"],  # <-- total, no tarifa
      "commission_type": sale["commission_type"],
      "commission_currency": sale["commission_currency"],
  }
  earned, payout, total, ccurrency, ctype = calculate_commission(
      snapshot, new_quantity, sale["currency"]
  )
  ```

  (`backend/cuadra/domain/sales.py:478-487`).
- `calculate_commission` interpreta `rate` como importe **por unidad** para
  `FIXED` (`:191`) y como porcentaje para `PERCENT` (`:188`).
- Las pruebas `test_sales_finance.py:201-235` solo cambian de 1 a 2 unidades.
  Con cantidad base 1, el total y la tarifa coinciden, así que el defecto no se
  ve. No hay prueba de 2→3 ni de `PERCENT` con cantidad base > 1.

**Reproducción**

Producto `FIXED` de 10 USD/unidad:

```text
product 1: qty 2->3; amount 200.0->300.0 (expected 300.0); commission_total 20.0->60.0
  ledger total=300.0 earned=60.0 payout=240.0
```

Producto `PERCENT` al 10 % con precio 200 USD:

```text
product 3: qty 1->2; amount 200.0->400.0 (expected 400.0); commission_total 20.0->80.0
  ledger total=400.0 earned=80.0 payout=320.0
```

La comisión esperada era 30.0 y 40.0; el ledger registra 60.0 y 80.0.

**Impacto**

- El operador cobra una comisión que no corresponde y el `supplier_payout` queda
  mal calculado.
- Rompe la promesa de «snapshot congelado»: el cambio de cantidad usa un total
  como si fuera una tarifa.
- Afecta al flujo v1 porque `ai/turn/sales_flow.py:676-678` llama a
  `sales.update_sale_quantity` cuando el cliente corrige la cantidad.

**Recomendación**

1. Persistir la tarifa original (`commission_rate`) en `sales` o leerla de
   `commission_ledger.commission_rate`; no derivarla del total.
2. Añadir pruebas de 2→3 para `FIXED` y de 1→2 para `PERCENT`, verificando
   `sales.commission`, `ledger.commission_earned` y `supplier_payout`.
3. Verificar que una venta de cantidad 2 creada y luego editada conserva el
   importe unitario exacto.

**Evidencia cruda:** `evidencia/repro_dom_01.txt`.

---

## ALTO

### DOM-02 — El stock acepta negativos y valores por debajo de lo reservado

**Severidad:** ALTO
**Área:** `domain/catalog.py`, `api/models.py`
**Confianza:** alta (reproducido)

**Evidencia**

- `ProductIn.stock` y `ProductPatch.stock` no tienen `ge=0`
  (`backend/cuadra/api/models.py:67,85`).
- `_validate_product_fields` hace `fields["stock"] = int(data["stock"])` sin
  validar rango (`backend/cuadra/domain/catalog.py:1021-1022`).
- `update_product` escribe el campo directamente y no compara con
  `stock_reserved` (`backend/cuadra/domain/catalog.py:1084-1098`).
- `available_units` recorta a 0 (`backend/cuadra/domain/catalog.py:1477-1482`),
  lo que oculta la inconsistencia en el panel.

**Reproducción**

```text
stock set to -1 -> -1 available 0
stock set to 0 -> 0 available 0

before stock 5 reserved 2
after stock 0 reserved 2 available 0
deliver rejected: Invalid physical stock is below the reserved quantity
```

**Impacto**

- Un operador puede dejar stock negativo o por debajo de lo ya reservado.
- La venta existente falla al entregar (`sales.deliver`) y el producto queda
  bloqueado para nuevas ventas sin explicación visible.
- El panel muestra `available 0` y no distingue «no hay stock» de «hay reservas
  por encima del stock físico».

**Recomendación**

- `stock: int = Field(ge=0)` en Pydantic y validación equivalente en el dominio.
- En `update_product`, exigir `stock >= stock_reserved` salvo una operación
  explícita de ajuste con motivo y auditoría.
- Pruebas de stock negativo, stock menor que reservado y mensaje de error claro.

**Evidencia cruda:** `evidencia/repro_dom_02.txt`.

### AG2-01 — Sin fallback determinista ni handoff cuando falla el compositor

**Severidad:** ALTO
**Área:** `agent/runtime.py`, `agent/adapters.py`, `agent/model_gateway.py`
**Confianza:** alta

**Evidencia**

- `runtime.handle_turn` ejecuta `reply = await compose(...)` sin `try/except`
  (`backend/cuadra/agent/runtime.py:286`).
- `adapters.build_compose` reintenta una vez; si la segunda respuesta sigue
  violando guardrails, lanza `GuardrailViolation` (`backend/cuadra/agent/adapters.py:335-380`).
- `model_gateway.complete` lanza `GatewayUnavailable` o
  `GatewayDeadlineExceeded` si todos los modelos fallan
  (`backend/cuadra/agent/model_gateway.py:143-215`).
- El puente v2 no captura esos errores (`backend/cuadra/agent/inbound.py:61-94`);
  `handlers.process_turn` libera el turno y relanza
  (`backend/cuadra/ai/handlers.py:417-424`). La cola reintenta hasta 3 veces y
  marca el job `FAILED`; el turno queda `OPEN`.
- El diseño v2 dice: «Si el LLM falla, el BT elige un movimiento seguro y el
  compositor usa plantilla» (`cuadra_doc/18_ESCALADO_CUADRA/V2_AGENTE_VENTAS.md:406`).
  El runtime actual no implementa esa plantilla ni la alerta al operador.
- La prueba `test_v2_adapters.py:382` verifica que **no** se encola nada cuando
  falla el compositor; no verifica que el cliente reciba una respuesta segura.

**Impacto**

- Un corte del modelo, un timeout o dos violaciones de guardrail dejan al
  cliente sin respuesta.
- El operador no recibe una escalación ni una alerta; el turno queda abierto y
  solo se recupera al reiniciar (`recover_open`) o por intervención manual.
- Contradice el contrato de degradación que el resto del proyecto sí implementa
  en v1.

**Recomendación**

1. Definir respuestas deterministas por movimiento (`ASK_DATA`, `HANDOFF`,
   `RESPECT_REJECTION`, `DISCOVER_NEED`) con plantillas existentes.
2. En fallo del compositor, crear una escalación/handoff visible o marcar el
   turno `FAILED` con motivo y alerta; nunca dejarlo `OPEN` en silencio.
3. Probar caída total del gateway, deadline y doble `GuardrailViolation`.

### AG2-02 — `RateLimited` se trata como fallo normal y el mensaje termina `FAILED`

**Severidad:** ALTO
**Área:** `agent/worker.py`, `agent/outbox.py`
**Confianza:** alta (reproducido)

**Evidencia**

- `deliver_next` captura **cualquier** `Exception` y llama a
  `outbox.mark_failed` (`backend/cuadra/agent/worker.py:31-49`).
- `outbox.mark_failed` incrementa `attempts` y marca `FAILED` al llegar a
  `max_attempts` (3 por defecto) (`backend/cuadra/agent/outbox.py:150-182`).
- `telegram_user._guard_account` lanza `RateLimited` cuando hay cooldown
  (`backend/cuadra/channels/telegram_user.py:545-560`).
- La cola v1 sí distingue `RateLimited`, respeta `retry_after` y no consume
  intentos normales (`backend/cuadra/ai/queue.py:291-360`). El worker v2 no.
- Reproducción: un `RateLimited(3600)` produce `PENDING` a los 5 s, `PENDING` a
  los 10 s y `FAILED` a los 35 s, aunque Telegram pidió esperar una hora.

**Impacto**

- Durante un FloodWait, los mensajes al cliente se marcan `FAILED` y no se
  reenvían.
- El cliente se queda sin respuesta; no hay alerta ni reintento manual.
- Es exactamente el tipo de fallo que la cola v1 ya había corregido.

**Recomendación**

- Detectar `RateLimited` antes del `except` genérico; usar `retry_at`/`retry_after`
  para dejar el mensaje `PENDING` sin consumir `attempts`, con un tope de hits
  como la cola v1.
- Añadir prueba con `RateLimited` largo y verificar que no pasa a `FAILED`.
- Exponer los `FAILED` en el panel de operación (ver `AG2-07`).

**Evidencia cruda:** `evidencia/repro_ag2_02.txt`.

### CHN-01 — El outbox v2 omite token bucket y piso por chat

**Severidad:** ALTO
**Área:** `agent/worker.py`, `channels/telegram_user.py`, `channels/rate_limit.py`
**Confianza:** alta

**Evidencia**

- El worker v2 llama directamente a `adapter.send_text`
  (`backend/cuadra/agent/worker.py:96-118`).
- `telegram_user.send_text` solo comprueba el cooldown de cuenta
  (`_guard_account`, `telegram_user.py:545-560`) y registra la acción
  (`rate_limit.mark_action`, `:637`). No consume token bucket ni respeta el piso
  por chat.
- El pacing real vive en `handlers._pace_send` (`backend/cuadra/ai/handlers.py:601-632`),
  que solo usan los handlers v1. La configuración `USERBOT_TOKEN_BUCKET_*`,
  `USERBOT_MAX_MSG_PER_*` y `PER_CHAT_MIN_GAP_S` no se aplica en v2
  (`backend/cuadra/channels/rate_limit.py:232-285`).
- `deliver_due` puede drenar hasta 20 mensajes por iteración
  (`backend/cuadra/agent/worker.py:55-69`) con un bucle de 1 s.

**Impacto**

- Una ráfaga de respuestas v2 puede superar el burst de 4, el máximo de 20/min
  y el piso de 1 s entre mensajes al mismo chat.
- Aumenta el riesgo de FloodWait, PeerFlood y bloqueo de la cuenta del operador.
- La protección anti-ban que el proyecto documenta no cubre el motor nuevo.

**Recomendación**

- Mover el pacing al adaptador de canal (un único punto para v1 y v2) o hacer
  que el worker v2 use `_pace_send`/`rate_limit` antes de enviar.
- Probar con reloj falso: ráfaga de 4, quinto mensaje diferido, dos mensajes
  seguidos al mismo chat y FloodWait posterior.

### AG2-03 — El ledger v2 guarda texto de mensajes sin retención

**Severidad:** ALTO
**Área:** `agent/runtime.py`, `scheduler/maintenance.py`
**Confianza:** alta

**Evidencia**

- El runtime v2 escribe el texto completo del cliente en
  `message_inbound` (`backend/cuadra/agent/runtime.py:118-122`) y la respuesta
  completa en `message_outbound` (`:300-307`).
- `conversation_events` no tiene purga: la revisión de
  `scheduler/maintenance.py:136-185` solo borra `messages` y desvincula
  referencias; no hay `DELETE FROM conversation_events` en el código.
- La retención documentada de mensajes es configurable (180 días por defecto) y
  el panel de clientes la expone; el ledger v2 la ignora.
- El texto inbound puede contener nombre, dirección y teléfono, que también se
  guardan en `facts_updated` y `conversation_state`.

**Impacto**

- El contenido crudo de las conversaciones sobrevive indefinidamente en
  `conversation_events` y en cualquier backup de la base.
- La promesa de retención y el borrado de mensajes quedan incompletos para v2.
- Aumenta el riesgo de privacidad y el tamaño de la base.

**Recomendación**

- Aplicar la misma retención a `conversation_events`: borrar o anonimizar
  `payload_json.text` y los hechos que no sean necesarios para auditoría.
- Alternativa: guardar en el ledger solo referencias a `messages` y hashes,
  no el texto.
- Añadir prueba de purga que cubra `messages`, `conversation_events` y
  `conversation_state`.

### INF-01 — PIN de 4 dígitos sin rate limit, en `localStorage` y con default `0000`

**Severidad:** ALTO (en despliegue LAN)
**Área:** `api/auth.py`, `dashboard/src/lib/pin.ts`, `config.py`, `start_cuadra.ps1`
**Confianza:** alta (por lectura)

**Evidencia**

- `require_pin` compara el header `X-PIN` con `secrets.compare_digest`, pero no
  cuenta intentos, no bloquea y no añade retardo
  (`backend/cuadra/api/auth.py:10-16`).
- El PIN por defecto es `0000` (`backend/cuadra/config.py:54`); el script lo
  rechaza si el bind no es loopback (`start_cuadra.ps1:57-60`), pero el servicio
  arrancado directamente no tiene esa protección.
- El dashboard guarda el PIN en `localStorage` (`dashboard/src/lib/pin.ts:1-13`),
  accesible a cualquier XSS o malware local.
- No hay bloqueo tras N fallos ni un token de sesión; el PIN viaja en cada
  request.
- `/docs` y `/openapi.json` no están bajo `require_pin` (ver `INF-07`).

**Impacto**

- En LAN, un atacante puede probar 10.000 combinaciones sin freno y obtener
  control del bot, PII y acciones financieras.
- El default `0000` sigue siendo válido si el arranque no pasa por el script.

**Recomendación**

- Añadir rate limit por IP/ventana y bloqueo temporal tras fallos.
- PIN de al menos 6-8 dígitos o un token de sesión HttpOnly; guardar el PIN en
  `sessionStorage` y no en `localStorage`.
- Fallar el arranque si el bind no es loopback y el PIN es débil, aunque se
  invoque uvicorn directamente.

---

## MEDIO

### AG2-04 — Proyección obsoleta o truncada a 1.000 eventos

**Severidad:** MEDIO
**Área:** `agent/state.py`, `agent/events.py`, `agent/runtime.py`
**Confianza:** alta

**Evidencia**

- `events.list_events` tiene `limit=1000` por defecto
  (`backend/cuadra/agent/events.py:50-64`).
- `state.project` llama a `list_events` sin límite explícito
  (`backend/cuadra/agent/state.py:93-112`), así que el fold solo ve los últimos
  1.000 eventos.
- `conversation_state` no guarda `last_event_id` (migración `027`); `get_state`
  devuelve la proyección sin comprobar que esté al día
  (`backend/cuadra/agent/state.py:127-142`).
- `runtime._projected_context` prefiere la proyección existente antes que volver
  a plegar el ledger (`backend/cuadra/agent/runtime.py:65-73`).

**Impacto**

- Después de ~300 turnos, la proyección puede perder la oferta pendiente, los
  hechos o el deal; el policy pedirá datos ya dados o propondrá otra vez.
- Un crash entre el `append_event` y `state.project` deja una proyección
  obsoleta que el siguiente turno usa como verdad.
- El ledger deja de ser reproducible de forma fiable a largo plazo.

**Recomendación**

- Añadir `last_event_id` a `conversation_state` y verificar contra el máximo de
  `conversation_events`.
- Proyectar dentro de la misma transacción del turno o al detectar un id mayor.
- Eliminar el límite para la proyección (o paginar en un fold completo) y probar
  con >1.000 eventos y con un crash simulado.

### AG2-05 — `abusive` y `SMALL_TALK` nunca se producen desde el NLU real

**Severidad:** MEDIO
**Área:** `agent/adapters.py`, `agent/behavior.py`
**Confianza:** alta

**Evidencia**

- `_INTENT_MAP` solo traduce siete intenciones v1; no hay `SMALL_TALK`
  (`backend/cuadra/agent/adapters.py:30-52`).
- `map_intent` nunca asigna `abusive=True`; el campo queda en su default
  (`backend/cuadra/agent/adapters.py:107-130`, `contracts.py:63`).
- `behavior.select_move` tiene ramas para `understanding.abusive` y
  `Intent.SMALL_TALK` (`backend/cuadra/agent/behavior.py:23-24,83-84`), pero no
  se alcanzan con el NLU real.
- El rechazo sí se detecta por regex (`_REJECTION`), pero el abuso no tiene
  detector equivalente.

**Impacto**

- Un insulto o mensaje abusivo no se deriva a handoff; el compositor puede
  responder como si fuera una consulta normal.
- Los saludos y charla caen en `DISCOVER_NEED`, no en la rama de small talk.
- La seguridad de persona depende del prompt, no de la política.

**Recomendación**

- Añadir un detector determinista de abuso (lista de términos/patrones) o una
  etiqueta NLU explícita; mapear saludos a `SMALL_TALK`.
- Probar `build_understand`/`map_intent` con abuso y saludo, no solo
  `Understanding` construido a mano.

### AG2-06 — La escalación v2 no marca `WAITING_TCP` ni resuelve el ledger

**Severidad:** MEDIO
**Área:** `agent/actions.py`, `agent/inbound.py`, `ai/handlers.py`, `domain/conversation_panel.py`
**Confianza:** alta

**Evidencia**

- `actions.escalate_question` crea la escalación, el deal y eventos, pero no
  llama a `conversations.set_status`
  (`backend/cuadra/agent/actions.py:39-115`).
- `agent_inbound._queue_followups` solo encola `send_escalation`
  (`backend/cuadra/agent/inbound.py:37-59`).
- `send_escalation` no cambia el estado de la conversación
  (`backend/cuadra/ai/handlers.py:731-820`).
- El flujo v1 sí lo hace (`backend/cuadra/ai/handlers.py:386-395`).
- `handoff_resolved` y `conversation_closed` están en `EVENT_TYPES`
  (`backend/cuadra/agent/events.py:10-23`), pero no se escriben en
  `tcp_process` ni en `conversation_panel.close` (`handlers.py:1342+`,
  `conversation_panel.py:574-614`).

**Impacto**

- El contador `waiting_tcp` del dashboard no refleja las escalaciones v2.
- La conversación v2 queda en `HANDOFF` aunque el TCP ya respondió.
- El ledger no es la fuente de verdad que el diseño v2 promete.

**Recomendación**

- Al crear la escalación, marcar `WAITING_TCP`; al resolverla, volver a `ACTIVE`
  y anexar `handoff_resolved`.
- Anexar `conversation_closed` al cerrar y probar ambos caminos con v2.

### AG2-07 — Outbox, alertas, decisiones y coste no tienen API ni panel

**Severidad:** MEDIO
**Área:** `agent/outbox.py`, migraciones v2, dashboard
**Confianza:** alta

**Evidencia**

- No hay ninguna ruta `/api` ni componente que lea `outbox`; la única referencia
  en el dashboard es inexistente (`rg outbox dashboard/src` sin coincidencias).
- `outbox.list_outbox` existe (`backend/cuadra/agent/outbox.py:35-47`), pero no
  se expone.
- La tabla `alerts` no tiene escrituras ni lectura fuera de la migración `027`.
- `turn_decisions` no se inserta (`rg` solo la crea la migración).
- `llm_usage` no se inserta; `model_gateway` solo registra `llm_attempts`
  (`backend/cuadra/agent/model_gateway.py:125`).
- El diseño v2 pide panel de Operación, alertas, coste y evaluación
  (`cuadra_doc/18_ESCALADO_CUADRA/V2_AGENTE_VENTAS.md:865-873`).

**Impacto**

- Un mensaje `FAILED` del outbox es invisible para el operador y no se puede
  reintentar desde el panel.
- No hay alerta de FloodWait, modelo caído, outbox atascado ni presupuesto.
- El coste por conversación/modelo que promete el diseño no se puede calcular.

**Recomendación**

- Endpoints mínimos: listar/reintentar/cancelar outbox, listar/ack/resolver
  alertas, resumen de uso por día/modelo.
- Escribir `turn_decisions` y `llm_usage` en el gateway/runtime o retirar las
  tablas y promesas si no se van a usar.
- Panel de Operación con los tres bloques (entrega, alertas, coste).

### AG2-08 — Cerrar una conversación no cancela outbox ni `send_message`

**Severidad:** MEDIO
**Área:** `domain/conversation_panel.py`, `ai/handlers.py`, `agent/worker.py`
**Confianza:** alta

**Evidencia**

- `conversation_panel.close` solo borra `process_turn` PENDING y cancela turns
  OPEN (`backend/cuadra/domain/conversation_panel.py:574-614`).
- No marca `outbox` como `CANCELLED` ni borra `send_message`.
- `handlers.send_message` no comprueba si la conversación está `CLOSED`
  (`backend/cuadra/ai/handlers.py:635-728`).
- `worker.telegram_sender` tampoco comprueba el estado
  (`backend/cuadra/agent/worker.py:96-118`).

**Impacto**

- El cliente puede recibir una respuesta después de que el operador cerró la
  conversación, incluso si el cierre era para tomar el control.
- Un outbox pendiente puede reactivar una conversación cerrada desde el punto de
  vista del cliente.

**Recomendación**

- Al cerrar, cancelar outbox pendiente y `send_message` de la conversación.
- Revalidar el estado dentro de `telegram_sender`/`send_message` antes de enviar.
- Prueba de integración: cerrar con outbox PENDING y verificar que no se envía.

### DOM-03 — Reservas huérfanas de ventas abandonadas

**Severidad:** MEDIO (decisión de política)
**Área:** `domain/conversations.py`, `domain/sales.py`, scheduler
**Confianza:** media (ausencia de mecanismo)

**Evidencia**

- `close_idle` cierra conversaciones por inactividad, pero no toca ventas
  (`backend/cuadra/domain/conversations.py:143-178`).
- `sales.cancel` solo se invoca desde el endpoint del operador o desde el flujo
  de rechazo; no hay job de expiración.
- `followup_candidates` solo mira `CONFIRMED` y `NEEDS_OPERATOR`
  (`backend/cuadra/domain/sales.py:1056-1082`), no `PENDING_APPROVAL` ni
  `PENDING_DISPATCH`.

**Impacto**

- Una venta `PENDING_APPROVAL`/`PENDING_DISPATCH` puede reservar stock
  indefinidamente si el operador no la ve.
- El dashboard muestra el stock disponible reducido sin una señal clara de por
  qué.

**Recomendación**

- Definir una política: cancelar tras N horas/días, marcar para revisión o
  exponer una alerta de «venta estancada con reserva».
- Si se decide no expirar, documentarlo en el runbook y mostrar la antigüedad en
  el panel.

### INF-02 — Migraciones no transaccionales y no idempotentes

**Severidad:** MEDIO
**Área:** `backend/cuadra/db.py`
**Confianza:** alta

**Evidencia**

- `apply_migrations` hace `executescript` y luego inserta en `schema_migrations`
  (`backend/cuadra/db.py:21-40`). `executescript` confirma implícitamente.
- Si una migración falla a mitad, el esquema parcial queda en disco y no se
  registra la versión.
- Muchas migraciones usan `CREATE TABLE`/`ALTER TABLE` sin `IF NOT EXISTS`; un
  reintento choca con el objeto parcial.

**Impacto**

- Una actualización fallida puede dejar la base en un estado intermedio que no
  arranca ni se puede reintentar sin intervención manual.
- El backup automático no existe en el arranque (solo en `seed_v2 --reset`).

**Recomendación**

- Envolver cada migración en una transacción explícita (o usar una tabla de
  control y scripts idempotentes).
- Hacer backup previo antes de aplicar migraciones.
- Probar una migración que falla a mitad y su reintento.

### INF-03 — `quick_check` falla, se registra y el core sigue

**Severidad:** MEDIO
**Área:** `backend/cuadra/main.py`, `db.py`
**Confianza:** alta

**Evidencia**

- `db.integrity_ok` ejecuta `PRAGMA quick_check` (`backend/cuadra/db.py:43-47`).
- `main.lifespan` registra `log.critical` pero no detiene el arranque ni entra en
  modo solo lectura (`backend/cuadra/main.py:104-108`).

**Impacto**

- El core puede seguir escribiendo sobre una base corrupta, empeorar el daño y
  servir datos inconsistentes.
- El operador ve el log, pero el panel sigue disponible.

**Recomendación**

- Detener el arranque o forzar modo solo lectura con un mensaje claro y un
  enlace al runbook; no ejecutar migraciones sobre una base corrupta.

### INF-04 — API keys de proveedores en claro en SQLite

**Severidad:** MEDIO
**Área:** `ai/llm_catalog.py`, `ai/llm_profiles.py`
**Confianza:** alta

**Evidencia**

- `create_provider` guarda `api_key` en la columna de `llm_providers`
  (`backend/cuadra/ai/llm_catalog.py:397-413`).
- `save_remote_config` guarda la key remota en `settings`
  (`backend/cuadra/ai/llm_profiles.py:75-94`).
- La API no devuelve la key (`routes_llm._public_provider` solo expone
  `api_key_set`), pero la base y sus backups sí la contienen.
- El diseño v2 dice que la key se guarda «como referencia, nunca en claro ni en
  git» (`cuadra_doc/18_ESCALADO_CUADRA/V2_AGENTE_VENTAS.md:411-414,433-435`).

**Impacto**

- Quien copie `cuadra.db` o un backup obtiene las claves de los proveedores.
- La promesa de write-only de la UI no protege el almacenamiento.

**Recomendación**

- Usar el gestor de secretos del sistema (DPAPI/Windows Credential Manager) o
  cifrar con una clave derivada de un secreto fuera de la base.
- Si se mantiene SQLite, documentar el riesgo y excluir la base de backups sin
  cifrar; añadir una prueba de que la API nunca serializa la key.

### DOC-01 — Arquitectura y modelo de datos no cubren v2 ni las migraciones actuales

**Severidad:** MEDIO
**Área:** documentación
**Confianza:** alta

**Evidencia**

- `cuadra_doc/02_modelo_datos.md:4` declara «implementado (migraciones 001–024)».
- `cuadra_doc/02_modelo_datos.md:63` enumera 24 migraciones y termina en
  `024_multi_categoría`; el repositorio tiene 29 y las tablas v2 no aparecen.
- `cuadra_doc/01_arquitectura.md` describe el núcleo v1/L3; no hay una sección
  de runtime v2, ledger, `conversation_state`, `outbox` o engine switch.
- `README.md:271-286` enumera fases hasta L3.7 y el P0 de la auditoría anterior;
  no menciona `v2`, `AGENT_ENGINE`, el outbox ni el estado de cutover.
- `README.md:161` sigue diciendo «024 = multi-categoría».

**Impacto**

- Un operador o desarrollador nuevo construye un modelo mental incompleto.
- El estado «diseño v2» y «código v2» se mezcla; no queda claro qué falta para
  producción.
- La auditoría y el runbook se apoyan en documentos que ya no describen la base.

**Recomendación**

- Actualizar `02_modelo_datos` a `001–029` y añadir las tablas v2 (o enlazar una
  sección v2 canónica).
- Añadir una sección v2 en `01_arquitectura` con engine, ledger, outbox, deals y
  límites conocidos.
- Añadir al README un estado explícito de `v2` (experimental/rollback) y enlazar
  esta auditoría.

### TST-01 — Sin CI, lint, tipos de Python, cobertura ni dependencias fijadas

**Severidad:** MEDIO
**Área:** calidad
**Confianza:** alta

**Evidencia**

- No hay `.github/`, ni workflow, ni `pyproject.toml`, `ruff`, `mypy`, `pytest`
  o `coverage` instalados.
- `check_all.ps1` es el único gate y es local; ejecuta tests, `tsc` y build.
- `backend/requirements.txt` no fija versiones (excepto `av<19`); no hay lock.
- `README.md` documenta `check_all.ps1`, pero nada impide un merge sin ejecutarlo.
- La suite no mide cobertura; las rutas de `DOM-01`, `AG2-02` y `CHN-01` no
  tienen prueba.

**Impacto**

- Regresiones como las de esta auditoría pueden entrar sin que el gate las vea.
- Una instalación nueva puede traer versiones incompatibles de FastAPI,
  Telethon o Pillow.
- No hay una señal objetiva de cobertura para priorizar pruebas.

**Recomendación**

- Añadir un workflow local/CI que ejecute `check_all.ps1` y falle el merge.
- Fijar dependencias (lock o `requirements` con versiones) y añadir `ruff` +
  `mypy` (o `pyright`) y cobertura mínima.
- Publicar el reporte de cobertura junto con el de tests.

### TST-02 — Faltan regresiones para las rutas críticas encontradas

**Severidad:** MEDIO
**Área:** pruebas
**Confianza:** alta

**Evidencia**

- Comisión: `test_sales_finance.py:201-235` solo prueba cantidad base 1.
- Outbox v2: `test_v2_worker.py` cubre fallo genérico, no `RateLimited`.
- Pacing v2: no hay prueba de token bucket/piso por chat en el worker.
- Stock: no hay prueba de `stock < 0` ni `stock < stock_reserved`.
- Proyección: no hay prueba de >1.000 eventos ni de proyección obsoleta.
- Cierre: no hay prueba de outbox/`send_message` pendiente al cerrar.
- Escalación v2: no hay prueba de `WAITING_TCP` ni de `handoff_resolved`.

**Impacto**

- Los defectos encontrados no están protegidos; un arreglo puede volver a
  romperse sin señal.
- La suite da una falsa sensación de cobertura en los caminos nuevos.

**Recomendación**

- Añadir una prueba por hallazgo antes de corregirlo (TDD de regresión).
- Incluir pruebas de integración v2 con base temporal, sin Telegram real.
- Ver `06_BACKLOG_Y_CRITERIOS.md` para la lista mínima.

---

## BAJO

### AG1-01 — `send_message` duplicado y hotspots de 669/508 líneas

**Severidad:** BAJO
**Área:** `ai/handlers.py`, `ai/orchestrator.py`, `ai/turn/policy.py`
**Confianza:** alta

**Evidencia**

- `send_message` está definido dos veces:
  `backend/cuadra/ai/handlers.py:90` y `:635`. La primera definición queda
  sombreada y es código muerto.
- `run_turn` tiene 669 líneas (`orchestrator.py:547`) y `_decide` 508
  (`turn/policy.py:362`).
- La primera versión de `send_message` no tiene tracing; la segunda sí. Un
  cambio en la copia equivocada no tendrá efecto.

**Impacto**

- Mantenimiento confuso y riesgo de corregir la función muerta.
- Funciones enormes dificultan pruebas y aumentan el CRAP.

**Recomendación**

- Eliminar la primera definición y añadir una prueba que importe
  `handlers.send_message` y verifique el comportamiento esperado.
- Extraer `run_turn` y `_decide` por etapas (NLU, tools, venta, composición,
  telemetría) sin cambiar comportamiento; medir con cobertura.

### AG2-09 — `Mode.POST_SALE` es inalcanzable tras cerrar una venta

**Severidad:** BAJO
**Área:** `agent/policy.py`, `agent/runtime.py`
**Confianza:** alta

**Evidencia**

- `policy.next_mode` mapea `CONFIRM_SALE` a `Mode.CLOSING`
  (`backend/cuadra/agent/policy.py:9-21`); `Mode.POST_SALE` existe en
  `contracts.py` pero ninguna transición lo produce.
- `runtime` fija `state_payload["mode"]` con `decision.mode_after`
  (`backend/cuadra/agent/runtime.py:287-299`), así que tras vender la conversación
  queda en `CLOSING`.

**Impacto**

- El dashboard y las métricas no pueden distinguir «cerrando» de «posventa».
- El estado no refleja el resultado comercial aunque el deal esté `WON`.

**Recomendación**

- Al crear la venta, mover el modo a `POST_SALE` y la etapa a `POST_SALE`;
  definir la transición y probarla.

### AG2-10 — Entrega al-menos-una-vez: duplicado si cae entre envío y `mark_sent`

**Severidad:** BAJO
**Área:** `agent/outbox.py`, `agent/worker.py`
**Confianza:** media (por diseño)

**Evidencia**

- `claim_next` mueve a `SENDING` y recupera `SENDING` vencido a `PENDING`
  (`backend/cuadra/agent/outbox.py:103-130`).
- `deliver_next` envía y luego `mark_sent`; si el proceso cae después de enviar
  y antes de marcar, el mensaje se reenvía al recuperar el `SENDING` viejo.
- No hay idempotencia de proveedor ni comprobación de `provider_message_id`.

**Impacto**

- Un crash en la ventana puede duplicar una respuesta al cliente.
- Es una garantía «al menos una vez», no «exactamente una vez».

**Recomendación**

- Aceptar y documentar la semántica, o persistir un intento antes del envío y
  reconciliar con el historial del canal; probar con un crash simulado.

### CHN-02 — `stop_cuadra.ps1` mata todos los `llama-server`; rutas fijas

**Severidad:** BAJO
**Área:** scripts PowerShell
**Confianza:** alta

**Evidencia**

- `stop_cuadra.ps1` ejecuta `Stop-ByName -Name "llama-server"` y mata todos los
  procesos con ese nombre, no solo el gestionado por Cuadra
  (`stop_cuadra.ps1:63-65`).
- `start_cuadra.ps1` y `stop_cuadra.ps1` fijan `backend\data\cuadra.lock`
  (`start_cuadra.ps1:102`, `stop_cuadra.ps1:94`) e ignoran
  `CUADRA_DATA_DIR`.
- El health de arranque siempre consulta `127.0.0.1` (`start_cuadra.ps1:93`),
  aunque `-BindHost` sea otra interfaz.

**Impacto**

- Se puede matar un llama.cpp ajeno al proyecto.
- Un `CUADRA_DATA_DIR` personalizado deja el lock y las comprobaciones en otra
  ruta.
- Un bind no loopback puede reportar un falso negativo de arranque.

**Recomendación**

- Parar por PID/sesión gestionada, no por nombre.
- Resolver `CUADRA_DATA_DIR` y el host de bind igual que el core; probar ambos.

### DSH-01 — Un solo chunk JS de ~995 kB, sin code splitting

**Severidad:** BAJO
**Área:** dashboard
**Confianza:** alta (build)

**Evidencia**

- `npm run build` genera `assets/index-nUikK25Q.js` de 994.92 kB
  (286.89 kB gzip) y Vite avisa de chunk > 500 kB.
- No hay `manualChunks` ni `React.lazy`/imports dinámicos en `dashboard/src`.

**Impacto**

- La primera carga en un móvil por LAN es más lenta de lo necesario.
- El panel de operación crecerá y empeorará el problema.

**Recomendación**

- Separar vendors (`react`, `recharts`, `radix`) y cargar paneles por ruta con
  `lazy`; fijar un presupuesto de bundle en el build.

### DSH-02 — Reintentos de query para 400/404/409/422

**Severidad:** BAJO
**Área:** dashboard
**Confianza:** alta

**Evidencia**

- `dashboard/src/lib/query.ts` reintenta dos veces cualquier error que no sea
  401, incluidos 400, 404, 409 y 422.

**Impacto**

- Errores de validación se repiten y tardan más en mostrarse.
- Carga innecesaria en endpoints que ya respondieron con un error definitivo.

**Recomendación**

- Reintentar solo errores de red, 5xx y 408/429; no los 4xx de validación.

### DOC-02 — Afirmaciones puntuales ya obsoletas

**Severidad:** BAJO
**Área:** documentación
**Confianza:** alta

**Evidencia**

| Documento | Línea | Dice | Realidad |
|---|---:|---|---|
| `README.md` | 14 | `alt="735 tests"` | 811 pruebas |
| `README.md` | 248 | `grounding on` «no bloquea» | `orchestrator.py:1095-1152` reintenta y bloquea |
| `V2_AGENTE_VENTAS.md` | 780 | flag `AGENT_V2` | `CUADRA_AGENT_ENGINE` (`config.py:238-241`) |
| `V2_AGENTE_VENTAS.md` | 821 | `tcp_process` v2 | `handlers.tcp_process` no consulta el engine |
| `V2_AGENTE_VENTAS.md` | 428 | deadline 15–20 s | default 60 s (`config.py:236-237`) |
| `backend/.env.remote.example` | 5 | «el cliente no envía `x-opencode-session`» | `llm.py:141` sí lo envía |

**Impacto**

- Un operador puede desactivar/activar el grounding esperando otra cosa.
- El estado del cutover v2 se lee peor de lo que está.
- El ejemplo remoto induce a no usar un header que el cliente ya soporta.

**Recomendación**

- Corregir estas líneas en el mismo commit que actualice la documentación v2.
- Añadir una comprobación de documentación (enlaces, flags) al gate local.

### DOC-03 — La auditoría anterior está ignorada por Git

**Severidad:** BAJO
**Área:** documentación
**Confianza:** alta

**Evidencia**

- `.gitignore` contiene `cuadra_doc/audit/`.
- La auditoría de 2026-11-29 y su triage (`agent_feature_doc/17_TRIAGE_AUDITORIA.md`)
  no se pueden reproducir desde un clon limpio; solo queda el triage.
- Esta revisión crea `cuadra_doc/auditorias/` versionada.

**Impacto**

- Se pierde la evidencia original y la capacidad de comparar revisiones.
- Los IDs de la auditoría vieja no se pueden verificar en otro equipo.

**Recomendación**

- Mantener `auditorias/AAAA-MM-DD/` versionada; si se quiere separar evidencia
  cruda, usar un `evidencia/` acotado y sin PII, no ignorar toda la carpeta.
- Enlazar cada auditoría desde el README y desde el triage.

### INF-05 — Sin backup/restore automatizado de la base real

**Severidad:** BAJO
**Área:** operación
**Confianza:** alta

**Evidencia**

- `seed_v2.py --reset` crea backup antes de borrar (`scripts/seed_v2.py:83-...`),
  pero no hay job periódico de backup.
- `backend/data/` está ignorado por Git; la base, la sesión de Telethon y los
  logs viven solo en el equipo.
- El runbook recomienda retener backups 7 días, pero no hay automatización.

**Impacto**

- Un fallo de disco o un `quick_check` corrupto puede perder ventas, PII y
  sesión sin una copia reciente.

**Recomendación**

- Añadir un job diario de backup consistente (SQLite `.backup` o copia en
  caliente) con retención y verificación; documentar la restauración.
- Probar restore en una base temporal.

### INF-06 — ~10 GB de binarios ignorados, con copias duplicadas

**Severidad:** BAJO
**Área:** higiene del repositorio
**Confianza:** alta

**Evidencia**

- `backend/tools/` contiene dos juegos de binarios/DLL de llama.cpp y zips de
  ~423 MB + ~155 MB + ~20 MB.
- `backend/models/` contiene GGUF; ambos están ignorados por Git.
- El árbol completo (sin `.git`, `node_modules`, `.venv`) mide ~9,98 GB.

**Impacto**

- Consume disco y hace lentos los backups/antivirus.
- Es fácil ejecutar la versión equivocada de un binario o acumular zips.

**Recomendación**

- Elegir una sola copia de llama.cpp, borrar zips ya extraídos y documentar la
  instalación reproducible.
- Excluir `tools/` y `models/` de los backups de datos.

### INF-07 — `/docs` y `/openapi.json` quedan accesibles sin PIN

**Severidad:** BAJO
**Área:** API
**Confianza:** alta

**Evidencia**

- FastAPI registra `/docs` y `/openapi.json` fuera de los routers `/api`; no
  pasan por `require_pin`.
- La SPA catch-all no los tapa porque FastAPI los resuelve antes.

**Impacto**

- Cualquiera en la LAN puede enumerar endpoints, modelos y esquemas.
- No expone datos por sí solo, pero facilita el ataque al PIN.

**Recomendación**

- Deshabilitar docs en producción (`docs_url=None`, `redoc_url=None`) o
  protegerlas con la misma dependencia de PIN.

---

## Distribución por área

| Área | Hallazgos |
|---|---|
| Dominio/dinero (`B`) | `DOM-01`, `DOM-02`, `DOM-03` |
| v2 (`D`) | `AG2-01`–`AG2-10` |
| Canales (`E`) | `CHN-01`, `CHN-02` |
| Infra/API/seguridad (`A`) | `INF-01`–`INF-07` |
| Dashboard (`F`) | `DSH-01`, `DSH-02` |
| Documentación (`G`) | `DOC-01`–`DOC-03` |
| Pruebas/calidad (`H`) | `TST-01`, `TST-02` |
| v1/mantenibilidad (`C`) | `AG1-01` |
