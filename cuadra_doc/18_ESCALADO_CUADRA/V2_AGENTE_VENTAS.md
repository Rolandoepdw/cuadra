# Cuadra v2 — Agente de ventas multicanal

* **Autor:** Rolandoepdw
* **Estado:** En implementación — fase 0, rama `v2`; v1 congelada en `v1-stable`
* **Fecha:** 2026-12-01

--------------------------------------------------------------------------------

## Overview

Cuadra v2 es un agente de ventas para Telegram y, después de validar el core,
WhatsApp. Su trabajo es descubrir la necesidad del cliente, recomendar un
producto, manejar objeciones, cerrar el pedido, coordinar la entrega con el TCP y
hacer seguimiento. No es un chatbot de catálogo: es una capa de venta sobre el
dominio transaccional que ya existe.

La v2 es una **reescritura completa del runtime del agente** dentro del
repositorio actual. Se reemplazan la máquina de estados implícita, la política
repartida y la orquestación; se conserva el dominio transaccional —precios,
stock, ventas, comisiones, cancelaciones— con un contrato explícito. No se crea
un repositorio nuevo.

El modelo de lenguaje entiende, propone y redacta; no decide el dinero ni el
stock. Un solo modelo activo atiende todas las tareas, elegido de una **lista
ordenada y configurable** que incluye local y remoto desde el día 0. No hay
routing por tarea ni fallback silencioso: se reintenta la entrada actual con los
parámetros estándar del contrato y, si sigue fallando, se avanza a la siguiente;
si falla la última, el turno falla. El administrador puede fijar el modelo de
inicio; si ese modelo falla, se continúa según la prioridad.

El estado de la conversación y del deal se deriva de un ledger de eventos; el
statechart y el behavior tree son componentes puros de decisión, no escritores
de estado.

Telegram es el canal de v2.0. WhatsApp 1:1 se implementa en v2.x, después de
validar el core en Telegram; la arquitectura de canales queda preparada como
pieza aislada. La difusión a grupos de WhatsApp queda para una fase posterior.

### Decisión de alcance (2026-11-30)

- **Reescritura completa, no parche incremental:** se reescribe el runtime del
  agente, la política, el estado y la evaluación. El dominio transaccional se
  reutiliza con contrato y pruebas.
- **Telegram primero:** v2.0 valida ventas, escalaciones, TCP y operación en
  Telegram. WhatsApp 1:1 es v2.x; grupos, después.
- **Un solo modelo para todas las tareas:** lista ordenada editable con
  proveedor, modelo, API key y prioridad. El administrador puede fijar el modelo
  de inicio.
- **Sin fallback:** no hay modelo de respaldo por tarea ni plantilla que simule
  al modelo. Se reintenta y se avanza por la lista; si falla la última entrada,
  el turno falla y se alerta.
- **CI como identidad de fusión:** el CI normalizado es la clave para unir
  clientes entre canales. Pueden coexistir dos clientes hasta que se fusionen por
  CI o desde el dashboard; la fusión queda auditada.
- **Evaluación desde el día 0:** catálogo reutilizable de conversaciones,
  baseline, gates, rúbrica de calidad y corridas con modelo local y remoto.

## The Problem

El Cuadra actual funciona como un asistente transaccional: responde preguntas de
catálogo, pide datos y crea pedidos. No vende de forma consultiva. Los fallos
reales muestran cuatro problemas:

1. **No hay una autoridad única del estado.** `context_json`, `stage`, `turns`,
   `sales` y `escalations` escriben partes del mismo estado. No hay historial de
   transiciones ni replay. Un cambio de etapa no se puede explicar después.
2. **La política está repartida en regex y ramas.** Cada frase nueva exige un
   parche. El modelo entiende parte del mensaje, pero la política rellena los
   huecos con reglas. El resultado es frágil y difícil de evaluar.
3. **La venta no tiene estado de deal.** El estado vive en la conversación. Un
   cliente que cambia de Telegram a WhatsApp pierde el deal. No hay una unidad
   clara para producto, cantidad, objeciones y cierre.
4. **Faltan observabilidad, coste y cutover.** No se sabe qué proveedor
   respondió, por qué cambió el estado, cuánto costó un turno, ni cómo revertir
   v2 sin romper una venta abierta.

La propuesta es separar cuatro responsabilidades: ledger y fold para el estado,
statechart y behavior tree puros para decidir, dominio determinista para
ejecutar, y un gateway de modelos con presupuesto y trazas. WhatsApp se añade
como transporte con un adaptador aislado, no como lógica de negocio.

## Goals

- **Un solo escritor de estado:** ledger append-only de eventos tipados y fold
  puro; estado durable versionado; replay de cualquier turno.
- **Estado de deal:** un deal por cliente y producto, con etapa, cantidad,
  objeciones y estado de venta; la conversación apunta al deal activo y puede
  cambiar de canal sin perderlo.
- **Identidad por CI:** cada cliente tiene un CI normalizado y verificado; el CI
  es la clave de fusión entre canales. Pueden coexistir dos clientes hasta que se
  fusionen por CI o desde el dashboard, con auditoría y sin pérdida de ventas,
  conversaciones ni contactos.
- **Política no lineal:** statechart puro para modos y behavior tree puro de
  6–8 hojas para elegir el siguiente movimiento; ambos trazados en
  `turn_decision`.
- **Venta consultiva:** descubrimiento, recomendación, objeciones, cierre y
  seguimiento; una pregunta a la vez; sin presión deshonesta.
- **WhatsApp 1:1 (v2.x):** adaptador Baileys con línea exclusiva, outbox
  idempotente, dueño único de sesión, identidad
  `(channel, account_id, thread_id)` y runbook de pareo/relink/ban. Se implementa
  después de validar el core en Telegram; la interfaz de canal queda aislada.
- **Modelo único con lista ordenada:** un modelo activo para todas las tareas;
  lista configurable con proveedor, modelo, API key y prioridad, con local y
  remoto desde el día 0; el administrador puede fijar el modelo de inicio.
  Reintento con parámetros estándar y avance por prioridad; si falla la última
  entrada, el turno falla. Sin fallback silencioso ni cambio dentro de una
  generación.
- **Observabilidad operativa:** `trace_id` end-to-end, intentos de proveedor,
  transiciones, salud de canales, alertas accionables, edad de cola y captura de
  debug opt-in.
- **Cutover seguro:** flag por conversación/deal, canary, reconciliación de
  ventas/escalaciones abiertas, jobs con engine/lease y rollback probado.
- **Evaluación reutilizable:** catálogo amplio de conversaciones con fixtures
  sintéticos y aserciones de estado/DB; baseline por modelo; gates de regresión;
  métricas de herramientas end-to-end y rúbrica de calidad; manifiesto por
  corrida.
- **Documentación canónica:** arquitectura, runbook, ADR y evaluación; el resto
  queda fechado y archivado.

## Non-Goals

- Crear un repositorio nuevo. La reescritura del runtime ocurre dentro de este
  repositorio y reutiliza el dominio transaccional.
- Microservicios en v2.0.
- Modelo de decisión especializado (`d1-2B` u otro).
- Base de datos vectorial.
- Canales distintos de Telegram y WhatsApp.
- App móvil, ERP o facturación.
- Modelos distintos por tarea dentro del mismo despliegue.
- Fallback silencioso, modelo de respaldo por tarea o plantilla que simule al
  modelo.
