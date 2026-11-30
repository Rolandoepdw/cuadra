# Cuadra v2 — Agente de ventas multicanal

* **Autor:** Rolandoepdw
* **Estado:** Proposed
* **Fecha:** 2026-11-30

--------------------------------------------------------------------------------

## Overview

Cuadra v2 es un agente de ventas para Telegram y WhatsApp. Su trabajo es
descubrir la necesidad del cliente, recomendar un producto, manejar objeciones,
cerrar el pedido, coordinar la entrega con el TCP y hacer seguimiento. No es un
chatbot de catálogo: es una capa de venta sobre el dominio transaccional que ya
existe.

La v2 se construye dentro del repositorio actual. El dominio —precios, stock,
ventas, comisiones, cancelaciones— sigue siendo determinista. El modelo de
lenguaje entiende, propone y redacta; no decide el dinero ni el stock. Un solo
modelo primario atiende el turno, con una cadena de disponibilidad y presupuesto.
El estado de la conversación y del deal se deriva de un ledger de eventos; el
statechart y el behavior tree son componentes puros de decisión, no escritores
de estado.

WhatsApp entra desde v2.0 como canal 1:1, con línea exclusiva y adaptador
Baileys. La difusión a grupos de WhatsApp queda para v2.x, cuando el resto del
sistema esté estable.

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
- **Política no lineal:** statechart puro para modos y behavior tree puro de
  6–8 hojas para elegir el siguiente movimiento; ambos trazados en
  `turn_decision`.
- **Venta consultiva:** descubrimiento, recomendación, objeciones, cierre y
  seguimiento; una pregunta a la vez; sin presión deshonesta.
- **WhatsApp 1:1:** adaptador Baileys con línea exclusiva, outbox idempotente,
  dueño único de sesión, identidad `(channel, account_id, thread_id)` y runbook
  de pareo/relink/ban.
- **Disponibilidad de modelo:** un modelo activo por deal; cadena versionada
  free→free→pago→pago→local→plantilla; deadline global; presupuesto y ledger de
  coste; sin cambio de modelo a mitad de una compra.
- **Observabilidad operativa:** `trace_id` end-to-end, intentos de proveedor,
  transiciones, salud de canales, alertas accionables, edad de cola y captura de
  debug opt-in.
- **Cutover seguro:** flag por conversación/deal, canary, reconciliación de
  ventas/escalaciones abiertas, jobs con engine/lease y rollback probado.
- **Evaluación:** 10 escenarios de gate con aserciones de estado/DB y 30–50
  nightly; manifiesto por corrida; juez solo para tono.
- **Documentación canónica:** arquitectura, runbook, ADR y guía de evaluación;
  el resto queda fechado y archivado.

## Non-Goals

- Repo nuevo o reescritura total.
- Microservicios en v2.0.
- Modelo de decisión especializado (`d1-2B` u otro).
- Base de datos vectorial.
- Canales distintos de Telegram y WhatsApp.
- App móvil, ERP o facturación.
- Modelos distintos por tarea dentro del mismo despliegue.
- Prometer disponibilidad 24/7.
- Difusión a grupos de WhatsApp en v2.0.
- Migrar a Postgres en v2.0.
- Vender productos sin stock o sin cobertura.

## Open Questions

- **Deals paralelos:** ¿un cliente puede tener dos deals activos a la vez
  (por ejemplo, mouse y teclado), o solo uno y el segundo queda en pausa?
- **Playbook comercial:** ¿qué objeciones son obligatorias y cuáles se
  responden con handoff? ¿Hay límites de descuento?
- **WhatsApp:** ¿qué biblioteca/versión exacta de Baileys y cómo se gestiona la
  sesión en Windows y VPS? ¿Qué pasa si el número se banea?
- **Postgres:** ¿qué trigger concreto de los propuestos se considera el
  definitivo para migrar?
- **Evaluación:** ¿quién etiqueta los 10 gates y con qué guía?

## Critical User Journeys

### CUJ 1: Venta completa por Telegram

