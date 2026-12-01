# Cuadra v2 — Agente de ventas multicanal

* **Autor:** Rolandoepdw
* **Fecha:** 2026-11-30
* **Estado:** hipótesis histórica revisada por los 7 lentes Goldfish

> **Nota de vigencia (2026-11-30):** este documento conserva la hipótesis y la
> crítica Goldfish previas a la decisión final. Las decisiones vigentes están en
> `V2_AGENTE_VENTAS.md`: reescritura completa del runtime, Telegram primero,
> WhatsApp 1:1 en v2.x, lista ordenada de modelos con pin, CI como identidad de
> fusión y evaluación con baseline. Donde haya conflicto, manda el diseño v2.

## Overview

Cuadra v2 es un agente de ventas para Telegram y WhatsApp. Debe descubrir la
necesidad, recomendar, manejar objeciones, cerrar el pedido, coordinar la
entrega con el TCP y hacer seguimiento. El dominio transaccional —precios,
stock, ventas, comisiones y cancelaciones— sigue siendo determinista. El
modelo de lenguaje entiende, propone y redacta; no es la fuente de verdad del
dinero ni del stock.

La v2 se construye dentro del repositorio actual, como una capa nueva. El
Cuadra actual sigue siendo la base estable: 674 tests, userbot de Telegram,
cola persistente, catálogo, ventas, escalaciones y dashboard.

## Hipótesis revisada

La revisión Goldfish encontró que la hipótesis original acumulaba varios
escritores del mismo estado, un canal de alto riesgo como si fuera estable, una
cadena de modelos sin control de coste y un cutover sin rollback. La hipótesis
revisada conserva el statechart y el behavior tree como componentes de decisión
puros, pero deja un solo escritor: el ledger de eventos con fold. La v2.0 usa un
solo proceso de escritura, un modelo activo por deal y WhatsApp 1:1. Los grupos
de WhatsApp quedan para v2.x.

Nota: los revisores Goldfish no tuvieron el historial de nuestras iteraciones.
Sus hallazgos se usan como crítica técnica, no como veto. La decisión final
combina su evidencia con el contexto del proyecto.

## Análisis Goldfish

### 1. Autoridad del estado

Los siete lentes coinciden: `context_json`, `stage`, `turns`, `sales`,
`escalations`, el statechart, el blackboard y el behavior tree no pueden ser
dueños del mismo estado. Hoy ya hay escrituras duplicadas y no hay historial de
transiciones ni replay.

La crítica correcta no es “sobran los conceptos”, sino “sobran los escritores”.
Decisión:

- **Un solo escritor:** ledger append-only de eventos tipados.
- **Un fold puro** deriva el estado durable versionado.
- **Blackboard:** proyección tipada de solo lectura para el turno.
- **Statechart:** componente puro de autoría/validación de modos; no escribe
  estado.
- **Behavior tree:** componente puro de selección de movimientos; no escribe
  estado. Entra en v2.0 con un árbol pequeño (6–8 hojas) y traza
  `turn_decision`; si la tabla de política basta, se reduce a tabla.

Así se conserva el diseño no lineal sin tres runtimes que compiten por la
verdad.

### 2. Estado del deal, no de la conversación

El estado actual vive en la conversación. Un cliente que pasa de Telegram a
WhatsApp pierde el deal y puede abrir otro. La revisión propone separar:

- hechos durables del cliente,
- **deals** por cliente (producto, cantidad, etapa, estado),
- foco efímero por canal.

La conversación apunta al deal activo. Esto resuelve cambios de canal, ventas
en paralelo y multi-intención por turno sin multiplicar transiciones.

### 3. WhatsApp desde el día uno

Es el mayor riesgo operativo. La documentación vigente dice “WhatsApp = Fase 2,
solo 1:1”, mientras la hipótesis original lo ponía como canal de primera clase
y con grupos de difusión. Baileys es no oficial, la línea es única y el baneo
es el modo de fallo principal.