- WhatsApp 1:1 antes de cerrar la validación del core en Telegram.
- Difusión a grupos de WhatsApp en v2.0.
- Prometer disponibilidad 24/7.
- Migrar a Postgres en v2.0.
- Vender productos sin stock o sin cobertura.
- Fusionar clientes por CI sin auditoría ni reconciliación de historial.

## Open Questions

- **Deals paralelos:** ¿un cliente puede tener dos deals activos a la vez
  (por ejemplo, mouse y teclado), o solo uno y el segundo queda en pausa?
- **Playbook comercial:** ¿qué objeciones son obligatorias y cuáles se
  responden con handoff? ¿Hay límites de descuento?
- **Lista de modelos:** ¿qué modelos exactos, en qué orden y con qué límites de
  coste? ¿El pin del administrador es por conversación, por cohorte o global?
- **CI:** ¿la fusión por CI es automática con auditoría o siempre requiere
  confirmación del operador? ¿Qué validación se exige antes de unir dos
  historiales?
- **WhatsApp:** ¿qué versión exacta de Baileys y cómo se gestiona la sesión en
  Windows y VPS? ¿Qué pasa si el número se banea? ¿Qué criterio cierra la
  validación de Telegram antes de encender WhatsApp?
- **Postgres:** ¿qué trigger concreto de los propuestos se considera el
  definitivo para migrar?
- **Evaluación:** ¿quién aprueba el baseline y la rúbrica de calidad? ¿Qué
  umbral de regresión bloquea un release?

## Critical User Journeys

### CUJ 1: Venta completa por Telegram

* **Given:** un cliente escribe por Telegram, hay catálogo y stock, y el modelo
  activo de la lista está disponible.
* **When:** pide un producto, recibe precio, da zona/dirección/teléfono,
  confirma el pedido.
* **Then:** se crea la venta, se registra el deal, se despacha al TCP y el
  cliente recibe el código de pedido. Cada paso queda en el ledger y en
  `turn_decision`.

### CUJ 2: Rechazo después de pedir datos

* **Given:** el bot está capturando datos de una venta.
* **When:** el cliente dice “no lo quiero” o “ya no me interesa”.
* **Then:** el bot deja de pedir datos, no crea venta, limpia producto/cantidad,
  registra el rechazo y responde una sola vez. El deal queda cerrado y el
  cliente puede empezar otro.

### CUJ 3: Respuesta del TCP a una escalación

* **Given:** hay una escalación PENDING de un producto y el TCP responde con un
  dato real.
* **When:** el mensaje del TCP se correlaciona con la escalación.
* **Then:** solo la conversación correlacionada recibe una respuesta natural
  compuesta desde pregunta + respuesta + resumen; la escalación se resuelve; no
  se reenvía texto crudo ni se duplica el aviso a otras conversaciones.

### CUJ 4: Caída total de modelos

* **Given:** todos los proveedores remotos fallan y no hay modelo local
  disponible.
* **When:** llega un turno nuevo y falla la última entrada de la lista.
* **Then:** el sistema marca `LLM_DEGRADED`, envía un mensaje de espera por
  conversación si la política lo permite, encola el turno, alerta por Telegram
  (WhatsApp en v2.x) y reanuda cuando vuelve una entrada de la lista. No inventa
  respuestas, no mueve dinero/stock ni cambia de personalidad.

### CUJ 5: WhatsApp 1:1 (v2.x)

* **Given:** el core de Telegram ya está validado, la línea exclusiva de WhatsApp
  está vinculada y el sidecar está conectado.
* **When:** un cliente escribe por WhatsApp.
* **Then:** el mensaje se normaliza, se mapea a `(channel, account_id,
  thread_id)`, se deduplica, entra al mismo pipeline y recibe respuesta por el
  mismo canal. Si el sidecar se cae, la cola retiene el inbound y el operador
  recibe alerta.

### CUJ 6: Fusión de dos clientes por CI

* **Given:** dos clientes con historiales separados aportan el mismo CI
  normalizado y verificado.
* **When:** el operador confirma la fusión desde el dashboard, o la política de
  CI la aprueba con auditoría.
* **Then:** conversaciones, ventas, escalaciones, contactos, etiquetas, notas y
  comisiones se mueven al cliente destino; no se borra historial; se registra el
  evento de fusión. Si hay una venta abierta en riesgo, la fusión se bloquea o se
  reconcilia antes de continuar.

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### Principio de autoridad

La v2 tiene **un solo escritor de estado**: el ledger de eventos. Todo lo demás
es lectura o decisión pura.

```text
canal → ingesta → evento → fold → estado del turno → decisión pura →
dominio → evento → fold → respuesta → outbox
```

- **Ledger:** `conversation_events`, append-only.
- **Fold:** función pura que proyecta el estado desde los eventos.
- **Estado durable:** `conversation_state` y `deals`, versionados.
- **Decisión:** statechart y behavior tree puros; no escriben.
- **Dominio:** única autoridad sobre precio, stock, venta, comisión y
  cancelación.
- **Modelo:** propone; la política valida; el dominio ejecuta.
- **Outbox:** única salida idempotente hacia canales.

### Diagrama de componentes

```text
┌──────────────────────────────┐       ┌──────────────────────────────┐
│ Telegram userbot (Telethon)  │       │ WhatsApp sidecar (Baileys)   │
│ 1 sesión, 1 cuenta           │       │ v2.x · 1 línea exclusiva      │
└──────────────┬───────────────┘       └──────────────┬───────────────┘
               │ inbound normalizado                  │
               └──────────────┬───────────────────────┘
                              ▼
                 ┌─────────────────────────┐
                 │ Ingesta + identidad     │
                 │ dedupe, media, canal    │
                 └────────────┬────────────┘
                              ▼
                 ┌─────────────────────────┐
                 │ Ledger de eventos       │
                 │ conversation_events     │
                 └────────────┬────────────┘
                              ▼
                 ┌─────────────────────────┐
                 │ Fold + estado durable   │
                 │ conversation_state/deal │
                 └────────────┬────────────┘
                              ▼
          ┌───────────────────┴───────────────────┐
          ▼                                       ▼
┌──────────────────────┐               ┌──────────────────────┐
│ Statechart puro      │               │ Behavior tree puro   │
│ modos y transiciones │               │ selección de move    │
└──────────┬───────────┘               └──────────┬───────────┘
           └───────────────────┬──────────────────┘
                               ▼
                 ┌─────────────────────────┐
                 │ Model gateway           │
                 │ lista ordenada + pin    │
                 │ presupuesto + deadline  │
                 └────────────┬────────────┘
                              ▼
                 ┌─────────────────────────┐
                 │ Dominio determinista    │
                 │ ventas/stock/escalación │
                 └────────────┬────────────┘
                              ▼
                 ┌─────────────────────────┐
                 │ Outbox + entrega        │
                 │ idempotencia + ack      │
                 └─────────────────────────┘
```

### Componentes y fronteras

#### Canales

- **Telegram:** adaptador actual, una sesión, un dueño. No se replica.
- **WhatsApp (v2.x):** sidecar Node/Baileys, una sesión, una línea. Expone un
  contrato HTTP/WebSocket interno: `send_text`, `send_image`, `send_audio`,
  `typing`, `status`, `health`. Se enciende después de validar Telegram; el core
  no conoce detalles de Baileys.
- **Puerto `Channel`:** amplía el contrato actual con inbound normalizado,
  media, ack y deduplicación. `send_*` sigue siendo la salida.