* **Given:** un cliente escribe por Telegram, hay catálogo y stock, y el modelo
  primario está disponible.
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
* **When:** llega un turno nuevo.
* **Then:** el sistema marca `LLM_DEGRADED`, envía un mensaje de espera por
  conversación, encola el turno, alerta por Telegram/WhatsApp y reanuda cuando
  vuelve un proveedor. No inventa respuestas ni cambia de personalidad.

### CUJ 5: WhatsApp 1:1

* **Given:** la línea exclusiva de WhatsApp está vinculada y el sidecar está
  conectado.
* **When:** un cliente escribe por WhatsApp.
* **Then:** el mensaje se normaliza, se mapea a `(channel, account_id,
  thread_id)`, se deduplica, entra al mismo pipeline y recibe respuesta por el
  mismo canal. Si el sidecar se cae, la cola retiene el inbound y el operador
  recibe alerta.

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
│ 1 sesión, 1 cuenta           │       │ 1 sesión, 1 línea exclusiva  │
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
                 │ primario + fallback     │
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
- **WhatsApp:** sidecar Node/Baileys, una sesión, una línea. Expone un contrato
  HTTP/WebSocket interno: `send_text`, `send_image`, `send_audio`, `typing`,
  `status`, `health`.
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

- `llm_profiles`: proveedor, base URL, modelo, tier (free/paid/local), prioridad,
  estado, `cooldown_until`, cuota, `supports_json_schema`, `contract_version`.
- Cadena versionada: free → free → pago → pago → local → plantilla.
- **Sticky por deal:** el modelo activo se fija al inicio del deal; el failover
  ocurre en la frontera de un turno, no a mitad de una generación.
- **Deadline global de turno:** 15–20 s; cada intento tiene su presupuesto.
- **Presupuesto:** `llm_usage` por conversación, deal, proveedor y día; tope
  mensual; hard-stop a plantilla.
- **Certificación:** un proveedor no se habilita hasta pasar el contrato
  semántico y el smoke de JSON/tools.
- Si todos fallan: `LLM_DEGRADED`, un mensaje de espera por conversación, cola,
  alerta y reanudación.

#### Dominio determinista

- Catálogo, stock, ventas, comisiones, cancelaciones, escalaciones.
- El agente solo llama APIs del dominio; no escribe tablas directamente.
- Invariantes: no vender sin stock, no pedir datos tras rechazo, no cancelar sin
  transición válida, no duplicar venta, no inventar precio.
- Toda acción deja evento y traza.

#### Observabilidad

- `trace_id` desde ingesta, propagado en jobs, agente, gateway y outbox.
- `turn_decisions` para replay de la decisión.
- `llm_attempts` y `llm_usage` para proveedor, latencia, tokens y coste.
- `state_transitions` se derivan de `conversation_events` tipo `state_changed`.
- Salud de Telegram y WhatsApp: conexión, reconexión, sesión, último mensaje.
- Cola: profundidad, edad del job más viejo, espera p95, FAILED.
- Alertas: severidad, dedupe, silencio, runbook y acuse.
- Debug opt-in por conversación con TTL; PII enmascarada.

#### Dashboard

- Vista “Operación”: vivo, roto, cliente esperando, coste y cambio reciente.
- Alertas: inbox con new/ack/resolved.
- Proveedores: estado, prioridad, cuota, cooldown y cadena activa; edición
  auditada o solo lectura.
- WhatsApp: sesión, grupos, allowlist, pacing y banner de degradación.
- Configuración separada de la operación diaria.

#### Datos y evaluación

- Extender `tests/golden/*.jsonl`, no crear un segundo producto.
- 10 escenarios de gate con aserciones de estado/DB; 30–50 nightly.
- Runner sobre `handle_turn` real; juez solo para tono.
- Manifiesto por corrida: git sha, modelo, prompt hash, seed, juez.
- Set dorado con conversaciones reales anonimizadas y escenarios etiquetados.

#### Proceso y despliegue