Decisión: **WhatsApp 1:1 desde v2.0, detrás de flag y con número exclusivo**.
Los grupos de difusión quedan para v2.x, con allowlist, pacing propio y feature
flag separado. Antes de conectar: puerto de canal completo, outbox idempotente,
dueño único de sesión, claves `(channel, account_id, thread_id)`, runbook de
pareo/relink/ban y número de respaldo. La documentación vieja se actualiza para
reflejar la decisión.

### 4. Un modelo activo, cadena de disponibilidad

“Un primario por despliegue” y “free→free→pago→pago→local→plantilla” se
contradicen si se interpretan como un router por tarea. La cadena es una lista
ordenada de disponibilidad, no una división de roles.

Decisión: **un modelo activo por deal**, pegajoso durante la venta. El failover
ocurre en la frontera de un turno, no a mitad de una generación. Si el primario
cae, el turno se estaciona o se responde una plantilla válida; no se cambia de
“cerebro” en medio de una compra. La cadena se versiona, se audita y tiene
presupuesto, deadline global, cuotas por proveedor y certificación de contrato
antes de habilitar un modelo. Plantilla = handoff, no venta.

### 5. Un solo proceso de escritura

SQLite tiene un solo escritor. Partir api/worker/scheduler/telegram en procesos
separados sin Postgres crea contención y jobs duplicados. La decisión es:

- **un core Python** para API, cola, scheduler y Telegram;
- **sidecar WhatsApp** separado, sin escritura directa a la BD;
- roles lógicos, no procesos OS, hasta migrar a Postgres;
- leases/fencing tokens antes de escalar workers.

### Base de datos: ahora o después

No migrar a Postgres en v2.0. El coste de portar 25 migraciones, SQLite-específico
(`INSERT OR IGNORE`, `GROUP_CONCAT`, `PRAGMA`, FTS5), 674 tests, backups y
scripts ahora mismo retrasa la v2 y añade riesgo sin un cuello de botella
medido. La v2.0 tiene un solo escritor y volumen bajo.

Lo que sí se hace ahora:

- puerto de repositorio para no esparcir SQL por el agente;
- esquema nuevo (deals, eventos, estado, uso LLM, alertas) con SQL portable,
  sin FTS5 ni features exclusivas de SQLite;
- un spike de migración para estimar el port y listar los puntos acoplados;
- triggers de migración: segundo escritor, >300 conversaciones/día por
  instancia, contención de cola, necesidad de HA o workers concurrentes.

Cuando se cumpla un trigger, se migra a Postgres antes de añadir workers. No
se hace un port especulativo de toda la BD.

### 6. Observabilidad y cutover

Sin esto no se puede depurar una venta mala ni revertir v2. La v2.0 incluye:

- `trace_id` desde ingesta, propagado por job, política, gateway y entrega;
- `turn_decision`: estado antes/después, hechos, movimiento propuesto/elegido,
  veto, prompt hash, modelo, intento y fallback;
- `state_transitions` append-only;
- `llm_attempts`: proveedor, modelo, error, `retry_after`, tokens, coste;
- salud del sidecar WhatsApp y del canal;
- alertas accionables con severidad, dedupe y runbook;
- edad de cola, no solo tamaño;
- `engine`, `state_version`, `model_profile` por turno/deal;
- canary, gates de reversión y reconciliación de ventas/escalaciones abiertas.

### 7. Evaluación y coste

La evaluación no debe ser un segundo producto. Se extiende el golden JSONL
existente: **10 escenarios de gate** con aserciones duras de estado/DB, 30–50
nightly, juez solo para tono. Cada corrida lleva manifiesto (git sha, modelo,
prompt hash, seed, juez). El coste se mide con un ledger `llm_usage`, presupuesto
mensual, tope por conversación y hard-stop a plantilla. Envelope inicial:
≤300 conversaciones/día por instancia; más volumen exige más instancias/cuentas
y LLM remoto.

## Goals vs. Non-Goals

### In-Scope v2.0