- **Identidad:** `(channel, account_id, thread_id)`; `identifier` sigue siendo
  el valor externo. Se añade `channel_threads` para no sobrecargar
  `customer_channels`.
- **Outbox:** una fila por mensaje saliente con `idempotency_key`, estado,
  intentos, `provider_message_id` y ack. El worker de entrega es el único que
  habla con el canal.

#### Ingesta

- Normaliza texto, audio, imagen y media.
- Deduplica por `(channel, account_id, thread_id, external_id)`.
- Resuelve o crea cliente y deal.
- Escribe `message_inbound` en el ledger y encola `process_turn`.
- Si el canal está caído, guarda el inbound y alerta; no responde.

#### Identidad y fusión por CI

- `customer_channels` mapea `(channel, account_id, thread_id)` al cliente. Un
  cliente puede tener Telegram y WhatsApp.
- `customer_contacts(kind='ci')` guarda el CI normalizado y verificado. El CI es
  la **clave de fusión**, no un campo libre más.
- Si dos clientes comparten CI, se crea una **candidata de fusión** y se muestra
  en el dashboard. No se fusionan solos por una heurística de nombre o teléfono.
- La fusión mueve conversaciones, ventas, escalaciones, contactos, etiquetas,
  notas y comisiones; deja un evento de auditoría con origen, destino, motivo y
  operador. No se borra historial.
- Hasta que se fusione, ambos clientes existen. Una venta abierta nunca se
  reasigna a ciegas: la fusión se bloquea o se reconcilia primero.

#### Estado: ledger, fold y deals

`conversation_events` es el registro inmutable:

| Campo | Tipo | Uso |
|---|---|---|
| `id` | integer | Orden |
| `conversation_id` | integer | Conversación |
| `deal_id` | integer/null | Deal activo |
| `type` | text | Tipo de evento |
| `payload_json` | text | Datos del evento |
| `actor` | text | customer/bot/tcp/operator/scheduler |
| `trace_id` | text | Correlación |
| `schema_version` | integer | Compatibilidad |
| `created_at` | timestamp | Orden temporal |

`conversation_state` es la proyección durable:

| Campo | Tipo | Uso |
|---|---|---|
| `conversation_id` | integer | PK |
| `deal_id` | integer/null | Foco |
| `mode` | text | Modo del statechart |
| `stage` | text | Etapa comercial |
| `focus_product_id` | integer/null | Producto en juego |
| `pending_offer_json` | text | Oferta pendiente |
| `facts_json` | text | Hechos del cliente |
| `state_version` | integer | Versión del fold |
| `updated_at` | timestamp | Última proyección |

`deals` es la unidad comercial:

| Campo | Tipo | Uso |
|---|---|---|
| `id` | integer | PK |
| `customer_id` | integer | Cliente |
| `product_id` | integer | Producto |
| `quantity` | integer | Cantidad |
| `stage` | text | Descubrimiento/cierre/… |
| `status` | text | OPEN/WON/LOST/CANCELLED/HANDOFF |
| `channel_focus` | text | Canal activo |
| `context_json` | text | Objeciones, notas, foco |
| `created_at`/`updated_at` | timestamp | Auditoría |

Reglas:

- Un deal pertenece a un cliente y a un producto.
- Una conversación tiene un deal activo; puede cambiar de canal sin perderlo.
- `sales` sigue siendo el registro financiero; se enlaza con `deal_id`.
- El fold es puro y versionado; se puede replay desde eventos.
- Los snapshots se guardan para evitar reconstruir todo el historial.

#### Decisión: statechart y behavior tree puros

**Modos del statechart:** DISCOVERY, RECOMMENDATION, OBJECTION, CLOSING,
POST_SALE, HANDOFF.

**Behavior tree raíz:**

```text
Selector
├── Safety: rechazo, cancelación, PII, precio inválido
├── Answer: responder pregunta directa con evidencia
├── Objection: manejar objeción con playbook
├── Advance: descubrir, recomendar o cerrar
└── Small talk: respuesta breve
```

- Statechart y BT reciben el estado proyectado y devuelven una decisión.
- No escriben en la BD.
- La decisión se registra en `turn_decisions`: estado antes/después, modo,
  movimiento propuesto, movimiento elegido, veto, prompt hash, modelo,
  proveedor, intento y coste.
- El LLM propone `MoveProposal` (movimiento, argumentos, evidencia); la política
  valida contra guards; el dominio ejecuta.
- Si el LLM falla, el BT elige un movimiento seguro y el compositor usa
  plantilla.

#### Gateway de modelos

- `llm_profiles`: proveedor, base URL, modelo, API key (capturada en el
  dashboard, guardada como referencia en `.env`/gestor y nunca en claro ni en
  git), prioridad, enabled, `admin_pinned`, `supports_json_schema`,
  `contract_version`, cuota, `cooldown_until` y último error.
- **Un modelo activo para todas las tareas.** La lista se ordena por prioridad;
  local y remoto conviven desde el día 0. No hay routing por intent, etapa ni
  tarea.
- **Pin del administrador:** si hay un perfil fijado, el turno empieza por él.
  Si falla, se continúa con la lista por prioridad; el pin no reordena la lista
  de forma permanente.
- **Sin fallback:** no se sustituye por un modelo de otra categoría ni por una
  plantilla que simule al modelo. La primera entrada se intenta con el contrato
  estándar; si falla, se reintenta una vez con esos mismos parámetros y, si
  vuelve a fallar, se avanza a la siguiente. Las demás entradas se intentan una
  vez. Si falla la última, el turno queda `FAILED`.
- **Sin cambio dentro de una generación:** el modelo se fija al comenzar la
  generación; los reintentos y el avance ocurren entre generaciones completas.
- **Deadline global de turno:** 15–20 s; cada intento tiene su presupuesto.
- **Presupuesto:** `llm_usage` por conversación, deal, proveedor y día; tope
  mensual; al agotarse, el turno falla y se alerta.
- **Certificación:** un perfil no se habilita hasta pasar el contrato semántico
  y el smoke de JSON/tools.
- **Dashboard:** lista reordenable, alta/edición de perfiles (API key write-only
  y enmascarada), pin, probar conexión, último error y consumo. Las claves se
  guardan como referencia, no en la tabla ni en git.
- Si no hay ningún perfil habilitado o todos fallan: `LLM_DEGRADED`, mensaje de
  espera por conversación si la política lo permite, cola y alerta; no se mueve
  dinero ni stock y no se inventa una venta.

> Estado v1 (2026-11-30): el panel ya tiene proveedores (OpenAI-compatible,
> Ollama y local), catálogo con visibilidad por modelo y un selector agrupado
> con un único modelo activo. Esta sección describe la extensión v2 a lista
> ordenada por prioridad, pin y presupuesto por perfil.

#### Dominio determinista

- Catálogo, stock, ventas, comisiones, cancelaciones, escalaciones.
- El agente solo llama APIs del dominio; no escribe tablas directamente.
- Invariantes: no vender sin stock, no pedir datos tras rechazo, no cancelar sin
  transición válida, no duplicar venta, no inventar precio.
- Toda acción deja evento y traza.

#### Observabilidad

- `trace_id` desde ingesta, propagado en jobs, agente, gateway y outbox.
- `turn_decisions` para replay de la decisión.
- `llm_attempts` y `llm_usage` para modelo, prioridad, latencia, tokens, coste y
  motivo del avance.