- **v2.0:** un core Python (API, cola, scheduler, Telegram) + sidecar WhatsApp.
- **Sin microservicios.** Roles lógicos, no procesos OS.
- **SQLite:** un solo escritor; repositorio abstracto y esquema nuevo portable.
- **Postgres:** se migra cuando se cumpla un trigger (segundo escritor, >300
  conversaciones/día por instancia, contención de cola, HA o workers
  concurrentes). Antes de añadir workers.
- **Windows/Linux:** scripts de arranque, health por rol y orden de arranque.

### Flujo de un turno

1. Ingesta normaliza y deduplica; escribe `message_inbound`.
2. Fold proyecta `conversation_state` y el deal.
3. Statechart fija el modo; BT propone movimientos; LLM propone contenido.
4. Política valida; dominio ejecuta; se escriben eventos de acción/estado.
5. Compositor redacta; guardrails validan; outbox entrega.
6. `turn_decisions`, `llm_attempts` y `llm_usage` quedan registrados.
7. Si hay error, se reintenta o se estaciona; nunca se cambia de modelo a mitad
   de un deal sin decisión explícita.

### Migración y cutover

- Añadir `engine`, `engine_version`, `state_version`, `model_profile` a
  conversaciones, deals y turnos.
- `context_json` de v1 queda como legacy de lectura; no se mezcla con el fold.
- Flag en BD: `agent.v2.enabled`, cohorte sticky por conversación/deal.
- Canary: N conversaciones sin venta; gates de duplicados, invención, escalaciones
  y conversión.
- Jobs con `engine` y lease/fencing token; workers viejos no escriben.
- Reconciliar ventas abiertas, escalaciones PENDING/ANSWERED y despachos antes
  de encender v2.
- Migraciones expand/contract; backup y restore ensayados.
- Rollback: pausar workers, drenar/cancelar turnos v2, volver a v1 y reconciliar.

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
- **Reason for Rejection:** rechazado por el autor. El problema es la capa de
  venta, no el repositorio. La v2 se construye dentro del repo actual.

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
- **Reason for Rejection:** rechazado por el autor. Un primario por despliegue;
  la cadena es disponibilidad, no división de roles.

### Alternative H: Fallback a mitad de deal

- **Pros:** disponibilidad casi total; el cliente siempre recibe algo.
- **Cons:** degradación semántica silenciosa; cambio de persona/JSON a mitad de
  venta; pérdida de caché; auditoría difícil; un “no” mal clasificado cancela
  una venta.
- **Reason for Rejection:** se adopta sticky por deal. El failover ocurre en la
  frontera de un turno; si no hay modelo, se estaciona o se usa plantilla.

### Alternative I: Grupos de WhatsApp en v2.0

- **Pros:** alcance y difusión inmediata; mismo panel de grupos.
- **Cons:** vector de ban más rápido; línea única; contradice la política
  anti-ban; sesión/identidad/rollback aún no existen.
- **Reason for Rejection:** diferido a v2.x con allowlist, pacing propio y flag
  separado. v2.0 solo 1:1.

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
- **Reason for Rejection:** se extiende el golden JSONL existente; 10 gates y
  nightly. No se crea un segundo producto.

### Alternative P: Registro completo de proveedores en dashboard ahora

- **Pros:** control operativo total; edición en caliente.
- **Cons:** cambiar la cadena durante un incidente; auditar quién cambió qué;
  scope creep para un solo autor.
- **Reason for Rejection:** se difiere. v2.0 usa configuración versionada y una
  vista de solo lectura/auditada; el CRUD completo queda para v2.x.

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
- **Disponibilidad:** no se promete 24/7; si todos los modelos fallan, se
  estaciona el turno, se envía un mensaje de espera y se alerta. La plantilla es
  handoff, no venta.
- **Mantenibilidad:** un solo core Python + sidecar; statechart/BT puros; sin
  microservicios; contratos EGM por directorio; tests de contrato y replay.

## Additional Resources

- `cuadra_doc/18_ESCALADO_CUADRA/concepts_brief.md` — hipótesis y revisión
  Goldfish.
- `cuadra_doc/reports/2026-11-29_LAB_CONTRATO_SEMANTICO.md` — evidencia de
  modelos y contrato semántico.