- Telegram estable; WhatsApp 1:1 con línea exclusiva y flag.
- Ledger de eventos, fold puro y estado durable versionado.
- Deals por cliente; conversación apunta al deal activo.
- Statechart puro de modos y behavior tree puro de 6–8 hojas; un solo
  escritor (ledger).
- Un modelo activo por deal, cadena de disponibilidad y presupuesto.
- Un core de escritura; sidecar WhatsApp sin escritura directa.
- Observabilidad, alertas, cutover, canary y rollback.
- Evaluación de 10 gates + nightly; ledger de coste.
- Dashboard “Operación” y configuración auditada.
- Documentación canónica en español.

### In-Scope v2.x

- Grupos de WhatsApp para difusión, con allowlist y flag separado.
- Ampliación del behavior tree si los casos no lineales lo exigen.
- Registro de proveedores con edición completa desde dashboard.
- Postgres y múltiples workers con leases.
- Analítica avanzada y optimización de coste.

### Out-of-Scope

- Repo nuevo o reescritura total.
- Microservicios en esta etapa.
- Modelo de decisión especializado (`d1-2B` u otro).
- Base de datos vectorial.
- Canales distintos de Telegram y WhatsApp.
- App móvil, ERP o facturación.
- Modelos distintos por tarea dentro del mismo despliegue.
- Prometer disponibilidad 24/7.
- Grupos de WhatsApp en v2.0.

## Alternatives Weighed

- **Repo nuevo:** descartado. Duplicaría dominio, tests e invariantes.
- **Microservicios:** descartado. Añade consistencia distribuida, broker y
  operación; el cuello de botella es el LLM y los canales.
- **FSM pura:** descartada. Los retrocesos y saltos multiplican transiciones.
- **Behavior Tree puro:** diferido. No guarda estado conversacional.
- **Tres escritores (statechart + blackboard + BT):** descartado. Duplica
  autoridad y depuración. Se adopta ledger + fold; statechart y BT quedan como
  componentes puros de decisión, no como escritores.
- **Behavior Tree puro sin estado:** descartado. El BT selecciona movimientos
  sobre el blackboard, no guarda la conversación.
- **Un modelo por tarea:** descartado por decisión del autor. Un primario por
  despliegue; la cadena es disponibilidad, no división de roles.
- **WhatsApp grupos en v2.0:** diferido por riesgo de ban y contradicción con la
  política anti-ban.
- **Modelo de decisión especializado:** posibilidad futura, fuera de v2.

## Open Risks

- **Ban de WhatsApp:** línea única, Baileys no oficial, grupos de difusión.
  Mitigación: 1:1 primero, pacing, allowlist, runbook, número de respaldo.
- **Cuotas/coste de modelos free:** el fallback a pago necesita presupuesto y
  ledger; sin eso, el coste es invisible.
- **SQLite single writer:** no escalar procesos antes de Postgres.
- **Degradación semántica:** no cambiar de modelo a mitad de deal; plantilla y
  handoff antes que otra personalidad.
- **Cutover:** ventas/escalaciones abiertas, jobs viejos y sesiones de canal
  deben reconciliarse antes de encender v2.
- **Representatividad del golden set:** 3 cuentas no son una muestra; usar
  conversaciones reales anonimizadas y escenarios etiquetados.
- **Bus factor 1:** runbook “si yo no estoy” para arrancar, restaurar, detener
  ventas y contactar al TCP.

## Key Decisions & Staging

1. Aprobar ledger + fold como único escritor; statechart y BT puros.
2. Aprobar WhatsApp 1:1 en v2.0 y grupos en v2.x.
3. Aprobar un core de escritura y sidecar WhatsApp.
4. Aprobar la cadena de modelos con presupuesto, deadline y sticky deal.
5. Mantener SQLite en v2.0; puerto de repositorio y triggers de Postgres.
6. Escribir arquitectura, contratos, statechart de autoría, BT y tabla de
   política.
7. Diseñar migración/cutover, observabilidad y alertas.
8. Implementar por cortes, con tests y trazas desde el primer día.