- `state_transitions` se derivan de `conversation_events` tipo `state_changed`.
- Fusión de clientes: CI, candidatos, operador, historial movido y auditoría.
- Salud de Telegram y WhatsApp: conexión, reconexión, sesión, último mensaje.
- Cola: profundidad, edad del job más viejo, espera p95, FAILED.
- Alertas: severidad, dedupe, silencio, runbook y acuse.
- Debug opt-in por conversación con TTL; PII enmascarada.

#### Dashboard

- Vista “Operación”: vivo, roto, cliente esperando, coste y cambio reciente.
- Alertas: inbox con new/ack/resolved.
- Modelos: lista reordenable con proveedor, modelo, prioridad, pin, cuota,
  cooldown, último error, probar conexión y consumo.
- Evaluación: última corrida, baseline, gates fallidos y comparación local vs
  remoto.
- WhatsApp (v2.x): sesión, grupos, allowlist, pacing y banner de degradación.
- Configuración separada de la operación diaria.

#### Datos y evaluación

- Extender `tests/golden/*.jsonl`, no crear un segundo producto.
- Catálogo reutilizable de conversaciones con fixtures sintéticos, aserciones de
  estado/DB y etiquetas por capacidad.
- Baseline por modelo y por release; gates de regresión; rúbrica de calidad
  calibrada con revisión humana.
- Runner sobre `handle_turn` real; medir herramientas end-to-end, no solo el
  texto final.
- Manifiesto por corrida: git sha, modelo, prompt hash, seed, juez, esquema,
  fixtures y resultado.
- Ver `03_EVALUACION.md` para el diseño completo.

#### Proceso y despliegue

- **v2.0:** un core Python (API, cola, scheduler, Telegram).
- **v2.x:** sidecar WhatsApp aislado, una sesión y una línea; se enciende con
  flag después de la validación de Telegram.
- **Sin microservicios.** Roles lógicos, no procesos OS.
- **SQLite:** un solo escritor; repositorio abstracto y esquema nuevo portable.
- **Postgres:** se migra cuando se cumpla un trigger (segundo escritor, >300
  conversaciones/día por instancia, contención de cola, HA o workers
  concurrentes). Antes de añadir workers.
- **Windows/Linux:** scripts de arranque, health por rol y orden de arranque.

### Flujo de un turno

1. Ingesta normaliza y deduplica; escribe `message_inbound`.
2. Identidad resuelve cliente y CI; fold proyecta `conversation_state` y el deal.
3. Statechart fija el modo; BT propone movimientos; el modelo activo de la lista
   propone contenido.
4. Política valida; dominio ejecuta; se escriben eventos de acción/estado.
5. Compositor redacta; guardrails validan; outbox entrega.
6. `turn_decisions`, `llm_attempts` y `llm_usage` quedan registrados.
7. Si hay error, se reintenta la entrada actual y se avanza por la lista; nunca se
   cambia de modelo dentro de una generación ni se simula una respuesta con una
   plantilla de venta.

### Migración y cutover

- **Reescritura, no doble escritura:** el runtime v2 arranca con tablas nuevas;
  v1 queda como lectura/rollback durante el cutover. No hay dos agentes
  escribiendo el mismo turno.
- Añadir `engine`, `engine_version`, `state_version`, `model_profile` a
  conversaciones, deals y turnos.
- `context_json` de v1 queda como legacy de lectura; no se mezcla con el fold.
- Identidad: contactos CI normalizados, candidatos de fusión y auditoría; backfill
  sin fusionar automáticamente.
- Modelos: `llm_profiles` con prioridad, enabled y pin; migrar la configuración
  actual a una lista ordenada con local y remoto.
- Flag en BD: `agent.v2.enabled`, cohorte sticky por conversación/deal.
- Canary: N conversaciones sin venta; gates de duplicados, invención, escalaciones
  y conversión; baseline de evaluación aprobado.
- Jobs con `engine` y lease/fencing token; workers viejos no escriben.
- Reconciliar ventas abiertas, escalaciones PENDING/ANSWERED y despachos antes
  de encender v2.
- Migraciones expand/contract; backup y restore ensayados.
- Rollback: pausar workers, drenar/cancelar turnos v2, volver a v1 y reconciliar.
  El rollback es una operación de cutover, no un fallback del agente.

### Seguridad y privacidad

- Secretos solo en `.env`/gestor; nunca en git.
- Sesión WhatsApp cifrada y con backup; acceso restringido.
- PII enmascarada en trazas; debug opt-in con TTL.
- Política de datos por proveedor: free/paid, retención y entrenamiento.
- Allowlist para grupos; no añadir miembros sin permiso.
- Límite de descuento y autoridad humana.

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: Repo nuevo

- **Pros:** arranque limpio, sin legado ni deuda de v1.
- **Cons:** duplica dominio, migraciones, userbot, cola, dashboard y 674 tests;
  dos sistemas que mantener; migración de datos y clientes; meses sin valor.
- **Reason for Rejection:** se elige una reescritura completa del runtime dentro
  del repositorio actual. No se duplica el dominio ni la operación; el dominio
  transaccional se reutiliza con contrato y pruebas.

### Alternative B: Microservicios

- **Pros:** escalado y despliegue independiente por servicio; aislamiento de
  fallos.
- **Cons:** transacciones distribuidas para ventas/stock/ledger; broker,
  tracing, service discovery, contratos y operación; SQLite no se comparte;
  una sesión por canal no se replica; coste alto para un solo autor.
- **Reason for Rejection:** rechazado por el autor. El cuello de botella es el
  LLM y los canales, no el monolito. Se adopta monolito modular con roles de
  proceso y sidecar WhatsApp.

### Alternative C: FSM pura

- **Pros:** simple, explícita, fácil de testear en flujos lineales.
- **Cons:** los retrocesos, interrupciones y multi-intención multiplican
  transiciones; el estado se convierte en un grafo inmanejable.
- **Reason for Rejection:** es el dolor actual. No cubre la no-linealidad real.

### Alternative D: Behavior Tree puro

- **Pros:** modularidad y prioridades para elegir acciones.
- **Cons:** no guarda estado conversacional; sin blackboard no sabe producto,
  venta, objeciones ni hechos; opaco para depurar sin traza.
- **Reason for Rejection:** se usa como selector puro sobre el blackboard, no
  como dueño del estado.

### Alternative E: Tres runtimes (statechart + blackboard + BT escribiendo estado)

- **Pros:** separación conceptual clara; cada pieza tiene su rol.
- **Cons:** múltiples escritores, sin fuente única de verdad; replay y debugging
  imposibles; estados contradictorios; migración y tests duplicados.
- **Reason for Rejection:** rechazado tras la revisión Goldfish. Se conservan
  statechart y BT como componentes puros; el ledger/fold es el único escritor.

### Alternative F: Grafo puro o LangGraph

- **Pros:** ciclos, estado, checkpoints, human-in-the-loop; comunidad y
  documentación.
- **Cons:** framework con su propio modelo de estado; no impone invariantes de
  dominio; dependencia y migración; no es un statechart conversacional.
- **Reason for Rejection:** se evalúa como referencia, no como base. El
  statechart de autoría y el BT puro cubren el caso sin adoptar el runtime
  completo.

### Alternative G: Un modelo por tarea (extracción barata + composición fuerte)

- **Pros:** ahorro de coste y latencia; el modelo caro solo redacta.
- **Cons:** dos modelos, dos comportamientos, dos contratos; el usuario puede
  hablar con “otro cerebro” a mitad de compra; en VPS no hay local.