- `cuadra_doc/00_decisiones.md` — decisiones vigentes; se actualiza con v2.
- `cuadra_doc/01_arquitectura.md` — arquitectura actual y límites.
- `cuadra_doc/agent_feature_doc/17_TRIAGE_AUDITORIA.md` — hallazgos y cierre.
- `backend/scripts/lab/semantic_contract.py` — lab reproducible.

## Future Improvements

- **WhatsApp grupos:** difusión con allowlist, pacing propio y flag separado.
- **Behavior tree ampliado:** más hojas si los casos no lineales lo exigen.
- **Postgres:** migración cuando se cumpla un trigger; workers con leases.
- **Modelo de decisión:** evaluar un 2B afinado solo con datos etiquetados y
  fallback claro.
- **Analítica:** conversión por etapa, cohortes, coste por canal y campaña.
- **Catálogo:** calidad de ficha y beneficios como señal de venta.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Supuestos de implementación

- v2.0 usa **una conversación → un deal activo**; un cliente puede tener varios
  deals, pero solo uno enfocado por conversación.
- v2.0 usa SQLite con un solo core de escritura. Postgres se difiere con
  triggers.
- WhatsApp v2.0 es 1:1; grupos quedan detrás de un flag de v2.x.
- Todas las features nuevas nacen con flag apagado y cohorte sticky.
- El código de v1 sigue disponible como fallback de cutover.
- No se escribe código en este documento; se enumeran archivos, APIs, esquemas
  y verificación.

### Fase 0 — Fundamentos

| Archivo | Acción | Razón |
|---|---|---|
| `backend/migrations/026_v2_state.sql` | Crear | Tablas nuevas: `conversation_events`, `conversation_state`, `deals`, `turn_decisions`, `llm_attempts`, `llm_usage`, `alerts`, `channel_threads`, `llm_profiles`, `feature_flags`, `outbox`. |
| `backend/migrations/027_v2_cutover.sql` | Crear | Añadir `engine`, `engine_version`, `state_version`, `model_profile` a conversaciones/deals/turnos; índices; backfill de v1; columnas de engine/lease en jobs. |
| `backend/cuadra/config.py` | Modificar | Flags `AGENT_V2`, `WHATSAPP_ENABLED`, `WHATSAPP_GROUPS_ENABLED`, cadena LLM, deadlines, presupuesto, trace/debug, Postgres URL futura. |
| `backend/.env.example` | Modificar | Documentar nuevas variables sin secretos. |
| `backend/.env.remote.example` | Modificar | Perfil remoto actual y cadena de fallback. |
| `backend/cuadra/agent/__init__.py` | Crear | Paquete v2 con frontera explícita. |
| `backend/cuadra/agent/README.md` | Crear | Contrato EGM: Interface, Invariants, Side Effects. |
| `backend/cuadra/agent/contracts.py` | Crear | Modelos Pydantic versionados: `TurnUnderstanding`, `MoveProposal`, `TurnDecision`, `DealState`, `ConversationEvent`. |
| `backend/cuadra/agent/flags.py` | Crear | Flags en BD, cohorte sticky, override por conversación/deal, kill switch. |
| `backend/cuadra/agent/observability.py` | Crear | `trace_id`, `turn_decision`, hash de prompt/política, versión de engine. |
| `backend/cuadra/agent/alerts.py` | Crear | Catálogo de alertas, severidad, dedupe, silencio, envío a Telegram/WhatsApp, runbook. |

### Fase 1 — Estado, ledger y deals

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/agent/events.py` | Crear | Tipos de evento, append idempotente, lectura ordenada, `trace_id`, `schema_version`. |
| `backend/cuadra/agent/state.py` | Crear | Fold puro, proyecciones, snapshots, replay, detección de versión. |
| `backend/cuadra/domain/deals.py` | Crear | Ciclo de vida del deal, un deal activo por conversación, vínculo con cliente/producto/venta. |
| `backend/cuadra/domain/conversations.py` | Modificar | `engine`, `state_version`, `channel_threads`, identidad por cuenta/hilo; no romper v1. |
| `backend/cuadra/domain/sales.py` | Modificar | `deal_id`, cancelación post-venta idempotente, enlace con ledger, estados válidos. |
| `backend/cuadra/domain/escalations.py` | Modificar | `deal_id`, correlación por conversación/canal, dedupe, estados. |
| `backend/cuadra/domain/turns.py` | Modificar | `engine`, `state_version`, `model_profile`; replay y auditoría. |
| `backend/cuadra/domain/settings.py` | Modificar | Claves de flags, cadena de modelos, presupuesto y retención. |
| `backend/cuadra/ai/ingest.py` | Modificar | Normalización multi-canal, `(channel, account_id, thread_id)`, dedupe por `external_id`, `trace_id`. |
| `backend/cuadra/ai/tracing.py` | Modificar | `trace_id`, `turn_decision`, intentos de proveedor, retención por capas, debug opt-in. |

### Fase 2 — Política, statechart y behavior tree

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/agent/policy.py` | Crear | Modos, transiciones válidas, guards y tabla `(modo, hechos) → movimientos`. Statechart de autoría, no runtime. |
| `backend/cuadra/agent/behavior.py` | Crear | Selector puro de movimientos; árbol de 6–8 hojas; sin escritura de estado. |
| `backend/cuadra/agent/moves.py` | Crear | Definición de movimientos: precondiciones, efectos, plantilla/LLM, evidencia. |
| `backend/cuadra/agent/playbook.py` | Crear | Etapas comerciales, objetivos, objeciones y límites de descuento. |
| `backend/cuadra/agent/prompts.py` | Crear | Prompts v2 para entender, proponer movimiento y redactar; no mezclar con prompts v1. |
| `backend/cuadra/agent/composer.py` | Crear | Composición y guardrails; fallback determinista por movimiento. |
| `backend/cuadra/agent/runtime.py` | Crear | Orquestación v2 de un turno; usa ledger, fold, policy, BT, gateway, dominio y outbox. |
| `backend/cuadra/ai/orchestrator.py` | Modificar | Selección de engine v1/v2; no duplicar lógica; v1 queda como legacy. |
| `backend/cuadra/ai/handlers.py` | Modificar | `process_turn` v2, `send_message` por outbox, `tcp_process` v2, `dispatch_sale` con deal. |
| `backend/cuadra/ai/guardrails.py` | Modificar | Rule IDs, etapa, intento, contrato; validación de `TurnUnderstanding` y `MoveProposal`. |
| `backend/cuadra/ai/tcp_triage.py` | Modificar | Correlación con deal, escalación y canal; no reenviar preguntas; dedupe. |