- **Reason for Rejection:** rechazado por el autor. Un modelo activo para todas
  las tareas; la lista ordenada es disponibilidad y el pin es operativo, no
  routing por tarea.

### Alternative H: Fallback a mitad de deal

- **Pros:** disponibilidad casi total; el cliente siempre recibe algo.
- **Cons:** degradación semántica silenciosa; cambio de persona/JSON a mitad de
  venta; pérdida de caché; auditoría difícil; un “no” mal clasificado cancela
  una venta.
- **Reason for Rejection:** se rechaza el fallback silencioso. Se reintenta la
  entrada actual con parámetros estándar y se avanza por la lista ordenada; si
  falla la última, el turno falla y se alerta. No se cambia de modelo dentro de
  una generación.

### Alternative I: Grupos de WhatsApp en v2.0

- **Pros:** alcance y difusión inmediata; mismo panel de grupos.
- **Cons:** vector de ban más rápido; línea única; contradice la política
  anti-ban; sesión/identidad/rollback aún no existen.
- **Reason for Rejection:** v2.0 valida Telegram. WhatsApp 1:1 entra en v2.x y
  los grupos después, con allowlist, pacing propio y flag separado.

### Alternative J: WhatsApp Cloud API en lugar de Baileys

- **Pros:** oficial, estable, sin riesgo de ban por protocolo; rate limits
  documentados.
- **Cons:** no soporta grupos; plantillas para iniciar; verificación de negocio;
  coste; ventana de 24 h; no sirve para la difusión a grupos que el autor
  quiere.
- **Reason for Rejection:** no cubre el requisito de grupos. Queda como opción
  futura para 1:1 y notificaciones.

### Alternative K: Otras librerías de WhatsApp

- **whatsapp-web.js:** navegador/Puppeteer, más pesado y detectable; descartado.
- **neonize:** Python, un solo runtime, comunidad menor; descartado para grupos
  y madurez.
- **Evolution API:** capa adicional sobre Baileys; descartado por indirección.
- **Reason for Rejection:** se elige Baileys como sidecar por madurez,
  multi-dispositivo, grupos y comunidad, aun siendo no oficial.

### Alternative L: Postgres ahora

- **Pros:** multi-escritor, concurrencia, HA, workers y API separados.
- **Cons:** portar 25 migraciones, SQLite-específico, 674 tests, backups,
  scripts y despliegue; retrasa v2; no hay cuello de botella medido.
- **Reason for Rejection:** se mantiene SQLite en v2.0 con un solo escritor. Se
  añade puerto de repositorio, esquema portable, spike de migración y triggers.

### Alternative M: Modelo de decisión `d1-2B`

- **Pros:** decisiones calibradas, CPU, especializado, multipregunta.
- **Cons:** no es un modelo de chat; otro componente que versionar y desplegar;
  requiere datos y umbrales; el autor lo descartó para v2.
- **Reason for Rejection:** fuera de alcance. Queda como posibilidad futura.

### Alternative N: Base de datos vectorial

- **Pros:** recuperación semántica a escala.
- **Cons:** la recuperación híbrida actual (FTS5 + embeddings + RRF) cubre el
  catálogo; no arregla la conversación ni la política; añade operación.
- **Reason for Rejection:** innecesaria para el tamaño y el problema actual.

### Alternative O: Segundo harness de evaluación

- **Pros:** control total del formato y del juez.
- **Cons:** duplica `eval_agent`, `eval_tools` y golden; deriva, coste y falsa
  confianza; PII adicional.
- **Reason for Rejection:** se extiende el golden JSONL existente con un catálogo
  reutilizable, baseline y gates. No se crea un segundo producto ni un número
  fijo de escenarios.

### Alternative P: Registro completo de proveedores en dashboard ahora

- **Pros:** control operativo total; edición en caliente.
- **Cons:** cambiar la lista durante un incidente; auditar quién cambió qué;
  scope creep para un solo autor.
- **Reason for Rejection:** v2.0 incluye lista reordenable y pin con auditoría;
  la edición de credenciales, certificación y cuotas avanzadas queda para v2.x.

--------------------------------------------------------------------------------

## Non-Functional Requirements

- **Seguridad y privacidad:** secretos solo en `.env`/gestor; PII enmascarada en
  trazas; debug opt-in con TTL; sesión de WhatsApp cifrada y con backup; política
  de datos por proveedor; allowlist de grupos; autoridad de descuento humana.
- **Rendimiento:** p95 de turno ≤8 s remoto y ≤20 s local; deadline global
  15–20 s; envelope inicial de ≤300 conversaciones/día por instancia; un solo
  escritor SQLite; sidecar WhatsApp con heartbeat.
- **Rollout y rollback:** flags apagados por defecto; cohorte sticky; canary sin
  ventas; jobs con engine/lease; reconciliación de ventas/escalaciones; rollback
  documentado; migraciones expand/contract.
- **Disponibilidad:** no se promete 24/7; si falla la última entrada de la lista,
  el turno queda `FAILED`, se alerta y no se mueve dinero ni stock. Un mensaje de
  espera es una decisión de producto, no un modelo de respaldo. La plantilla es
  handoff, no venta.
- **Mantenibilidad:** un solo core Python en v2.0; sidecar WhatsApp en v2.x;
  statechart/BT puros; sin microservicios; contratos EGM por directorio; tests de
  contrato y replay.

## Additional Resources

- `cuadra_doc/18_ESCALADO_CUADRA/concepts_brief.md` — hipótesis y revisión
  Goldfish.
- `cuadra_doc/18_ESCALADO_CUADRA/03_EVALUACION.md` — catálogo, baseline, gates y
  rúbrica de calidad.
- `cuadra_doc/reports/2026-11-29_LAB_CONTRATO_SEMANTICO.md` — evidencia de
  modelos y contrato semántico.
- `cuadra_doc/00_decisiones.md` — decisiones vigentes; se actualiza con v2.
- `cuadra_doc/01_arquitectura.md` — arquitectura actual y límites.
- `cuadra_doc/agent_feature_doc/17_TRIAGE_AUDITORIA.md` — hallazgos y cierre.
- `backend/scripts/lab/semantic_contract.py` — lab reproducible.

## Future Improvements

- **WhatsApp 1:1:** adaptador Baileys, pareo, reconexión y runbook de ban.
- **WhatsApp grupos:** difusión con allowlist, pacing propio y flag separado.
- **Behavior tree ampliado:** más hojas si los casos no lineales lo exigen.
- **Postgres:** migración cuando se cumpla un trigger; workers con leases.
- **Modelo de decisión:** evaluar un 2B afinado solo con datos etiquetados y un
  criterio de evaluación claro.
- **Analítica:** conversión por etapa, cohortes, coste por canal y campaña.
- **Catálogo:** calidad de ficha y beneficios como señal de venta.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Supuestos de implementación

- v2.0 usa **una conversación → un deal activo**; un cliente puede tener varios
  deals, pero solo uno enfocado por conversación.
- v2.0 usa SQLite con un solo core de escritura. Postgres se difiere con
  triggers.
- v2.0 es Telegram. WhatsApp 1:1 es v2.x; grupos quedan para después.
- La lista de modelos es ordenada y configurable; local y remoto desde el día 0.
  El administrador puede fijar el modelo de inicio. No hay fallback.
- El CI normalizado es la clave de fusión de clientes; la fusión es auditada.
- Todas las features nuevas nacen con flag apagado y cohorte sticky.
- El código de v1 queda como artefacto de rollback de cutover, no como segundo
  runtime activo.