### Fase 3 — Gateway de modelos, coste y salud

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/agent/model_gateway.py` | Crear | Perfil activo, cadena, sticky por deal, deadline global, intentos, certificación, presupuesto. |
| `backend/cuadra/ai/llm.py` | Modificar | Transporte y headers; el routing y la cadena viven en el gateway. |
| `backend/cuadra/ai/queue.py` | Modificar | Jobs con engine/lease, edad de cola, reintentos, FAILED inspeccionable, no duplicar. |
| `backend/cuadra/ai/llm_server.py` | Modificar | Estado de modelo local y salud; no arrancar si el perfil es remoto. |
| `backend/cuadra/api/routes_llm.py` | Modificar | Estado de cadena, proveedor activo, cuota, cooldown y último error. |
| `backend/cuadra/api/routes_dashboard.py` | Modificar | Readiness/liveness, salud de canales, edad de cola, coste, WhatsApp. |
| `backend/cuadra/api/routes_operations.py` | Crear | Operación: alertas, proveedores, WhatsApp, flags, cola y coste. |
| `backend/cuadra/api/models.py` | Modificar | Modelos de request/response para operación y proveedores. |

### Fase 4 — Canales, WhatsApp y outbox

| Archivo | Acción | Razón |
|---|---|---|
| `backend/cuadra/channels/base.py` | Modificar | Puerto completo: inbound, outbound, media, ack, status, health. |
| `backend/cuadra/channels/__init__.py` | Modificar | Registrar Telegram y WhatsApp; no romper v1. |
| `backend/cuadra/channels/telegram_user.py` | Modificar | Inbound normalizado, `trace_id`, dedupe, status/health, outbox. |
| `backend/cuadra/channels/whatsapp.py` | Crear | Cliente del sidecar: send, inbound, media, status, health, reconexión. |
| `backend/cuadra/channels/rate_limit.py` | Modificar | Límites por canal/cuenta; no compartir estado Telegram/WhatsApp. |
| `backend/cuadra/agent/outbox.py` | Crear | Entrega idempotente, `idempotency_key`, ack, reintentos, no doble envío. |
| `backend/whatsapp_bridge/package.json` | Crear | Dependencias Node/Baileys, versión fijada. |
| `backend/whatsapp_bridge/index.js` | Crear | Proceso sidecar: conexión, inbound, outbound, health, reconexión. |
| `backend/whatsapp_bridge/session.js` | Crear | Dueño único de sesión, backup/restore, QR/relink, cifrado. |
| `backend/whatsapp_bridge/README.md` | Crear | Runbook de pareo, relink, ban, límites y recuperación. |
| `backend/whatsapp_bridge/.gitignore` | Crear | Excluir credenciales/sesión. |
| `backend/scripts/start_whatsapp.ps1` | Crear | Arranque controlado y health del sidecar. |
| `backend/scripts/stop_whatsapp.ps1` | Crear | Parada limpia. |
| `start_cuadra.ps1` | Modificar | Supervisor de core + sidecar, orden de arranque, flags, health. |
| `stop_cuadra.ps1` | Modificar | Parar ambos procesos sin dejar lock/sesión colgada. |

### Fase 5 — Dashboard y operación

| Archivo | Acción | Razón |
|---|---|---|
| `dashboard/src/panels/operations/operations_panel.tsx` | Crear | Vista “Operación”: vivo, roto, cliente esperando, coste, cambio reciente. |
| `dashboard/src/panels/operations/alerts_panel.tsx` | Crear | Inbox de alertas: new/ack/resolved, severidad, runbook. |
| `dashboard/src/panels/operations/providers_panel.tsx` | Crear | Estado de proveedores, cadena, cuota, cooldown; lectura/auditoría en v2.0. |
| `dashboard/src/panels/operations/whatsapp_panel.tsx` | Crear | Sesión, grupos, allowlist, pacing, banner de degradación. |
| `dashboard/src/panels/metrics/metrics_panel.tsx` | Modificar | Coste, fallback, intentos, tasas y p95 por proveedor. |
| `dashboard/src/App.tsx` | Modificar | Rutas de Operación y Alertas. |
| `dashboard/src/lib/api.ts` | Modificar | Endpoints y tipos de operación. |
| `dashboard/src/types/api.ts` | Modificar | Tipos de alertas, proveedores, WhatsApp y coste. |

### Fase 6 — Evaluación, cutover y documentación

| Archivo | Acción | Razón |
|---|---|---|
| `backend/tests/golden/conversations/` | Crear | 10 escenarios de gate en JSONL, con estado/DB esperados y PII sintética. |
| `backend/scripts/eval_conversations.py` | Crear | Runner de escenarios sobre `handle_turn` real; salida de gate/nightly y manifiesto. |
| `backend/scripts/check_v2_gates.py` | Crear | Gates: duplicados, invención, rechazo, escalaciones, p95, coste. |
| `backend/scripts/reconcile_v2_cutover.py` | Crear | Reconciliar ventas abiertas, escalaciones y despachos antes de encender v2. |
| `backend/scripts/product_quality.py` | Crear | Reporte de completitud de catálogo: specs, imágenes, beneficios, garantía. |
| `backend/scripts/replay_turns.py` | Modificar | Soportar engine v2 y comparar v1/v2. |
| `backend/tests/test_v2_events.py` | Crear | Append/fold/replay/idempotencia/versionado. |
| `backend/tests/test_v2_deals.py` | Crear | Deal activo, cambio de canal, cierre, cancelación, carrera. |
| `backend/tests/test_v2_policy.py` | Crear | Modos, transiciones, guards, multi-intención, no-linealidad. |
| `backend/tests/test_v2_behavior.py` | Crear | Prioridades, veto, ruta del árbol, `turn_decision`. |
| `backend/tests/test_v2_model_gateway.py` | Crear | Sticky, fallback, deadline, presupuesto, proveedor inválido. |
| `backend/tests/test_v2_channels.py` | Crear | WhatsApp, outbox, dedupe, ack, reconexión, identidad. |
| `backend/tests/test_v2_observability.py` | Crear | `trace_id`, intentos, alertas, salud, readiness. |
| `backend/tests/test_v2_cutover.py` | Crear | Flags, cohorte, rollback, jobs viejos, reconciliación. |
| `backend/tests/test_v2_golden.py` | Crear | 10 gates con aserciones de estado/DB. |
| `backend/tests/test_turns.py` | Modificar | Añadir casos de engine v2 sin romper v1. |
| `backend/tests/test_catalog_mutations.py` | Modificar | `deal_id`, escalación correlacionada, cancelación. |
| `backend/tests/test_p0_hardening.py` | Modificar | Health/readiness, headers de proveedor, WhatsApp. |
| `cuadra_doc/00_decisiones.md` | Modificar | Actualizar WhatsApp, microservicios y modelo primario. |
| `cuadra_doc/01_arquitectura.md` | Modificar | Añadir v2, canales y límites; retirar “WhatsApp Fase 2” como verdad única. |
| `cuadra_doc/04_fase1_plan.md` | Modificar | Actualizar alcance de WhatsApp y v2. |
| `cuadra_doc/05_instalacion_ia.md` | Modificar | Variables de proveedor remoto, sidecar y perfiles. |
| `README.md` | Modificar | Arranque con WhatsApp, flags y perfiles. |
| `cuadra_doc/18_ESCALADO_CUADRA/00_ARQUITECTURA.md` | Crear | Documento canónico de arquitectura v2. |
| `cuadra_doc/18_ESCALADO_CUADRA/01_RUNBOOK.md` | Crear | Arranque, parada, incidentes, WhatsApp, modelos, rollback. |
| `cuadra_doc/18_ESCALADO_CUADRA/02_ADR.md` | Crear | Decisiones irreversibles: ledger, deals, canales, modelo, DB. |
| `cuadra_doc/18_ESCALADO_CUADRA/03_EVALUACION.md` | Crear | Guía de escenarios, gates, manifiesto y etiquetado. |

### Orden de implementación

1. Fundamentos y migraciones aditivas.
2. Ledger, fold, deals y replay.
3. Policy, statechart, BT y runtime v2 con un solo escenario.
4. Model gateway, coste, deadline y observabilidad.
5. Outbox, Telegram y WhatsApp 1:1.
6. Dashboard de operación y alertas.
7. Golden de 10 gates, cutover canary y rollback.
8. Documentación canónica y runbook.

### Verification Plan

- **Build:** `npm run build` en `dashboard/`; `python -m compileall backend/cuadra`.
- **Unit tests:** `python -m unittest discover -s backend/tests` con la suite actual
  (674+) y los tests v2 nuevos.
- **Gate de escenarios:** `python backend/scripts/eval_conversations.py --gate`
  con 10 escenarios; debe fallar si hay duplicados, invención de precio/specs,
  rechazo mal detectado, escalación duplicada o estado final incorrecto.
- **Nightly:** 30–50 escenarios con manifiesto y comparación contra baseline.
- **Cutover:** canary de N conversaciones sin venta; gates de duplicados,
  invención, escalaciones, conversión no inferior, p95 y coste.
- **Rollback:** drill documentado: pausar workers, drenar v2, volver a v1,
  reconciliar ventas/escalaciones y verificar que no hay jobs huérfanos.
- **WhatsApp:** prueba de pareo, reconexión, inbound, outbound, dedupe, caída del
  sidecar y alerta; no usar grupos en v2.0.
- **Postgres:** spike de portabilidad y triggers; no migración en v2.0.
- **Métricas:** `turn_decisions`, `llm_attempts`, `llm_usage`, `alerts`, edad de
  cola, salud de canales y coste por conversación.