- No se escribe código en este documento; se enumeran archivos, APIs, esquemas
  y verificación.

### Fase 0 — Fundamentos

| Archivo | Acción | Razón |
|---|---|---|
| `backend/migrations/026_llm_providers.sql` | Hecho | Catálogo v1 `llm_providers` y `llm_models`; base del selector y de los intentos v2. |
| `backend/migrations/027_v2_state.sql` | Hecho | `conversation_events`, `conversation_state`, `deals`, `turn_decisions`, `llm_attempts`, `llm_usage`, `alerts`, `channel_threads`, `customer_ci`, `customer_merge_candidates`, `feature_flags`, `outbox`. |
| `backend/migrations/028_v2_deal_links.sql` | Hecho | Enlaza `sales` y `escalations` con `deals`; el dominio financiero sigue siendo la autoridad. |
| `backend/migrations/029_v2_model_priority.sql` | Hecho | Añade `priority` y `pinned` a `llm_models`; un solo pin y orden estable para el gateway. |
| `backend/migrations/030_audit_2026_12_08.sql` | Hecho | Correcciones funcionales de la auditoría: `sales.commission_rate`, `conversation_state.last_event_id` y `outbox.rate_limit_hits`. |
| `backend/migrations/031_v2_cutover.sql` | Pendiente | Añadir `engine`, `engine_version`, `state_version`, `model_profile` a conversaciones/deals/turnos; índices; backfill de v1; columnas de engine/lease en jobs. |

> Estado de la fase 0 (2026-12-01): `v1-stable` creado, rama `v2` activa,
> migraciones `027`/`028`, ledger/fold reproducible, deals, identidad CI con
> fusión auditada, outbox idempotente, statechart/behavior tree puros, runtime
> mínimo de turno conectado a NLU, tools de catálogo y composición v1, gateway
> ordenado con pin/deadline/intentos, guardrails de composición, escalación de
> handoff enlazada a deal, oferta/datos/venta v2, worker de outbox y runner de
> evaluación contra `handle_turn` con 8 escenarios. Los fallos de venta
> responden de forma determinista, el worker del outbox arranca con el core y
> el engine v1/v2 se elige por configuración o conversación; las ventas y
> escalaciones v2 encolan el despacho al TCP con deduplicación. El ensayo
> operativo completo (turno, outbox, venta, despacho y escalación) pasa con
> adaptadores falsos. El smoke real a un chat propio pasó: mensajes de cliente,
> venta despachada al TCP, escalación enviada y turno con el modelo real.
> Suite: 830 tests. El mundo v2 tiene seed realista con 25 productos, 8 zonas
> y el TCP `@rolandopl`; el engine v1/v2 se cambia desde el dashboard global y
> por conversación. La auditoría `2026-12-08` dejó cerrados los fallos
> funcionales de dinero, stock, fallback del compositor, FloodWait/pacing,
> proyección, escalación y cierre; el detalle está en
> `cuadra_doc/auditorias/2026-12-08/08_ESTADO_CORRECCION.md`.
| `backend/cuadra/config.py` | Modificar | Flags `AGENT_V2`, `WHATSAPP_ENABLED`, `WHATSAPP_GROUPS_ENABLED`, lista de modelos y pin, deadlines, presupuesto, trace/debug, Postgres URL futura. |
| `backend/.env.example` | Modificar | Documentar nuevas variables sin secretos. |
| `backend/.env.remote.example` | Modificar | Perfil remoto actual y lista ordenada de modelos, sin claves. |
| `backend/cuadra/agent/__init__.py` | Crear | Paquete v2 con frontera explícita. |
| `backend/cuadra/agent/README.md` | Crear | Contrato EGM: Interface, Invariants, Side Effects. |
| `backend/cuadra/agent/contracts.py` | Hecho | Contratos tipados: `Mode`, `Move`, `Intent`, `Understanding`, `TurnContext`, `Decision`. |
| `backend/cuadra/agent/flags.py` | Hecho (dashboard) | Selector `v1`/`v2` por configuración, setting persistido u override por conversación; falta cohorte porcentual. |
| `backend/cuadra/agent/observability.py` | Crear | `trace_id`, `turn_decision`, hash de prompt/política, versión de engine. |
| `backend/cuadra/agent/alerts.py` | Hecho (mínimo) | Persistencia y dedupe de alertas para fallos del compositor y outbox; falta API, panel, silencio y envío al operador. |

### Fase 1 — Estado, ledger y deals

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/agent/events.py` | Crear | Tipos de evento, append idempotente, lectura ordenada, `trace_id`, `schema_version`. |
| `backend/cuadra/agent/state.py` | Crear | Fold puro, proyecciones, snapshots, replay, detección de versión. |
| `backend/cuadra/domain/deals.py` | Hecho | Ciclo de vida del deal, un deal activo por cliente/producto, vínculo con venta y contexto. |
| `backend/cuadra/domain/customers.py` | Modificar | Contacto CI normalizado, candidatos de fusión, búsqueda por CI; no fusionar sin auditoría. |
| `backend/cuadra/domain/customer_panel.py` | Modificar | Fusión de historial, tags, notas, contactos, ventas y comisiones; evento de auditoría. |
| `backend/cuadra/domain/conversations.py` | Modificar | `engine`, `state_version`, `channel_threads`, identidad por cuenta/hilo; no romper v1. |
| `backend/cuadra/domain/sales.py` | Hecho (v2 sale) | `deal_id`, cancelación post-venta idempotente, enlace con ledger, estados válidos. |
| `backend/cuadra/domain/escalations.py` | Hecho (handoff v2) | `deal_id`, dedupe por pregunta, estados; el runtime crea una escalación cuando falta evidencia. |
| `backend/cuadra/domain/turns.py` | Modificar | `engine`, `state_version`, `model_profile`; replay y auditoría. |
| `backend/cuadra/domain/settings.py` | Modificar | Claves de flags, lista de modelos y pin, presupuesto y retención. |
| `backend/cuadra/ai/ingest.py` | Modificar | Normalización multi-canal, `(channel, account_id, thread_id)`, dedupe por `external_id`, `trace_id`. |
| `backend/cuadra/ai/tracing.py` | Modificar | `trace_id`, `turn_decision`, intentos de proveedor, retención por capas, debug opt-in. |

### Fase 2 — Política, statechart y behavior tree

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/agent/policy.py` | Hecho | Statechart puro: `next_mode` y `decide` sin escritura de estado. |
| `backend/cuadra/agent/behavior.py` | Hecho | Selector puro con prioridad safety → answer → objection → advance → small talk. |
| `backend/cuadra/agent/moves.py` | Pendiente | Precondiciones/efectos por movimiento; el catálogo `Move` ya vive en `contracts.py`. |
| `backend/cuadra/agent/playbook.py` | Crear | Etapas comerciales, objetivos, objeciones y límites de descuento. |
| `backend/cuadra/agent/prompts.py` | Crear | Prompts v2 para entender, proponer movimiento y redactar; no mezclar con prompts v1. |
| `backend/cuadra/agent/composer.py` | Pendiente | Extraer a un módulo propio la composición/guardrails que hoy vive en `adapters.py`, cuando el gateway tenga prompts v2. |
| `backend/cuadra/agent/inbound.py` | Hecho | Puente del ciclo de turno v1 al runtime v2; guarda el mensaje saliente, marca el turno DONE y encola `dispatch_sale`/`send_escalation` sin duplicar jobs. |
| `backend/cuadra/agent/runtime.py` | Hecho (mínimo) | Orquesta ledger, fold, policy, tools inyectadas, composición y outbox. |
| `backend/cuadra/agent/adapters.py` | Hecho (transitorio) | Puente al NLU, tools de catálogo y composición v1; usa el gateway v2 y valida la respuesta con guardrails antes de encolarla. |
| `backend/cuadra/ai/orchestrator.py` | Modificar | Selección de engine v1/v2; no duplicar lógica; v1 queda como legacy. |
| `backend/cuadra/ai/handlers.py` | Hecho (v2 switch) | `process_turn` v2, `send_message` por outbox, `tcp_process` v2, `dispatch_sale` con deal. |
| `backend/cuadra/ai/guardrails.py` | Modificar | Rule IDs, etapa, intento, contrato; validación de `TurnUnderstanding` y `MoveProposal`. |
| `backend/cuadra/ai/tcp_triage.py` | Modificar | Correlación con deal, escalación y canal; no reenviar preguntas; dedupe. |

### Fase 3 — Gateway de modelos, coste y salud

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/agent/model_gateway.py` | Hecho (inicial) | Lista ordenada por pin/prioridad, deadline global, avance y registro de intentos. Faltan certificación, presupuesto y edición desde el dashboard. |
| `backend/cuadra/ai/llm.py` | Modificar | Transporte y headers; la lista y los intentos viven en el gateway. |
| `backend/cuadra/ai/queue.py` | Modificar | Jobs con engine/lease, edad de cola, reintentos, FAILED inspeccionable, no duplicar. |
| `backend/cuadra/ai/llm_server.py` | Modificar | Estado de modelo local y salud; no arrancar si el perfil es remoto. |
| `backend/cuadra/api/routes_llm.py` | Modificar | Lista de modelos, pin, prioridad, cuota, cooldown y último error. |
| `backend/cuadra/api/routes_dashboard.py` | Modificar | Readiness/liveness, salud de canales, edad de cola, coste, WhatsApp. |
| `backend/cuadra/api/routes_operations.py` | Crear | Operación: alertas, proveedores, WhatsApp, flags, cola y coste. |
| `backend/cuadra/api/models.py` | Modificar | Modelos de request/response para operación y proveedores. |

### Fase 4 — Telegram, outbox y WhatsApp (v2.x)

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/channels/base.py` | Modificar | Puerto completo: inbound, outbound, media, ack, status, health. |
| `backend/cuadra/channels/__init__.py` | Modificar | Registrar Telegram; WhatsApp entra en v2.x sin tocar la política. |
| `backend/cuadra/channels/telegram_user.py` | Modificar | Inbound normalizado, `trace_id`, dedupe, status/health, outbox. |
| `backend/cuadra/channels/whatsapp.py` | Crear (v2.x) | Cliente del sidecar: send, inbound, media, status, health, reconexión. |
| `backend/cuadra/channels/rate_limit.py` | Modificar | Límites por canal/cuenta; no compartir estado Telegram/WhatsApp. |
| `backend/cuadra/agent/outbox.py` | Hecho | Enqueue idempotente, claim, recuperación de `SENDING` vencido, reintentos y `FAILED`. |
| `backend/cuadra/agent/worker.py` | Hecho (inicial) | Worker de entrega con sender inyectable, sender Telegram y arranque desde el core (`AGENT_V2_WORKER_ENABLED`); faltan pacing/flood y ack del canal. |
| `backend/whatsapp_bridge/package.json` | Crear (v2.x) | Dependencias Node/Baileys, versión fijada. |
| `backend/whatsapp_bridge/index.js` | Crear (v2.x) | Proceso sidecar: conexión, inbound, outbound, health, reconexión. |
| `backend/whatsapp_bridge/session.js` | Crear (v2.x) | Dueño único de sesión, backup/restore, QR/relink, cifrado. |
| `backend/whatsapp_bridge/README.md` | Crear (v2.x) | Runbook de pareo, relink, ban, límites y recuperación. |
| `backend/whatsapp_bridge/.gitignore` | Crear (v2.x) | Excluir credenciales/sesión. |
| `backend/scripts/start_whatsapp.ps1` | Crear (v2.x) | Arranque controlado y health del sidecar. |
| `backend/scripts/stop_whatsapp.ps1` | Crear (v2.x) | Parada limpia. |
| `start_cuadra.ps1` | Modificar | v2.0 core/Telegram; v2.x supervisor de core + sidecar, orden de arranque, flags, health. |
| `stop_cuadra.ps1` | Modificar | Parar ambos procesos sin dejar lock/sesión colgada. |

### Fase 5 — Dashboard y operación

| Archivo | Acción | Razón |
|---|---|---|
| `dashboard/src/panels/health/health_panel.tsx` | Hecho (engine) | Toggle global v1/v2 con origen del valor y rollback inmediato. |
| `dashboard/src/panels/conversations/conversation_detail.tsx` | Hecho (engine) | Override por conversación o herencia del engine global. |
| `dashboard/src/panels/operations/operations_panel.tsx` | Crear | Vista “Operación”: vivo, roto, cliente esperando, coste, cambio reciente. |
| `dashboard/src/panels/operations/alerts_panel.tsx` | Crear | Inbox de alertas: new/ack/resolved, severidad, runbook. |
| `dashboard/src/panels/operations/providers_panel.tsx` | Crear | Lista reordenable, pin, alta/edición, cuota, cooldown, probar conexión y último error. |
| `dashboard/src/panels/operations/evaluation_panel.tsx` | Crear | Última corrida, baseline, gates fallidos y comparación local vs remoto. |
| `dashboard/src/panels/operations/whatsapp_panel.tsx` | Crear (v2.x) | Sesión, grupos, allowlist, pacing, banner de degradación. |
| `dashboard/src/panels/metrics/metrics_panel.tsx` | Modificar | Coste, intentos, avance por lista, tasas y p95 por modelo. |
| `dashboard/src/App.tsx` | Modificar | Rutas de Operación, Modelos, Evaluación y Alertas. |
| `dashboard/src/lib/api.ts` | Modificar | Endpoints y tipos de operación. |
| `dashboard/src/types/api.ts` | Modificar | Tipos de alertas, modelos, evaluación, WhatsApp y coste. |

### Fase 6 — Evaluación, cutover y documentación

| Archivo | Acción | Razón |
|---|---|---|
| `backend/tests/golden/conversations/` | Hecho | Contrato JSONL y 8 escenarios iniciales; crecer a 20–30 antes del baseline. |
| `backend/scripts/eval_conversations.py` | Hecho (inicial) | Valida, inspecciona y ejecuta el catálogo con `--run` contra `handle_turn`; los checks no observables se reportan como `unsupported`. |
| `backend/cuadra/agent/eval_runner.py` | Hecho (venta) | Ejecuta escenarios, siembra zona/cobertura y verifica venta, `sale_status`, `sale_zone`, tools, rechazo y handoff. | Siembra fixtures, ejecuta turnos y evalúa solo expectativas observables: rechazo, handoff, tools de catálogo, venta creada y fallo visible. |
| `backend/scripts/seed_v2.py` | Hecho | Seed v2 idempotente; `--reset` reconstruye el mundo y `--reset-conversations` limpia solo la operación entre sesiones, conservando catálogo, modelos/settings y creando backup. |
| `backend/seeds/v2_catalog.json` | Hecho | TCP `@rolandopl`, 8 municipios, 5 categorías y 25 productos detallados con casos de stock/zona/estado. |
| `backend/seeds/seed_v2.secrets.example.json` | Hecho | Ejemplo de secretos; el archivo real vive en `backend/data/` ignorado por git. |
| `backend/scripts/smoke_v2_selfchat.py` | Hecho | Smoke real al chat propio con base temporal: venta, outbox, despacho TCP, escalación y turno con el modelo activo. |
| `backend/scripts/check_v2_gates.py` | Crear | Gates de regresión: duplicados, invención, rechazo, escalaciones, herramientas, p95, coste y CI. |
| `backend/scripts/reconcile_v2_cutover.py` | Crear | Reconciliar ventas abiertas, escalaciones y despachos antes de encender v2. |
| `backend/scripts/product_quality.py` | Crear | Reporte de completitud de catálogo: specs, imágenes, beneficios, garantía. |
| `backend/scripts/replay_turns.py` | Modificar | Soportar engine v2 y comparar v1/v2. |
| `backend/tests/test_v2_events.py` | Crear | Append/fold/replay/idempotencia/versionado. |
| `backend/tests/test_v2_deals.py` | Crear | Deal activo, cambio de canal, cierre, cancelación, carrera. |
| `backend/tests/test_v2_identity.py` | Crear | CI normalizado, candidatos, fusión auditada, ventas abiertas, multi-canal. |
| `backend/tests/test_v2_policy.py` | Hecho | Prioridades del árbol, estados, rechazo, objeción y cierre. |
| `backend/tests/test_v2_eval_runner.py` | Hecho (inicial) | Ejecución de escenarios, checks soportados, `unsupported` explícito y fallo visible. |
| `backend/tests/test_v2_behavior.py` | Pendiente | Veto/ruta detallada y `turn_decision` cuando exista el runtime. |
| `backend/tests/test_v2_model_gateway.py` | Hecho (inicial) | Orden, pin, avance, último falla, deadline, catálogo vacío y registro de intentos. Faltan presupuesto y certificación. |
| `backend/tests/test_v2_adapters.py` | Hecho | NLU/tools/composición reales, gateway extremo a extremo, guardrails y fallo sin outbox. |
| `backend/tests/test_v2_channels.py` | Crear | WhatsApp (v2.x), outbox, dedupe, ack, reconexión, identidad. |
| `backend/tests/test_v2_observability.py` | Crear | `trace_id`, intentos, alertas, salud, readiness. |
| `backend/tests/test_v2_cutover.py` | Crear | Flags, cohorte, rollback, jobs viejos, reconciliación. |
| `backend/tests/test_v2_actions.py` | Hecho (handoff) | Escalación creada, deal enlazado, dedupe de turno/pregunta y pregunta sin producto. |
| `backend/tests/test_v2_worker.py` | Hecho (inicial) | Entrega, reintento con backoff, FAILED y resolución del target Telegram. |
| `backend/tests/test_v2_sale.py` | Hecho | Oferta persistida, captura de datos, confirmación idempotente, venta/deal WON, rechazo y fallos de stock/cobertura sin tumbar el turno. |
| `backend/tests/test_v2_engine.py` | Hecho | Flag v1/v2, override por conversación, API de engine, `process_turn` v2 sin envío v1 y followups deduplicados. |
| `backend/tests/test_seed_v2.py` | Hecho (reset) | Catálogo realista idempotente y reset que conserva modelos/settings. |
| `backend/tests/test_v2_rehearsal.py` | Hecho | Ensayo operativo: tres turnos de venta, outbox, venta PENDING_DISPATCH, despacho TCP, escalación y envío al TCP. |
| `cuadra_doc/18_ESCALADO_CUADRA/PRUEBA_V2_LINEAL.md` | Hecho | Protocolo de prueba lineal por sesiones, con reset entre objetivos para evitar contaminación de contexto. |
| `backend/tests/test_v2_golden.py` | Crear | Catálogo y aserciones de estado/DB; baseline y regresión. |
| `backend/tests/test_turns.py` | Modificar | Añadir casos de engine v2 sin romper v1. |
| `backend/tests/test_catalog_mutations.py` | Modificar | `deal_id`, escalación correlacionada, cancelación. |
| `backend/tests/test_p0_hardening.py` | Modificar | Health/readiness, headers de proveedor, WhatsApp. |
| `cuadra_doc/00_decisiones.md` | Modificar | Actualizar WhatsApp, microservicios, lista de modelos y CI. |
| `cuadra_doc/01_arquitectura.md` | Modificar | Añadir v2, canales y límites; retirar “WhatsApp Fase 2” como verdad única. |
| `cuadra_doc/04_fase1_plan.md` | Modificar | Actualizar alcance de WhatsApp y v2. |
| `cuadra_doc/05_instalacion_ia.md` | Modificar | Variables de proveedor remoto, sidecar y perfiles. |
| `README.md` | Modificar | Arranque con WhatsApp, flags y perfiles. |
| `cuadra_doc/18_ESCALADO_CUADRA/00_ARQUITECTURA.md` | Crear | Documento canónico de arquitectura v2. |
| `cuadra_doc/18_ESCALADO_CUADRA/01_RUNBOOK.md` | Crear | Arranque, parada, incidentes, WhatsApp, modelos, rollback. |
| `cuadra_doc/18_ESCALADO_CUADRA/02_ADR.md` | Crear | Decisiones irreversibles: ledger, deals, canales, modelo, DB. |
| `cuadra_doc/18_ESCALADO_CUADRA/03_EVALUACION.md` | Hecho | Catálogo, baseline, gates, manifiesto, rúbrica y etiquetado. |

### Orden de implementación

1. Fundamentos y migraciones aditivas.
2. Ledger, fold, deals, identidad por CI y replay.
3. Policy, statechart, BT y runtime v2 con un solo escenario.
4. Lista de modelos, pin, intentos, coste, deadline y observabilidad.
5. Outbox, Telegram y cutover canary.
6. Dashboard de operación, modelos y evaluación.
7. WhatsApp 1:1 (v2.x) y luego grupos.
8. Baseline de evaluación, gates, rollback drill y documentación canónica.

### Verification Plan

- **Build:** `npm run build` en `dashboard/`; `python -m compileall backend/cuadra`.
- **Unit tests:** `python -m unittest discover -s backend/tests` con la suite actual
  (674+) y los tests v2 nuevos.
- **Gate de escenarios:** `python backend/scripts/eval_conversations.py --gate`
  contra el baseline aprobado; debe fallar si hay duplicados, invención de
  precio/specs, rechazo mal detectado, escalación duplicada, herramienta
  incorrecta, fusión de CI inconsistente o estado final incorrecto.
- **Nightly:** catálogo completo (tamaño variable, empieza en 20–30) con
  manifiesto y comparación contra baseline local y remoto.
- **Cutover:** canary de N conversaciones sin venta; gates de duplicados,
  invención, escalaciones, conversión no inferior, p95 y coste.
- **Rollback:** drill documentado: pausar workers, drenar v2, volver a v1,
  reconciliar ventas/escalaciones y verificar que no hay jobs huérfanos.
- **WhatsApp (v2.x):** prueba de pareo, reconexión, inbound, outbound, dedupe,
  caída del sidecar y alerta; no usar grupos en v2.0.
- **Postgres:** spike de portabilidad y triggers; no migración en v2.0.
- **Métricas:** `turn_decisions`, `llm_attempts`, `llm_usage`, `alerts`, edad de
  cola, salud de canales, coste por conversación y resultado de gates.
